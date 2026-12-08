"""Render queue, avatar training, cloned voices, Quick avatars and uploads.

State lives in JSON files under ``settings.data``; the API layer
(``yatta.api``) calls into this module.
"""

import contextlib
import datetime
import json
import logging
import os
import shlex
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from yatta import core, engines, gpu, steps
from yatta.config import PACKAGE, settings
from yatta.engines import gaussiantalker

DATA = core.DATA
CROP_SCRIPT = PACKAGE.parent / "scripts/select_crop.py"
logger = logging.getLogger(__name__)
TERMINAL = {"done", "failed", "cancelled"}
# A job interrupted by a restart is requeued at most this many times.
MAX_RESTARTS = 2
# Seconds between GPU checks while a job waits for the GPU.
GPU_POLL = settings.gpu_poll_seconds


def fmt_minutes(seconds: float) -> str:
    """Formats a duration in seconds below 90 s, else in minutes."""
    return f"{seconds:.0f} s" if seconds < 90 else f"{seconds / 60:.0f} min"


def now() -> str:
    """Returns the current UTC time in ISO 8601, to the second."""
    return datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds")


def new_id(prefix: str) -> str:
    """Returns a new id: ``prefix``, the local time and 4 random hex digits."""
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    return f"{prefix}-{stamp}-{uuid.uuid4().hex[:4]}"


def write_json(path, value) -> None:
    """Writes ``value`` as JSON atomically, through a temporary file."""
    tmp = Path(str(path) + ".tmp")
    tmp.write_text(json.dumps(value, indent=2) + "\n")
    os.replace(tmp, path)


def read_json(path, default=None):
    """Returns the parsed JSON file, or ``default`` if it is missing or bad."""
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default


# ---- avatars ----------------------------------------------------------------


def all_avatars() -> list[dict]:
    """Returns every avatar: research, then studio, then Quick avatars."""
    # Research avatars are not in the repository; see
    # docs/registry.example.json.
    registry = DATA / "registry.json"
    return (
        (core.load_registry(registry) if registry.is_file() else [])
        + core.load_studio_avatars(DATA)
        + core.load_quick_avatars(DATA)
    )


# ---- renders ----------------------------------------------------------------


def next_job(jobs: list[dict]) -> dict | None:
    """Returns the queued job to render next, or None if nothing waits.

    The owner's jobs go before guests', each oldest first.
    """
    queued = [j for j in jobs if j["state"] == "queued"]
    return min(
        queued, key=lambda j: (bool(j.get("guest")), j["created"]), default=None
    )


