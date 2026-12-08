"""Yatta HTTP API, version 1, mounted at /api/v1.

A thin layer of validation and shaping over ``yatta.services``.
"""

import hashlib
import json
import shutil
import subprocess
from pathlib import Path
from typing import NoReturn

from fastapi import APIRouter, HTTPException, Request, Response

from yatta import auth, core, engines, gpu, schemas, services, showcase, steps
from yatta.config import PACKAGE, settings

router = APIRouter(prefix="/api/v1")
LIMITS = {
    "video": 6 * 1024**3,
    "audio": 100 * 1024**2,
    "background": 30 * 1024**2,
}
# Cloudflare rejects request bodies over 100 MB, so uploads arrive in chunks.
CHUNK_LIMIT = 64 * 1024**2
MAX_SCRIPT_CHARS = 5000  # about 5 minutes of speech
# File types each upload kind accepts. Uploads are served back from this
# domain, so anything a browser would run (HTML, SVG) must never get in.
SUFFIXES = {
    "video": {".mp4", ".mov", ".m4v", ".webm", ".mkv"},
    "audio": {".wav", ".mp3", ".m4a", ".aac", ".ogg", ".oga", ".webm", ".flac"},
    "background": {".jpg", ".jpeg", ".png", ".webp"},
}
# Set at startup by yatta.app.main: "renders" (services.RenderQueue),
# "trainer" (services.Trainer) and "throttle" (auth.Throttle).
state = {}


def renders() -> services.RenderQueue:
    """Returns this server's render queue."""
    return state["renders"]


def trainer() -> services.Trainer:
    """Returns this server's avatar trainer."""
    return state["trainer"]


def bad(message, status: int = 400) -> NoReturn:
    """Raises an HTTP error (400 by default) with ``message`` as its detail."""
    raise HTTPException(status, str(message))


def not_found() -> NoReturn:
    """Raises a 404 error."""
    raise HTTPException(404, "not found")


def is_guest(request) -> bool:
    """Tells whether the session uses the guest key; see ``yatta.showcase``."""
    return getattr(request.state, "role", None) == auth.GUEST


def guest_may_change(request, record: dict) -> None:
    """Raises a 404 error unless this session may change ``record``.

    Guests may change or delete only what guests made; the owner may change
    anything.
    """
    if is_guest(request) and not record.get("guest"):
        not_found()


GUEST_NO_TRAINING = (
    "Training a 3D avatar takes hours of GPU time, so it is turned off for "
    "guests. Make a Quick avatar instead: it is ready in about a minute."
)


# ---- session ----------------------------------------------------------------


def session_info(role: str | None) -> dict:
    """Returns the session reply for ``role`` (None when signed out)."""
    if role is None:
        return {"signed_in": False}
    limit = (
        showcase.config()["max_script_chars"]
        if role == auth.GUEST
        else MAX_SCRIPT_CHARS
    )
    return {"signed_in": True, "role": role, "max_script_chars": limit}


@router.get(
    "/session",
    response_model=schemas.Session,
    tags=["session"],
    response_model_exclude_none=True,
)
def get_session(request: Request) -> dict:
    """Tells whether this browser is signed in, and with which key."""
    return session_info(request.state.role)


@router.post(
    "/session",
    response_model=schemas.Session,
    tags=["session"],
    response_model_exclude_none=True,
)
def create_session(
    body: schemas.SessionCreate, request: Request, response: Response
) -> dict:
    """Signs this browser in with an access key and sets the session cookie.

    After 10 wrong keys in 15 minutes a client gets 429 until the window has
    passed.
    """
    config = auth.load()
    if not config:
        bad("No access key yet. On the server run: python -m yatta.auth", 503)
    client = auth.client_id(request)
    if state["throttle"].blocked(client):
        bad("Too many attempts; try again in 15 minutes", 429)
    role = auth.role_for_key(body.key, config)
    if role is None:
        state["throttle"].fail(client)
        bad("Wrong key", 401)
    auth.set_session(response, request, config, role)
    return session_info(role)


