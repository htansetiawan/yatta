"""Fast: a GaussianTalker 3D avatar trained on the person, driven by speech.

Every render works in its own job folder. The avatar's dataset and model are
linked, never written: the job's ``data/`` mirrors the identity folder with
symlinks, but has its own ``bc.jpg`` (background), its own
``transforms_val.json`` (validation head poses looped back and forth to the
speech length) and the speech files; the job's ``model/`` links the trained
point cloud, so upstream's render outputs land in the job folder.

Two slim stand-ins make loading fast without changing the frames.
``track_params.pt`` is a cached copy whose per-frame mesh vertices are
replaced by their average (all the reader uses them for); cameras need only
``euler`` and ``trans``, but upstream loads the whole file (3.6-5.6 GB) six
times per render. ``transforms_train.json`` keeps two training frames;
training cameras only feed the camera extent and timeline, which are used
when initializing a new point cloud, never when rendering a trained one.
"""

import json
import os
import shutil
from pathlib import Path
from typing import Any

from yatta import core, steps
from yatta.config import settings
from yatta.engines.base import Engine, RenderJob, cache_key

GT_ROOT = settings.gaussian_talker
GT_PYTHON = settings.gaussian_talker_python
DEEPSPEECH_PYTHON = settings.deepspeech_python
SPEECHFEAT_PYTHON = settings.speechfeat_python
# Files the job writes itself instead of linking from the identity folder.
OWN_FILES = {
    "bc.jpg",
    "transforms_val.json",
    "transforms_train.json",
    "track_params.pt",
    "speech.wav",
    "speech.npy",
}
SLIM = core.DATA / "cache" / "slim"
# Averages the per-frame mesh vertices; run with GaussianTalker's Python
# because the file is a torch pickle.
_SLIM_SCRIPT = (
    "import sys, torch; "
    "d = torch.load(sys.argv[1], weights_only=False); "
    "d['vertices'] = d['vertices'].mean(dim=0, keepdim=True); "
    "torch.save(d, sys.argv[2])"
)


class GaussianTalker(Engine):
    """Renders a trained GaussianTalker avatar."""

    id = "gaussiantalker"
    name = "Fast"
    model = "GaussianTalker"
    summary = "3D avatar trained on you · custom backgrounds"
    needs = "trained"
    backgrounds = True
    speech_models = True
    background_note = ""
    load_seconds = 15
    seconds_per_second = 0.5
    licence = "Research only"

    def available(self) -> bool:
        """Tells whether GaussianTalker's environment is installed."""
        return GT_PYTHON.is_file()

    def speed(self) -> str:
        """Returns the picker's speed line."""
        return "~20 s per video"

    def prepare(self, job: RenderJob) -> None:
        """Extracts speech features and builds the job's dataset."""
        job.status("features", "Reading the speech")
        data = job.dir / "data"
        frames = extract_features(
            job.variant["feature"], job.speech, data / "speech.npy", job.log
        )
        make_dataset(job.variant["data"], data, frames, job.log)
        make_background(
            job.background,
            Path(job.variant["data"]) / "bc.jpg",
            data / "bc.jpg",
            job.log,
        )
        job.frames = frames

    def render(self, job: RenderJob) -> Path:
        """Renders the frames ``prepare`` counted; returns the MOV."""
        job.status(
            "rendering", f"Rendering {job.frames} frames", frames=job.frames
        )
        return render(job.dir, job.variant, job.log)

    def cleanup(self, job: RenderJob, output: Path) -> None:
        """Removes upstream's render outputs from the job folder."""
        shutil.rmtree(
            job.dir / "render" / "model" / "custom", ignore_errors=True
        )


def extract_features(feature: str, wav: Path, out_npy: Path, log: Path) -> int:
    """Extracts a speech feature from a WAV file into a .npy array.

    Args:
        feature: A key of ``core.FEATURES`` with channels.
        wav: The speech.
        out_npy: Where to write the features.
        log: The job's log.

    Returns:
        The number of video frames the features cover.

    Raises:
        StepError: The feature is unknown, or the array has the wrong shape.
    """
    if feature == "deepspeech":
        steps.run(
            [
                DEEPSPEECH_PYTHON,
                GT_ROOT / "scripts/extract_deepspeech.py",
                "--wav",
                wav,
                "--output",
                out_npy,
            ],
            log,
        )
    elif feature in core.FEATURES and core.FEATURES[feature][1]:
        steps.run(
            [
                SPEECHFEAT_PYTHON,
                GT_ROOT / "scripts/extract_speech_features.py",
                "--model",
                feature,
                "--wav",
                wav,
                "--output",
                out_npy,
            ],
            log,
        )
    else:
        raise steps.StepError(f"unknown speech features {feature}")
    shape = core.npy_shape(out_npy)
    expected = core.FEATURES[feature][1]
    if len(shape) != 3 or shape[2] != expected:
        raise steps.StepError(
            f"features {shape} do not match {feature} ({expected} channels)"
        )
    return shape[0]