class RenderQueue:
    """Renders one job at a time in a background thread.

    GPU steps wait only for other projects' jobs.
    """

    def __init__(self, root=DATA / "renders", worker=True):
        """Opens the queue kept in ``root``, one folder per job.

        Args:
            root: The folder of the jobs.
            worker: Whether this process renders. A worker requeues the jobs
                a restart interrupted, or fails them after ``MAX_RESTARTS``.
        """
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.thread = None
        self.worker = worker
        # Work a restart interrupted is redone from the first step.
        if worker:
            for job in self.list():
                if job["state"] not in TERMINAL:
                    restarts = job.get("restarts", 0) + 1
                    # E.g. a render that keeps running the server out of memory.
                    if restarts > MAX_RESTARTS:
                        self.update(
                            job["id"],
                            state="failed",
                            restarts=restarts,
                            detail=f"Interrupted by {restarts} restarts in a "
                            "row (often running out of memory); press Retry "
                            "to try again",
                        )
                    else:
                        self.update(
                            job["id"],
                            state="queued",
                            detail="requeued after restart",
                            restarts=restarts,
                        )

    def path(self, job_id: str) -> Path:
        """Returns the folder of a job; KeyError if the id is not safe."""
        if not core.is_safe_id(job_id):
            raise KeyError(job_id)
        return self.root / job_id

    def get(self, job_id: str) -> dict:
        """Returns a job record; KeyError if there is no such job."""
        job = read_json(self.path(job_id) / "job.json")
        if job is None:
            raise KeyError(job_id)
        return job

    def list(self) -> list[dict]:
        """Returns every job, newest first."""
        jobs = [read_json(p) for p in self.root.glob("*/job.json")]
        return sorted(
            [j for j in jobs if j], key=lambda j: j["created"], reverse=True
        )

    def update(self, job_id: str, **changes) -> dict:
        """Changes fields of a job record and returns the new record."""
        with self.lock:
            job = self.get(job_id)
            job.update(changes, updated=now())
            write_json(self.path(job_id) / "job.json", job)
            return job

    def submit(self, request: dict) -> dict:
        """Queues a render described by an API request and wakes the worker.

        Raises:
            ValueError: The engine, avatar or speech model cannot be used.
        """
        try:
            engine = engines.get(request.get("engine") or "latentsync")
        except KeyError:
            raise ValueError("unknown engine") from None
        if not engine.available():
            raise ValueError(
                f"{engine.name} ({engine.model}) is not installed on this"
                " server"
            )
        avatar, variant = core.find_variant(
            all_avatars(),
            request["avatar"],
            request.get("feature") if engine.speech_models else None,
        )
        if not variant:
            raise ValueError("unknown avatar or speech model")
        if not engine.supports(avatar):
            raise ValueError(
                f"{avatar['name']} cannot be rendered with {engine.name}"
            )
        job_id = new_id("r")
        job_dir = self.path(job_id)
        job_dir.mkdir(parents=True)
        avatar_name = f"{avatar['name']} {avatar.get('edition', '')}".strip()
        job = {
            "id": job_id,
            "created": now(),
            "updated": now(),
            "state": "queued",
            "detail": "",
            "title": request.get("title")
            or (request.get("text") or "Uploaded audio")[:60],
            "text": request.get("text", ""),
            "voice": request["voice"],
            "audio_upload": request.get("audio_upload"),
            "background": request.get("background", {"type": "original"})
            if engine.backgrounds
            else {"type": "original"},
            "avatar": avatar["id"],
            "avatar_name": avatar_name,
            "feature": variant["feature"],
            "published": None,
            "engine": engine.id,
            "engine_name": engine.name,
            "engine_model": engine.model,
            "guest": bool(request.get("guest")),
        }
        write_json(job_dir / "job.json", job)
        self.wake.set()
        return job

    def retry(self, job_id: str) -> dict:
        """Queues a failed or cancelled render again with the same request."""
        job = self.get(job_id)
        if job["state"] not in ("failed", "cancelled"):
            raise ValueError("only failed renders can be retried")
        try:
            engine = engines.get(job.get("engine") or "gaussiantalker")
        except KeyError:
            raise ValueError("this render's engine no longer exists") from None
        if not engine.available():
            raise ValueError(f"{engine.model} is not installed on this server")
        job = self.update(
            job_id, state="queued", detail="", waiting_since=None, restarts=0
        )
        self.wake.set()
        return job

    def delete(self, job_id: str) -> None:
        """Deletes a job and its files.

        Raises:
            ValueError: The job is still running or still shared.
        """
        job = self.get(job_id)
        if job["state"] not in TERMINAL:
            raise ValueError("job is still running")
        if job.get("published"):
            raise ValueError("stop sharing this video before deleting it")
        shutil.rmtree(self.path(job_id))

    def start(self) -> None:
        """Starts the worker and prewarm threads, once, if this is a worker."""
        if self.worker and not self.thread:
            threading.Thread(
                target=self.prewarm, daemon=True, name="prewarm"
            ).start()
            self.thread = threading.Thread(
                target=self.loop, daemon=True, name="render-queue"
            )
            self.thread.start()

    def prewarm(self) -> None:
        """Builds each avatar's slim track_params once at startup.

        This makes the first render after a restart as fast as later ones.
        """
        log = DATA / "cache" / "prewarm.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        for avatar in all_avatars():
            for variant in avatar["variants"]:
                # Quick avatars have no GaussianTalker dataset.
                if not variant.get("data"):
                    continue
                try:
                    gaussiantalker.slim_track_params(variant["data"], log)
                except (OSError, steps.StepError) as error:
                    with open(log, "a") as out:
                        out.write(
                            f"{avatar['id']}/{variant['feature']}: {error}\n"
                        )

    def loop(self) -> None:
        """Renders queued jobs one at a time, forever (the worker thread)."""
        while True:
            try:
                job = next_job(self.list())
                if job:
                    self.process(job["id"])
                    continue
            except Exception:  # keep the worker alive
                logger.exception("render worker error")
                time.sleep(5)
                continue
            self.wake.wait(timeout=60)
            self.wake.clear()

    def process(self, job_id: str) -> None:
        """Renders one job, recording each stage, or the failure, in it."""
        job_dir = self.path(job_id)
        log = job_dir / "job.log"
        job = self.get(job_id)
        try:
            engine = engines.get(job.get("engine") or "gaussiantalker")
            avatar, variant = core.find_variant(
                all_avatars(),
                job["avatar"],
                job["feature"] if engine.speech_models else None,
            )
            if not variant:
                raise steps.StepError(
                    "the avatar or speech model is no longer available"
                )
            data = job_dir / "data"
            if data.exists():  # leftovers of an interrupted attempt
                shutil.rmtree(data)
            shutil.rmtree(job_dir / "render", ignore_errors=True)
            data.mkdir()
            self.update(job_id, state="voicing", detail="Generating speech")
            if job["voice"].get("provider") == "clone":  # F5-TTS uses the GPU
                self.wait_for_gpu(job_id, 6000)
            raw = job_dir / "speech_raw.wav"
            steps.synthesize(
                job["voice"], job["text"], job.get("audio_upload"), raw, log
            )
            # Match the level of the avatar's training audio when it has one
            # (DeepSpeech is level-sensitive).
            reference = (
                Path(variant["data"]) / "aud.wav"
                if variant.get("data")
                else None
            )
            gain, seconds = steps.level_audio(
                raw, reference, data / "speech.wav", log
            )
            self.update(job_id, seconds=round(seconds, 2), gain_db=gain)

            def status(state, detail="", **fields):
                self.update(job_id, state=state, detail=detail, **fields)

            render_job = engines.RenderJob(
                id=job_id,
                dir=job_dir,
                avatar=avatar,
                variant=variant,
                speech=data / "speech.wav",
                seconds=seconds,
                background=job["background"],
                log=log,
                status=status,
                text=""
                if job["voice"].get("provider") == "upload"
                else job.get("text", ""),
            )
            engine.prepare(render_job)
            self.wait_for_gpu(job_id, engine.min_free_mib)
            minutes = fmt_minutes(engine.estimate(seconds))
            status(
                "rendering",
                f"{engine.name}: about {minutes} for {seconds:.0f} s of speech",
            )
            started = time.time()
            output = engine.render(render_job)
            self.update(
                job_id,
                state="encoding",
                detail="Encoding video",
                render_seconds=round(time.time() - started, 1),
            )
            steps.encode(
                output, job_dir / "video.mp4", job_dir / "poster.jpg", log
            )
            engine.cleanup(render_job, output)
            self.update(
                job_id,
                state="done",
                detail="",
                duration=steps.duration(job_dir / "video.mp4"),
            )
        except Exception as error:
            self.update(job_id, state="failed", detail=str(error)[:500])

    def wait_for_gpu(self, job_id: str, min_free_mib: int) -> None:
        """Waits while another project uses the GPU or too little is free.

        Args:
            job_id: The job to mark as ``waiting_gpu`` meanwhile.
            min_free_mib: The GPU memory the next step needs, in MiB.
        """
        while True:
            busy = gpu.foreign_busy(min_free_mib)
            if not busy:
                # Another project that used the GPU in the last 10 minutes
                # may be running back-to-back short processes: confirm after
                # 30 s so a render does not start in a gap.
                if time.time() - gpu.LAST_FOREIGN > 600:
                    return
                time.sleep(30)
                busy = gpu.foreign_busy(min_free_mib)
                if not busy:
                    return
            self.update(
                job_id,
                state="waiting_gpu",
                detail=f"GPU busy with {busy[0]['label']} (or under "
                f"{min_free_mib // 1000} GB free); checking every "
                f"{GPU_POLL // 60} min",
                waiting_since=self.get(job_id).get("waiting_since") or now(),
            )
            self.wake.wait(timeout=GPU_POLL)
            self.wake.clear()

    def check_now(self) -> None:
        """Wakes the worker, so jobs waiting for the GPU check it now."""
        self.wake.set()