@router.delete(
    "/session",
    response_model=schemas.Session,
    tags=["session"],
    response_model_exclude_none=True,
)
def delete_session(response: Response) -> dict:
    """Signs this browser out."""
    response.delete_cookie(auth.COOKIE, path="/")
    return {"signed_in": False}


# ---- system -----------------------------------------------------------------


@router.get("/status", response_model=schemas.Status, tags=["system"])
def status(request: Request) -> dict:
    """Reports the GPU, free disk space, voice providers, engines and queue.

    Guests see other projects' GPU processes only as "Another job".
    """
    queue = renders().list()
    gpu_status = gpu.status()
    if is_guest(request):  # other projects on the GPU are the owner's business
        gpu_status["processes"] = [
            {**p, "label": "Yatta" if p["own"] else "Another job"}
            for p in gpu_status["processes"]
        ]
        gpu_status.pop("detail", None)
    return {
        "gpu": gpu_status,
        "disk_free_gb": round(shutil.disk_usage(settings.data).free / 1e9, 1),
        "elevenlabs": steps.elevenlabs_available(),
        "kokoro": steps.kokoro_available(),
        "clone": steps.clone_available(),
        "engines": {
            engine["id"]: engine["available"] for engine in engines.info()
        },
        "queue": {
            "active": sum(j["state"] not in services.TERMINAL for j in queue),
            "waiting_gpu": sum(j["state"] == "waiting_gpu" for j in queue),
        },
        "training": sum(a["state"] == "training" for a in trainer().list()),
        "poll_minutes": services.GPU_POLL // 60,
    }


@router.post("/gpu/check", response_model=schemas.Ok, tags=["system"])
def gpu_check() -> dict:
    """Checks the GPU now for renders waiting on it, not at the next poll."""
    renders().check_now()
    return {"ok": True}


# ---- avatars ----------------------------------------------------------------


def public_avatar(avatar: dict) -> dict:
    """Returns the API form of an avatar, with its engines and previews."""
    features = core.FEATURES
    media = f"/media/avatar/{avatar['id']}"
    return {
        key: avatar.get(key)
        for key in (
            "id",
            "name",
            "edition",
            "summary",
            "experiment",
            "default_feature",
            "source",
        )
    } | {
        "engines": engines.for_avatar(avatar),
        "variants": [
            {
                "feature": v["feature"],
                "label": features[v["feature"]][0],
                "note": features[v["feature"]][2],
                "metrics": v.get("metrics", {}),
                "preview_url": f"{media}/{v['feature']}/preview.mp4"
                if v.get("preview")
                else None,
                "poster_url": f"{media}/{v['feature']}/poster.jpg"
                if v.get("preview")
                else None,
            }
            for v in avatar["variants"]
        ],
    }


@router.get(
    "/engines", response_model=list[schemas.EngineInfo], tags=["avatars"]
)
def list_engines(request: Request) -> list[dict]:
    """Lists the video engines in picker order.

    Engines this session cannot use, because they are not installed on this
    server or are turned off for guests, are listed with ``available: false``.
    """
    info = engines.info()
    if is_guest(request):
        info = [
            {
                **e,
                "available": e["available"]
                and showcase.engine_allowed(e["id"]),
            }
            for e in info
        ]
    return info


@router.get("/avatars", response_model=list[schemas.Avatar], tags=["avatars"])
def list_avatars(request: Request) -> list[dict]:
    """Lists the avatars this session may render, with their engines."""
    if not is_guest(request):
        return [public_avatar(a) for a in services.all_avatars()]
    out = [public_avatar(a) for a in showcase.avatars(services.all_avatars())]
    return [
        {
            **a,
            "engines": [e for e in a["engines"] if showcase.engine_allowed(e)],
        }
        for a in out
    ]


@router.get("/quick", response_model=list[schemas.Quick], tags=["avatars"])
def list_quick(request: Request) -> list[dict]:
    """Lists this session's Quick avatars and their state, newest first."""
    return [
        {
            k: q.get(k)
            for k in ("id", "name", "state", "detail", "created", "seconds")
        }
        for q in services.list_quick()
        if q.get("guest") or not is_guest(request)
    ]