def make_background(
    spec: dict[str, Any], reference_bc: Path, out_jpg: Path, log: Path
) -> None:
    """Writes the job's background at the size of the avatar's own.

    Args:
        spec: ``{"type": "original"}``, ``{"type": "color", "value":
            "#rrggbb"}`` or ``{"type": "image", "path": ...}``; an image is
            scaled to cover the frame and cropped.
        reference_bc: The avatar's background, which sets the size.
        out_jpg: Where to write the background.
        log: The job's log.

    Raises:
        StepError: The type or the colour is not valid.
    """
    width, height = steps.image_size(reference_bc)
    kind = spec.get("type", "original")
    if kind == "original":
        shutil.copyfile(reference_bc, out_jpg)
    elif kind == "color":
        value = spec.get("value", "#ffffff").lstrip("#")
        if len(value) != 6 or any(
            c not in "0123456789abcdefABCDEF" for c in value
        ):
            raise steps.StepError(f"bad colour {spec.get('value')}")
        steps.ffmpeg(
            [
                "-f",
                "lavfi",
                "-i",
                f"color=c=0x{value}:s={width}x{height}",
                "-frames:v",
                "1",
                "-q:v",
                "2",
                out_jpg,
            ],
            log,
        )
    elif kind == "image":
        steps.ffmpeg(
            [
                "-i",
                spec["path"],
                "-vf",
                f"scale={width}:{height}:force_original_aspect_ratio=increase,"
                f"crop={width}:{height},setsar=1",
                "-frames:v",
                "1",
                "-q:v",
                "2",
                out_jpg,
            ],
            log,
        )
    else:
        raise steps.StepError(f"unknown background type {kind}")


def slim_track_params(identity: str | Path, log: Path) -> Path:
    """Returns a cached copy of track_params.pt with one averaged mesh.

    The reader averages ``vertices`` over all frames for an initial point
    cloud, which a trained model never uses, so a single frame holding that
    average gives it the same mean from a small fraction of the data.
    """
    source = (Path(identity) / "track_params.pt").resolve()
    out = SLIM / cache_key(source) / "track_params.pt"
    if not out.is_file():
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(".tmp")
        steps.run([GT_PYTHON, "-c", _SLIM_SCRIPT, source, tmp], log)
        os.replace(tmp, out)
        (out.parent / "source.txt").write_text(f"{source}\n")
    return out


def make_dataset(
    identity: str | Path, job_data: Path, frames: int, log: Path
) -> None:
    """Builds the job's dataset from the avatar's identity folder.

    Everything is a symlink except the looped validation poses, the slim
    training frames and the slim track_params.pt.

    Args:
        identity: The avatar's identity folder.
        job_data: The job's ``data/`` folder.
        frames: Length of the speech in video frames.
        log: The job's log.
    """
    identity = Path(identity)
    job_data.mkdir(parents=True, exist_ok=True)
    for entry in identity.iterdir():
        if entry.name in OWN_FILES:
            continue
        link = job_data / entry.name
        if not link.exists() and not link.is_symlink():
            link.symlink_to(entry.resolve())
    transforms = json.loads((identity / "transforms_val.json").read_text())
    transforms["frames"] = core.extend_frames(transforms["frames"], frames)
    (job_data / "transforms_val.json").write_text(json.dumps(transforms))
    train = json.loads((identity / "transforms_train.json").read_text())
    train["frames"] = core.slim_train_frames(train["frames"])
    (job_data / "transforms_train.json").write_text(json.dumps(train))
    (job_data / "track_params.pt").symlink_to(slim_track_params(identity, log))


def make_model(trained_model: str | Path, job_model: Path) -> None:
    """Links a trained model's config and point clouds into the job.

    Upstream writes renders inside the model folder, so they then land under
    ``job_model`` and the trained model stays untouched.
    """
    trained_model = Path(trained_model)
    job_model.mkdir(parents=True, exist_ok=True)
    for name in ("cfg_args", "point_cloud"):
        link = job_model / name
        if not link.exists() and not link.is_symlink():
            link.symlink_to((trained_model / name).resolve())


def render(job_dir: Path, variant: dict[str, Any], log: Path) -> Path:
    """Renders the job's dataset with the variant's model.

    Args:
        job_dir: The job folder; its ``data/`` holds speech named ``speech``.
        variant: The avatar variant: model, config and iteration.
        log: The job's log.

    Returns:
        The rendered MOV, with the speech as its audio.

    Raises:
        StepError: The render failed or wrote no video.
    """
    model = job_dir / "render" / "model"
    make_model(variant["model"], model)
    iteration = variant.get("iteration", 10000)
    steps.run(
        [
            GT_PYTHON,
            GT_ROOT / "scripts/reproduce.py",
            "render",
            "--data",
            job_dir / "data",
            "--config",
            variant["config"],
            "--model",
            model,
            "--iteration",
            str(iteration),
            "--batch",
            "8",
            "--audio",
            "speech",
            "--report",
            job_dir / "render.json",
        ],
        log,
        env={
            "OMP_NUM_THREADS": "1",
            "PYTHONUNBUFFERED": "1",
            "GT_RENDER_LEAN": "1",
        },
    )
    mov = (
        model
        / f"custom/ours_{iteration}/renders"
        / f"render_custom_{iteration}iter_renders.mov"
    )
    if not mov.is_file():
        raise steps.StepError("GaussianTalker produced no video")
    return mov