# ---- cloned voices (narrate / F5-TTS) ---------------------------------------

SAMPLE_LINE = "Hi! This is my cloned voice in Yatta. How does it sound?"


def voices_root() -> Path:
    """Returns the folder of the cloned voices, creating it if needed."""
    root = DATA / "voices"
    root.mkdir(parents=True, exist_ok=True)
    return root


def list_clones() -> list[dict]:
    """Returns every cloned-voice profile, newest first."""
    profiles = [
        read_json(p) for p in sorted(voices_root().glob("*/voice.json"))
    ]
    return sorted(
        [p for p in profiles if p], key=lambda p: p["created"], reverse=True
    )


def create_clone(
    name: str,
    upload_id: str,
    consent: bool,
    clip: str | None = None,
    text: str | None = None,
    guest: bool = False,
) -> dict:
    """Stores a reference recording and prepares the voice in the background.

    Preparing means transcribing the recording and speaking a sample line.

    Raises:
        ValueError: No consent, or the upload is not an audio recording.
        KeyError: There is no such upload.
    """
    if not consent:
        raise ValueError(
            "confirm that this is your voice or that the speaker agreed"
        )
    upload = get_upload(upload_id)
    if upload["kind"] != "audio":
        raise ValueError("upload an audio recording")
    voice_id = core.slugify(name, "voice") + "-" + uuid.uuid4().hex[:4]
    folder = voices_root() / voice_id
    folder.mkdir(parents=True)
    reference = folder / ("reference" + Path(upload["path"]).suffix)
    shutil.copyfile(upload["path"], reference)
    profile = {
        "id": voice_id,
        "name": name,
        "reference": str(reference),
        "clip": clip or None,
        "text": (text or "").strip(),
        "consent": consent,
        "created": now(),
        "state": "preparing",
        "guest": guest,
    }
    write_json(folder / "voice.json", profile)
    threading.Thread(
        target=prepare_clone, args=(voice_id,), daemon=True
    ).start()
    return profile