def own_upload(request, upload_id: str | None, kind: str, missing: str) -> dict:
    """Returns a finished upload of ``kind`` that this session may use.

    Guests may use only guests' uploads. Anything else is a 400 error with
    the message ``missing``, or one naming the kind expected.
    """
    try:
        upload = services.get_upload(upload_id or "")
    except KeyError:
        bad(missing)
    if is_guest(request) and not upload.get("guest"):
        bad(missing)
    if upload["kind"] != kind:
        noun = {"video": "a video", "audio": "an audio recording"}
        bad(f"upload {noun.get(kind, 'an image')}")
    return upload


@router.post("/quick", response_model=schemas.Quick, tags=["avatars"])
def create_quick(body: schemas.QuickCreate, request: Request) -> dict:
    """Makes a Quick avatar from an uploaded video of a face.

    The avatar is prepared in the background, in about a minute; GET /quick
    shows its state.
    """
    upload = own_upload(request, body.upload, "video", "upload the video first")
    try:
        quick = services.create_quick(
            body.name.strip()[:60] or "Quick avatar",
            upload["path"],
            body.consent,
            guest=is_guest(request),
        )
    except ValueError as error:
        bad(error)
    return {
        k: quick.get(k)
        for k in ("id", "name", "state", "detail", "created", "seconds")
    }


# ---- voices -----------------------------------------------------------------


def catalogue() -> dict:
    """Returns the stock voices by provider, from catalog/voices.json."""
    return json.loads((PACKAGE / "catalog/voices.json").read_text())


@router.get("/voices", response_model=schemas.VoiceCatalogue, tags=["voices"])
def voices(request: Request) -> dict:
    """Lists the stock and cloned voices this session may use."""
    data = catalogue()
    guest = is_guest(request)

    def offered(provider, entries):
        return (
            entries if not guest or showcase.provider_allowed(provider) else []
        )

    clones = [
        v
        for v in services.list_clones()
        if not guest or showcase.voice_visible(v)
    ]
    return {
        "elevenlabs": offered("elevenlabs", data["elevenlabs"]),
        "kokoro": offered(
            "kokoro", data.get("kokoro", []) if steps.kokoro_available() else []
        ),
        "mms": offered("mms", data["mms"]),
        "clone_available": steps.clone_available(),
        "clone": [
            {
                "id": v["id"],
                "name": v["name"],
                "state": v["state"],
                "detail": v.get("detail"),
                "accent": "cloned",
                "style": "your voice · F5-TTS",
                "locked": guest and not v.get("guest"),
                "sample_url": f"/media/clone/{v['id']}/sample.wav"
                if v["state"] == "ready"
                else None,
            }
            for v in clones
        ],
    }


@router.post("/voices/sample", response_model=schemas.Url, tags=["voices"])
def voice_sample(body: schemas.VoiceSampleRequest, request: Request) -> dict:
    """Returns a link to a short sample of a stock voice.

    The sample is made on the first request and kept for later ones.
    """
    if is_guest(request) and not showcase.provider_allowed(body.provider):
        bad("unknown voice")
    entry = next(
        (v for v in catalogue().get(body.provider, []) if v["id"] == body.id),
        None,
    )
    if not entry:
        bad("unknown voice")
    out = (
        settings.data
        / "cache/voices"
        / f"{body.provider}-{core.slugify(body.id)}.wav"
    )
    if not out.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
        if body.id == "ind":
            text = "Halo, saya suara bahasa Indonesia di Yatta."
        else:
            text = (
                f"Hi, I'm {entry['name']}. This is how your avatar will sound"
                " with my voice."
            )
        try:
            steps.synthesize(
                {"provider": body.provider, "id": body.id},
                text,
                None,
                out,
                settings.data / "cache/voices.log",
            )
        except steps.StepError as error:
            bad(error)
    return {"url": f"/media/voice/{out.name}"}


@router.post("/voices/clones", response_model=schemas.Voice, tags=["voices"])
def create_clone(body: schemas.CloneCreate, request: Request) -> dict:
    """Clones a voice from an uploaded recording.

    The voice is prepared in the background (a transcript of the recording
    and a sample line); it can be used once its state is ``ready``.
    """
    upload = own_upload(
        request, body.upload, "audio", "upload the recording first"
    )
    try:
        profile = services.create_clone(
            body.name.strip()[:60] or "My voice",
            upload["id"],
            body.consent,
            body.clip,
            body.text,
            guest=is_guest(request),
        )
    except (ValueError, KeyError) as error:
        bad(error)
    return {
        "id": profile["id"],
        "name": profile["name"],
        "state": profile["state"],
    }


@router.delete(
    "/voices/clones/{voice_id}", response_model=schemas.Ok, tags=["voices"]
)
def delete_clone(voice_id: str, request: Request) -> dict:
    """Deletes a cloned voice."""
    profile = next(
        (v for v in services.list_clones() if v["id"] == voice_id), None
    )
    if profile is None:
        not_found()
    guest_may_change(request, profile)
    try:
        services.delete_clone(voice_id)
    except KeyError:
        not_found()
    return {"ok": True}


# ---- uploads ----------------------------------------------------------------


def upload_folder(upload_id: str, request) -> tuple[Path, dict]:
    """Returns the folder and record of an upload this session may change.

    Unlike ``services.get_upload``, this includes uploads still in progress.
    """
    if not core.is_safe_id(upload_id):
        not_found()
    folder = settings.data / "uploads" / upload_id
    record = services.read_json(folder / "upload.json")
    if not record:
        not_found()
    guest_may_change(request, record)
    return folder, record


def is_image(path: str) -> bool:
    """Whether the file starts like a JPEG, PNG or WebP image.

    Checked by signature, not by name: ffprobe happily reads a text file as
    a "tty" video, and a script saved as .png must never be served back.
    """
    with open(path, "rb") as handle:
        head = handle.read(12)
    return (
        head.startswith(b"\xff\xd8\xff")
        or head.startswith(b"\x89PNG\r\n\x1a\n")
        or (head[:4] == b"RIFF" and head[8:12] == b"WEBP")
    )


def public_upload(record: dict) -> dict:
    """Returns the API form of an upload record, without server paths."""
    return {
        k: v
        for k, v in record.items()
        if k not in ("path", "partial", "received")
    }


@router.post("/uploads", response_model=schemas.UploadTicket, tags=["uploads"])
def start_upload(body: schemas.UploadStart, request: Request) -> dict:
    """Begins a chunked upload.

    Send the bytes with PUT /uploads/{id}?offset=N in chunks of at most
    ``chunk_limit`` bytes, then call POST /uploads/{id}/finish.
    """
    if body.size <= 0 or body.size > LIMITS[body.kind]:
        bad("file too large" if body.size > 0 else "empty file", 413)
    if (
        body.kind == "video"
        and shutil.disk_usage(settings.data).free
        < body.size + settings.min_free_gb * 1e9
    ):
        bad(
            f"not enough disk space: keep {settings.min_free_gb:.0f} GB free"
            " for training after the upload",
            507,
        )
    suffix = Path(body.name).suffix.lower()
    if suffix not in SUFFIXES[body.kind]:
        allowed = ", ".join(sorted(SUFFIXES[body.kind]))
        bad(f"unsupported file type {suffix or '(none)'}; use {allowed}", 415)
    upload_id = services.new_id("u")
    folder = settings.data / "uploads" / upload_id
    folder.mkdir(parents=True)
    safe = core.slugify(Path(body.name).stem, "file") + suffix
    (folder / safe).touch()
    services.write_json(
        folder / "upload.json",
        {
            "id": upload_id,
            "kind": body.kind,
            "name": body.name,
            "path": str(folder / safe),
            "size": body.size,
            "received": 0,
            "partial": True,
            "created": services.now(),
            "guest": is_guest(request),
        },
    )
    return {"id": upload_id, "chunk_limit": CHUNK_LIMIT}