def prepare_clone(voice_id: str) -> None:
    """Transcribes a cloned voice's reference and records its sample line.

    Runs in a background thread and marks the voice ``ready`` or ``failed``.
    """
    folder = voices_root() / voice_id
    profile = read_json(folder / "voice.json")
    try:
        manifest = steps.narrate(
            profile,
            SAMPLE_LINE,
            folder / "sample.wav",
            folder / "prepare.log",
            folder / "narrate",
        )
        profile.update(
            text=profile.get("text") or manifest.get("reference_text", ""),
            state="ready",
            sample_seconds=steps.duration(folder / "sample.wav"),
        )
    except Exception as error:
        profile.update(state="failed", detail=str(error)[:300])
    write_json(folder / "voice.json", profile)


def delete_clone(voice_id: str) -> None:
    """Deletes a cloned voice; KeyError if there is no such voice."""
    if not core.is_safe_id(voice_id):
        raise KeyError(voice_id)
    folder = voices_root() / voice_id
    if not (folder / "voice.json").is_file():
        raise KeyError(voice_id)
    shutil.rmtree(folder)


# ---- quick avatars (Realistic engine only) ----------------------------------


def create_quick(
    name: str,
    source,
    consent: bool,
    start=None,
    end=None,
    summary: str = "",
    guest: bool = False,
) -> dict:
    """Registers a face video as a Quick avatar and prepares it in a thread.

    Preparing cuts ``source`` from ``start`` to ``end`` (FFmpeg times; both
    optional) and crops it to a 1024x1024, 25 fps square around the face.

    Raises:
        ValueError: No consent.
    """
    if not consent:
        raise ValueError("confirm that this is you or that the person agreed")
    quick_id = core.slugify(name, "quick") + "-" + uuid.uuid4().hex[:4]
    folder = DATA / "quick" / quick_id
    folder.mkdir(parents=True)
    quick = {
        "id": quick_id,
        "name": name,
        "source": str(source),
        "start": start,
        "end": end,
        "consent": consent,
        "summary": summary or "Quick avatar",
        "created": now(),
        "state": "preparing",
        "guest": guest,
    }
    write_json(folder / "quick.json", quick)
    threading.Thread(
        target=prepare_quick, args=(quick_id,), daemon=True
    ).start()
    return quick