@router.put(
    "/uploads/{upload_id}",
    response_model=schemas.UploadProgress,
    tags=["uploads"],
)
async def upload_chunk(upload_id: str, offset: int, request: Request) -> dict:
    """Stores the request body as the part of an upload starting at ``offset``.

    ``offset`` may be anything up to the bytes received so far, so a chunk
    whose reply was lost can be sent again.
    """
    folder, record = upload_folder(upload_id, request)
    if not record.get("partial"):
        bad("upload already finished")
    # A client may resend a chunk whose reply it never saw, so any offset up to
    # what has been stored is accepted; the file is cut back to it first.
    if not 0 <= offset <= record["received"]:
        bad(f"expected offset {record['received']}", 409)
    received = 0
    with open(record["path"], "r+b") as out:
        out.seek(offset)
        out.truncate()
        async for chunk in request.stream():
            received += len(chunk)
            if received > CHUNK_LIMIT or offset + received > record["size"]:
                out.truncate(offset)
                bad("chunk too large", 413)
            out.write(chunk)
    record["received"] = offset + received
    services.write_json(folder / "upload.json", record)
    return {"received": record["received"]}


@router.post(
    "/uploads/{upload_id}/finish",
    response_model=schemas.Upload,
    tags=["uploads"],
)
def finish_upload(upload_id: str, request: Request) -> dict:
    """Checks a fully received upload and makes it usable.

    Video and audio must be readable by FFmpeg, and images must be JPEG, PNG
    or WebP; a file that fails is deleted. Finishing an upload again returns
    the same record.
    """
    folder, record = upload_folder(upload_id, request)
    if not record.get("partial"):
        return public_upload(record)
    if record["received"] != record["size"]:
        bad(f"received {record['received']} of {record['size']} bytes")
    digest = hashlib.sha256()
    with open(record["path"], "rb") as handle:
        for block in iter(lambda: handle.read(8 * 1024 * 1024), b""):
            digest.update(block)
    record["sha256"] = digest.hexdigest()
    if record["kind"] in ("video", "audio"):
        seconds = steps.duration(record["path"])
        if not seconds:
            shutil.rmtree(folder)
            bad("could not read this file as " + record["kind"])
        record["seconds"] = round(seconds, 2)
    elif not is_image(record["path"]):
        shutil.rmtree(folder)
        bad("could not read this file as a JPEG, PNG or WebP image")
    record.pop("partial", None)
    record.pop("received", None)
    services.write_json(folder / "upload.json", record)
    return public_upload(record)


@router.get(
    "/backgrounds", response_model=list[schemas.Background], tags=["uploads"]
)
def backgrounds(request: Request) -> list[dict]:
    """Lists the background images this session may use."""
    return [
        {"id": b["id"], "name": b["name"], "url": f"/media/upload/{b['id']}"}
        for b in services.list_backgrounds()
        if b.get("guest") or not is_guest(request)
    ]


# ---- renders ----------------------------------------------------------------


def public_job(job: dict) -> dict:
    """Returns the API form of a render job, with its media and share links."""
    out = {k: v for k, v in job.items() if k != "audio_upload"}
    if job["state"] == "done":
        out["video_url"] = f"/media/render/{job['id']}/video.mp4"
        out["poster_url"] = f"/media/render/{job['id']}/poster.jpg"
    if job.get("published"):
        out["watch_url"] = f"/watch/{job['published']}"
    return out


def job_or_404(job_id: str, request) -> dict:
    """Returns the render ``job_id`` if this session may see it, else 404s."""
    try:
        job = renders().get(job_id)
    except KeyError:
        not_found()
    if is_guest(request) and not showcase.render_visible(job):
        not_found()
    return job


def check_guest_render(body: schemas.RenderCreate) -> None:
    """Rejects a guest's render request that goes beyond the showcase.

    Guests render only showcase avatars (or their own), with the engines and
    voices it allows, and short scripts.
    """
    if not showcase.avatar_visible(body.avatar, services.all_avatars()):
        bad("unknown avatar or speech model")
    if not showcase.engine_allowed(body.engine):
        bad("this engine is turned off for guests")
    voice = body.voice
    if not showcase.provider_allowed(voice.provider):
        bad("this voice is turned off for guests")
    if voice.provider == "clone" and not any(
        v["id"] == voice.id and showcase.voice_visible(v)
        for v in services.list_clones()
    ):
        bad("unknown voice")
    limit = showcase.config()["max_script_chars"]
    if voice.provider != "upload" and len(body.text) > limit:
        bad(
            f"guests can use up to {limit:,} characters"
            f" (about {limit // 15} s of speech)"
        )


@router.post("/renders", response_model=schemas.Render, tags=["renders"])
def create_render(body: schemas.RenderCreate, request: Request) -> dict:
    """Queues a video of an avatar speaking.

    Give ``text`` and a voice to say it, or set ``voice.provider`` to
    ``upload`` and pass a recording as ``audio_upload``. GET /renders/{id}
    shows the progress.
    """
    guest = is_guest(request)
    if guest:
        check_guest_render(body)
    job_request = body.model_dump() | {"guest": guest}
    voice = body.voice
    if voice.provider == "upload":
        job_request["audio_upload"] = own_upload(
            request, body.audio_upload, "audio", "upload the audio first"
        )["path"]
    else:
        if not body.text.strip():
            bad("write something for the avatar to say")
        if len(body.text) > MAX_SCRIPT_CHARS:
            bad(
                f"keep the script under {MAX_SCRIPT_CHARS:,} characters"
                " (about 5 minutes of speech)"
            )
        if voice.provider == "clone":
            try:
                if steps.clone_profile(voice.id or "").get("state") != "ready":
                    bad("this cloned voice is still being prepared")
            except steps.StepError as error:
                bad(error)
    background = job_request["background"]
    if background["type"] == "image":
        record = own_upload(
            request,
            background.get("upload"),
            "background",
            "unknown background image",
        )
        background = {
            "type": "image",
            "upload": record["id"],
            "path": record["path"],
        }
    job_request["background"] = {
        k: v for k, v in background.items() if v is not None
    }
    job_request["voice"] = {
        k: v for k, v in job_request["voice"].items() if v is not None
    }
    try:
        return public_job(renders().submit(job_request))
    except ValueError as error:
        bad(error)


@router.get("/renders", response_model=list[schemas.Render], tags=["renders"])
def list_renders(request: Request) -> list[dict]:
    """Lists the renders this session may see, newest first.

    Guests see their own renders, then the example videos.
    """
    jobs = renders().list()
    return [
        public_job(j)
        for j in (showcase.renders(jobs) if is_guest(request) else jobs)
    ]


@router.get(
    "/renders/{job_id}", response_model=schemas.Render, tags=["renders"]
)
def get_render(job_id: str, request: Request) -> dict:
    """Returns one render and its progress."""
    job = job_or_404(job_id, request)
    if is_guest(request) and not job.get("guest"):
        # An example video: apply its showcase title.
        job = next(iter(showcase.renders([job])), job)
    return public_job(job)


@router.delete("/renders/{job_id}", response_model=schemas.Ok, tags=["renders"])
def delete_render(job_id: str, request: Request) -> dict:
    """Deletes a finished, failed or cancelled render that is not shared."""
    guest_may_change(request, job_or_404(job_id, request))
    try:
        renders().delete(job_id)
    except ValueError as error:
        bad(error)
    return {"ok": True}


@router.post(
    "/renders/{job_id}/retry", response_model=schemas.Render, tags=["renders"]
)
def retry_render(job_id: str, request: Request) -> dict:
    """Queues a failed or cancelled render again with the same request."""
    guest_may_change(request, job_or_404(job_id, request))
    try:
        return public_job(renders().retry(job_id))
    except ValueError as error:
        bad(error)