def prepare_quick(quick_id: str) -> None:
    """Cuts a Quick avatar's face clip and poster from its source video.

    Runs in a background thread and marks the avatar ``ready`` or ``failed``.
    """
    folder = DATA / "quick" / quick_id
    quick = read_json(folder / "quick.json")
    log = folder / "prepare.log"

    def step(detail):
        # Shown on the Train and Create pages while the avatar prepares.
        quick["detail"] = detail
        write_json(folder / "quick.json", quick)

    try:
        trimmed = folder / "source.mp4"
        cut = (["-ss", str(quick["start"])] if quick.get("start") else []) + (
            ["-to", str(quick["end"])] if quick.get("end") else []
        )
        step("Converting the video (1 of 3)")
        # An intermediate copy (deleted below): a fast preset, since a 4K
        # phone video at the default took minutes.
        steps.ffmpeg(
            [
                *cut,
                "-i",
                quick["source"],
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "14",
                "-pix_fmt",
                "yuv420p",
                "-an",
                trimmed,
            ],
            log,
        )
        step("Finding the face (2 of 3)")
        steps.run(
            [
                settings.face_python,
                CROP_SCRIPT,
                "--source",
                trimmed,
                "--output",
                folder / "crop.json",
                "--detect-scale",
                "2.0",
                # 1024 px (face framed as at 512): LatentSync then pastes its
                # mouth into sharp footage.
                "--out-size",
                "1024",
                "--target-face-width",
                "500",
            ],
            log,
        )
        crop = json.loads((folder / "crop.json").read_text())
        step("Cutting the face clip (3 of 3)")
        steps.ffmpeg(
            [
                "-i",
                trimmed,
                "-vf",
                crop["filter"],
                "-c:v",
                "libx264",
                "-crf",
                "14",
                "-pix_fmt",
                "yuv420p",
                "-an",
                folder / "clip.mp4",
            ],
            log,
        )
        steps.ffmpeg(
            [
                "-ss",
                "1",
                "-i",
                folder / "clip.mp4",
                "-frames:v",
                "1",
                "-q:v",
                "3",
                folder / "poster.jpg",
            ],
            log,
        )
        trimmed.unlink()
        quick.update(
            state="ready",
            detail=None,
            crop=crop["filter"],
            seconds=steps.duration(folder / "clip.mp4"),
        )
    except Exception as error:
        quick.update(state="failed", detail=str(error)[:300])
    write_json(folder / "quick.json", quick)


def list_quick() -> list[dict]:
    """Returns every Quick avatar record, newest first."""
    return sorted(
        [
            read_json(p)
            for p in (DATA / "quick").glob("*/quick.json")
            if read_json(p)
        ],
        key=lambda q: q["created"],
        reverse=True,
    )


# ---- uploads ----------------------------------------------------------------


def get_upload(upload_id: str) -> dict:
    """Returns a finished upload's record; KeyError if there is none."""
    if not core.is_safe_id(upload_id):
        raise KeyError(upload_id)
    record = read_json(DATA / "uploads" / upload_id / "upload.json")
    if not record or record.get("partial"):
        raise KeyError(upload_id)
    return record


def list_backgrounds() -> list[dict]:
    """Returns every finished background-image upload, oldest first."""
    records = [
        read_json(p) or {}
        for p in sorted((DATA / "uploads").glob("*/upload.json"))
    ]
    return [
        r
        for r in records
        if r.get("kind") == "background" and not r.get("partial")
    ]


# ---- training ---------------------------------------------------------------


class Trainer:
    """Trains studio avatars: upload, crop review, then training.

    Training runs yatta/training/train_avatar.sh in a systemd user unit.
    """

    def __init__(self, root=DATA / "avatars"):
        """Keeps the avatars in ``root``, one folder each."""
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def path(self, avatar_id: str) -> Path:
        """Returns an avatar's folder; KeyError if the id is not safe."""
        if not core.is_safe_id(avatar_id):
            raise KeyError(avatar_id)
        return self.root / avatar_id

    def create(self, name: str, upload_ids: list[str], consent: bool) -> dict:
        """Creates an avatar from videos and proposes crops in the background.

        Raises:
            ValueError: No consent, or an upload is not a video.
            KeyError: An upload does not exist.
        """
        if not consent:
            raise ValueError("consent is required")
        uploads = [get_upload(u) for u in upload_ids]
        if not uploads or any(u["kind"] != "video" for u in uploads):
            raise ValueError("upload at least one video")
        avatar_id = core.slugify(name, "avatar") + "-" + uuid.uuid4().hex[:4]
        folder = self.path(avatar_id)
        folder.mkdir(parents=True)
        plural = "s" if len(uploads) > 1 else ""
        avatar = {
            "id": avatar_id,
            "name": name,
            "edition": "",
            "created": now(),
            "consent": consent,
            "summary": f"Studio upload, {len(uploads)} recording{plural}",
            "uploads": [u["id"] for u in uploads],
            "features": [],
            "state": "framing",
            "default_feature": "esperanto",
        }
        write_json(folder / "avatar.json", avatar)
        threading.Thread(
            target=self.propose_crops, args=(avatar_id,), daemon=True
        ).start()
        return avatar

    def get(self, avatar_id: str) -> dict:
        """Returns an avatar's stored record; KeyError if there is none."""
        avatar = read_json(self.path(avatar_id) / "avatar.json")
        if not avatar:
            raise KeyError(avatar_id)
        return avatar

    def save(self, avatar: dict) -> None:
        """Writes an avatar's record."""
        write_json(self.path(avatar["id"]) / "avatar.json", avatar)

    def propose_crops(self, avatar_id: str) -> None:
        """Proposes a crop for each upload and grabs frames for the editor.

        Runs scripts/select_crop.py on each upload and saves three upright
        sample frames per video, then moves the avatar to ``review``.
        """
        folder = self.path(avatar_id)
        avatar = self.get(avatar_id)
        log = folder / "framing.log"
        crops = []
        try:
            for index, upload_id in enumerate(avatar["uploads"]):
                source = get_upload(upload_id)["path"]
                proposal = folder / f"crop_{index}.json"
                steps.run(
                    [
                        settings.face_python,
                        CROP_SCRIPT,
                        "--source",
                        source,
                        "--output",
                        proposal,
                    ],
                    log,
                )
                crop = json.loads(proposal.read_text())
                seconds = steps.duration(source) or 0
                # Crop coordinates refer to the upright full-resolution frame;
                # the editor gets 960 px tall copies.
                full = folder / f"frame_{index}_full.jpg"
                steps.ffmpeg(
                    [
                        "-ss",
                        f"{seconds * 0.5:.2f}",
                        "-i",
                        source,
                        "-frames:v",
                        "1",
                        "-q:v",
                        "3",
                        full,
                    ],
                    log,
                )
                width, height = steps.image_size(full)
                full.unlink()
                frames = []
                for k, at in enumerate((0.15, 0.5, 0.85)):
                    image = folder / f"frame_{index}_{k}.jpg"
                    steps.ffmpeg(
                        [
                            "-ss",
                            f"{seconds * at:.2f}",
                            "-i",
                            source,
                            "-frames:v",
                            "1",
                            "-vf",
                            "scale=-2:960",
                            "-q:v",
                            "3",
                            image,
                        ],
                        log,
                    )
                    frames.append(image.name)
                crops.append(
                    {
                        "upload": upload_id,
                        "x": crop["x"],
                        "y": crop["y"],
                        "size": crop["size"],
                        "width": width,
                        "height": height,
                        "seconds": round(seconds, 1),
                        "frames": frames,
                    }
                )
            avatar = self.get(avatar_id)
            avatar.update(crops=crops, state="review")
        except Exception as error:
            avatar = self.get(avatar_id)
            avatar.update(
                state="failed", detail=f"framing failed: {error}"[:500]
            )
        self.save(avatar)

    def approve(
        self, avatar_id: str, crops: list[dict], features: list[str]
    ) -> dict:
        """Saves the reviewed crops and launches training of ``features``.

        Raises:
            ValueError: The avatar is not in review, or the crops or speech
                models are not usable.
        """
        avatar = self.get(avatar_id)
        if avatar["state"] != "review":
            raise ValueError("this avatar is not waiting for crop review")
        features = [
            f for f in features if f in core.FEATURES and f != "latentsync"
        ]
        if not features:
            raise ValueError("choose at least one speech model")
        if len(crops) != len(avatar["crops"]):
            raise ValueError("review the crop of every video")
        sources = []
        for proposal, crop in zip(avatar["crops"], crops, strict=True):
            size = int(crop["size"])
            x = max(0, min(int(crop["x"]), proposal["width"] - size))
            y = max(0, min(int(crop["y"]), proposal["height"] - size))
            if size < 256 or size > min(proposal["width"], proposal["height"]):
                raise ValueError("crop size out of range")
            upload = get_upload(proposal["upload"])
            sources.append(
                {
                    "path": upload["path"],
                    "sha256": upload["sha256"],
                    "video_filter": f"crop={size}:{size}:{x}:{y},"
                    "scale=512:512:flags=lanczos,fps=25,setsar=1",
                }
            )
        folder = self.path(avatar_id)
        write_json(folder / "sources.json", {"sources": sources})
        avatar.update(
            features=features,
            state="training",
            approved=now(),
            crops=[
                {**p, "x": c["x"], "y": c["y"], "size": c["size"]}
                for p, c in zip(avatar["crops"], crops, strict=True)
            ],
        )
        self.save(avatar)
        self.launch(avatar_id)
        return avatar

    def unit(self, avatar_id: str) -> str:
        """Returns the name of the systemd unit that trains an avatar."""
        return "yatta-train-" + avatar_id

    def launch(self, avatar_id: str) -> None:
        """Starts the training pipeline in a transient systemd user unit.

        A log from an earlier run is kept under a timestamped name.
        """
        folder = self.path(avatar_id)
        log = folder / "pipeline.log"
        if log.exists():
            stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
            log.rename(folder / f"pipeline.{stamp}.log")
        subprocess.run(
            ["systemctl", "--user", "reset-failed", self.unit(avatar_id)],
            capture_output=True,
        )
        passed = {
            k: v
            for k, v in os.environ.items()
            if k.startswith(("YATTA_", "LATENTSYNC_"))
            or k in ("GAUSSIAN_TALKER_ROOT", "NARRATE_BIN")
        }
        passed.update(
            GAUSSIAN_TALKER_ROOT=str(settings.gaussian_talker),
            GAUSSIAN_TALKER_PYTHON=str(settings.gaussian_talker_python),
            DEEPSPEECH_PYTHON=str(settings.deepspeech_python),
            SPEECHFEAT_PYTHON=str(settings.speechfeat_python),
            YATTA_PYTHON=sys.executable,
            PYTHONPATH=str(PACKAGE.parent),
            YATTA_TRAINING_CONFIGS=str(settings.training_configs),
        )
        extra = [f"--setenv={k}={v}" for k, v in sorted(passed.items())]
        subprocess.run(
            [
                "systemd-run",
                "--user",
                f"--unit={self.unit(avatar_id)}",
                *extra,
                "-p",
                "MemoryMax=28G",
                "-p",
                "MemorySwapMax=0",
                "-p",
                "LimitNOFILE=1048576",
                f"--working-directory={settings.gaussian_talker}",
                "/bin/bash",
                "-c",
                f"exec {shlex.quote(str(PACKAGE / 'training/train_avatar.sh'))}"
                f" {shlex.quote(str(folder))} > {shlex.quote(str(log))} 2>&1",
            ],
            check=True,
            capture_output=True,
        )

    def status(self, avatar_id: str) -> dict:
        """Returns an avatar's record with its live state and progress.

        Progress comes from the pipeline log and each speech model's training
        log.
        """
        avatar = self.get(avatar_id)
        folder = self.path(avatar_id)
        active = (
            subprocess.run(
                [
                    "systemctl",
                    "--user",
                    "is-active",
                    "--quiet",
                    self.unit(avatar_id),
                ]
            ).returncode
            == 0
        )
        events = (
            core.log_events(
                (folder / "pipeline.log").read_text(errors="replace")
            )
            if (folder / "pipeline.log").exists()
            else []
        )
        progress = {}
        for feature in avatar.get("features", []):
            train_log = folder / "runs" / feature / "train.log"
            config = folder / "runs" / feature / "config.py"
            if train_log.exists():
                totals = (
                    core.config_iterations(config.read_text())
                    if config.exists()
                    else (7999, 10000)
                )
                with open(train_log, "rb") as handle:
                    handle.seek(max(0, train_log.stat().st_size - 20000))
                    progress[feature] = core.training_progress(
                        handle.read().decode(errors="replace"), *totals
                    )
        state = avatar["state"]
        if state == "training":
            if (folder / "done").exists():
                state = "ready"
            elif (folder / "failed").exists() or (not active and events):
                state = "failed"
        variants = core.studio_variants(folder, avatar.get("features", []))
        return {
            **avatar,
            "state": state,
            "active": active,
            "events": events[-40:],
            "progress": progress,
            "failure": (folder / "failed").read_text().strip()
            if (folder / "failed").exists()
            else None,
            "ready_features": [v["feature"] for v in variants],
        }

    def list(self) -> list[dict]:
        """Returns the status of every avatar, newest first."""
        out = []
        for manifest in sorted(self.root.glob("*/avatar.json")):
            with contextlib.suppress(KeyError):
                out.append(self.status(manifest.parent.name))
        return sorted(out, key=lambda a: a["created"], reverse=True)

    def retry(self, avatar_id: str) -> None:
        """Relaunches training whose unit stopped before it finished.

        Raises:
            ValueError: The avatar is not training, or its unit still runs.
        """
        avatar = self.get(avatar_id)
        if avatar["state"] != "training":
            raise ValueError("only a training avatar can be retried")
        if (
            subprocess.run(
                [
                    "systemctl",
                    "--user",
                    "is-active",
                    "--quiet",
                    self.unit(avatar_id),
                ]
            ).returncode
            == 0
        ):
            raise ValueError("training is still running")
        self.launch(avatar_id)