@router.post(
    "/renders/{job_id}/publish", response_model=schemas.Render, tags=["renders"]
)
def publish(
    job_id: str, body: schemas.PublishRequest, request: Request
) -> dict:
    """Shares a finished render on a public page at /watch/<slug>.

    Anyone with the link can watch it without an access key. Publishing again
    keeps the link and can change the title.
    """
    job = job_or_404(job_id, request)
    guest_may_change(request, job)
    if job["state"] != "done":
        bad("render is not finished")
    title = (body.title or job["title"]).strip()[:120]
    slug = (
        job.get("published") or f"{core.slugify(title, 'video')}-{job_id[-4:]}"
    )
    return public_job(renders().update(job_id, published=slug, title=title))


@router.post(
    "/renders/{job_id}/unpublish",
    response_model=schemas.Render,
    tags=["renders"],
)
def unpublish(job_id: str, request: Request) -> dict:
    """Stops sharing a render; its /watch link stops working."""
    guest_may_change(request, job_or_404(job_id, request))
    return public_job(renders().update(job_id, published=None))


# ---- training ---------------------------------------------------------------


def public_training(avatar: dict) -> dict:
    """Returns the API form of a training record."""
    return {k: v for k, v in avatar.items() if k != "uploads"}


def training_or_404(avatar_id: str, request) -> dict:
    """Returns the training status of ``avatar_id``, or 404s."""
    if is_guest(request):  # guests cannot train, so no training is theirs
        not_found()
    try:
        return trainer().status(avatar_id)
    except KeyError:
        not_found()


@router.post("/trainings", response_model=schemas.Training, tags=["training"])
def create_training(body: schemas.TrainingCreate, request: Request) -> dict:
    """Creates a 3D avatar from uploaded videos; not available to guests.

    The server first proposes a face crop for each video (state ``framing``,
    then ``review``); POST /trainings/{id}/approve starts the training.
    """
    if is_guest(request):
        bad(GUEST_NO_TRAINING, 403)
    try:
        return public_training(
            trainer().create(
                body.name.strip() or "My avatar", body.uploads, body.consent
            )
        )
    except (ValueError, KeyError) as error:
        bad(error)


@router.get(
    "/trainings", response_model=list[schemas.Training], tags=["training"]
)
def list_trainings(request: Request) -> list[dict]:
    """Lists trained and training avatars, newest first (none for guests)."""
    return (
        []
        if is_guest(request)
        else [public_training(a) for a in trainer().list()]
    )


@router.get(
    "/trainings/{avatar_id}", response_model=schemas.Training, tags=["training"]
)
def get_training(avatar_id: str, request: Request) -> dict:
    """Returns a trained or training avatar and its progress."""
    return public_training(training_or_404(avatar_id, request))


@router.post(
    "/trainings/{avatar_id}/approve",
    response_model=schemas.Training,
    tags=["training"],
)
def approve_training(
    avatar_id: str, body: schemas.TrainingApprove, request: Request
) -> dict:
    """Approves the face crops and starts training the chosen speech models."""
    training_or_404(avatar_id, request)
    try:
        trainer().approve(
            avatar_id, [c.model_dump() for c in body.crops], body.features
        )
    except (ValueError, KeyError, subprocess.CalledProcessError) as error:
        bad(error)
    return public_training(trainer().status(avatar_id))


@router.post(
    "/trainings/{avatar_id}/retry",
    response_model=schemas.Training,
    tags=["training"],
)
def retry_training(avatar_id: str, request: Request) -> dict:
    """Restarts training that stopped before it finished."""
    training_or_404(avatar_id, request)
    try:
        trainer().retry(avatar_id)
    except ValueError as error:
        bad(error)
    return public_training(trainer().status(avatar_id))


@router.delete(
    "/trainings/{avatar_id}", response_model=schemas.Ok, tags=["training"]
)
def discard_training(avatar_id: str, request: Request) -> dict:
    """Deletes an avatar in review, or one that failed with no trained model."""
    avatar = training_or_404(avatar_id, request)
    if (
        avatar["state"] not in ("review", "failed")
        or avatar.get("active")
        or avatar.get("ready_features")
    ):
        bad(
            "only an avatar that is in review or failed without a trained"
            " model can be discarded"
        )
    shutil.rmtree(trainer().path(avatar_id))
    return {"ok": True}
