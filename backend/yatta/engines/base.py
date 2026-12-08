"""What every video engine provides, and the avatar inputs engines ask for.

An avatar gives an engine either a face clip (a silent video of the face) or
a face photo taken from that clip; both are cached under ``<data>/cache``.
"""

import hashlib
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from yatta import core, steps

# A trained avatar's face clip is the last 30 s of its video, the part held
# out of training.
BASE_SECONDS = 30


@dataclass
class RenderJob:
    """One render as an engine sees it."""

    id: str
    dir: Path
    avatar: dict[str, Any]
    variant: dict[str, Any]
    speech: Path  # 16 kHz mono WAV, levelled and padded.
    seconds: float
    background: dict[str, Any]
    log: Path
    # status(state, detail, **fields) updates the job record.
    status: Callable[..., None]
    # The script, when the speech was made from one; empty for uploaded or
    # recorded audio.
    text: str = ""
    # Video frames to render, for engines that know it before rendering.
    frames: int = 0


class Engine:
    """A model that turns an avatar's look plus speech into a talking video.

    Subclasses set the class attributes, which the web app's engine picker
    shows through /api/v1/engines, and implement ``render``. List the
    subclass in ``yatta.engines.ENGINES`` to add it to the studio.
    """

    id = ""  # Stable key stored in jobs.
    name = ""  # Picker title, e.g. "Realistic".
    model = ""  # The model behind it, e.g. "LatentSync 1.6".
    summary = ""  # One line under the title.
    badge: str | None = None  # E.g. "Recommended", "Experimental".
    # What the avatar must provide: "clip" (video of the face), "photo" (a
    # frame of it) or "trained" (a GaussianTalker model).
    needs = "clip"
    backgrounds = False  # Can replace the background.
    # Offers the avatar's speech-feature variants (GaussianTalker).
    speech_models = False
    background_note = "Keeps the room from the recording."
    min_free_mib = 12000  # Free GPU memory to wait for.
    load_seconds = 0.0  # Rough fixed cost per render (loading models).
    seconds_per_second = 1.0  # Rough render time per second of speech.
    licence = ""

    def available(self) -> bool:
        """Tells whether the code, environment and weights are installed."""
        return True

    def supports(self, avatar: dict[str, Any]) -> bool:
        """Tells whether the avatar provides what this engine needs."""
        if self.needs == "trained":
            return any(v.get("model") for v in avatar["variants"])
        return any(v.get("base") or v.get("data") for v in avatar["variants"])

    def estimate(self, seconds: float) -> float:
        """Returns the rough render time, in seconds, for this much speech."""
        return self.load_seconds + seconds * self.seconds_per_second

    def speed(self) -> str:
        """Returns the picker's speed line, e.g. '~2 min per 10 s of speech'."""
        per_ten = self.estimate(10)
        return (
            f"~{per_ten:.0f} s per 10 s of speech"
            if per_ten < 90
            else f"~{per_ten / 60:.0f} min per 10 s of speech"
        )

    def prepare(self, job: RenderJob) -> None:
        """Does the CPU work that comes before waiting for the GPU."""

    def render(self, job: RenderJob) -> Path:
        """Draws the video.

        Returns:
            A video whose audio track is the job's speech; the queue encodes
            it into the final MP4.
        """
        raise NotImplementedError

    def cleanup(self, job: RenderJob, output: Path) -> None:
        """Removes intermediate files once the final MP4 exists."""
        if output.parent == job.dir:
            output.unlink(missing_ok=True)

    def info(self) -> dict[str, Any]:
        """Returns the engine as /api/v1/engines lists it."""
        return {
            "id": self.id,
            "name": self.name,
            "model": self.model,
            "summary": self.summary,
            "badge": self.badge,
            "needs": self.needs,
            "backgrounds": self.backgrounds,
            "speech_models": self.speech_models,
            "background_note": self.background_note,
            "speed": self.speed(),
            "licence": self.licence,
            "available": self.available(),
        }


# ---- avatar inputs ----------------------------------------------------------


def identity_video(identity: str | Path) -> Path:
    """Returns a trained avatar's normalized video.

    Studio avatars call it ``video.mp4``; research datasets name it after the
    person, so take the folder's first .mp4.

    Raises:
        StepError: The folder has no video.
    """
    videos = sorted(p for p in Path(identity).glob("*.mp4") if p.is_file())
    if not videos:
        raise steps.StepError("the avatar's source video is missing")
    return videos[0]


def cache_key(source: Path, *extra: object) -> str:
    """Returns a short hash naming a cache entry derived from a file.

    The file's path, size and modification time go into it, so editing or
    replacing the file makes a new entry. ``extra`` adds the settings the
    entry was made with.
    """
    stat = Path(source).stat()
    text = ":".join(
        str(part) for part in (source, stat.st_size, stat.st_mtime_ns, *extra)
    )
    return hashlib.sha1(text.encode(), usedforsecurity=False).hexdigest()[:16]


def face_clip(variant: dict[str, Any], log: Path) -> Path:
    """Returns a silent video of the avatar's face.

    A Quick avatar's clip as is; for a trained avatar, the last BASE_SECONDS
    of its video, cut once and cached.
    """
    if variant.get("base"):
        return Path(variant["base"])
    source = identity_video(variant["data"]).resolve()
    # Kept under cache/latentsync, the engine it was first made for, so
    # clips cut for earlier renders are reused.
    out = (
        core.DATA
        / "cache"
        / "latentsync"
        / f"{cache_key(source, BASE_SECONDS)}.mp4"
    )
    if not out.is_file():
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(out.stem + ".tmp.mp4")
        steps.ffmpeg(
            [
                "-sseof",
                f"-{BASE_SECONDS}",
                "-i",
                source,
                "-an",
                "-c:v",
                "libx264",
                "-crf",
                "12",
                "-pix_fmt",
                "yuv420p",
                tmp,
            ],
            log,
        )
        os.replace(tmp, out)
    return out


def face_photo(variant: dict[str, Any], log: Path, at: float = 0.5) -> Path:
    """Returns a PNG still of the face, taken ``at`` seconds into the clip.

    For engines that start from one image.
    """
    clip = face_clip(variant, log).resolve()
    out = core.DATA / "cache" / "photos" / f"{cache_key(clip, at)}.png"
    if not out.is_file():
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(out.stem + ".tmp.png")
        steps.ffmpeg(["-ss", str(at), "-i", clip, "-frames:v", "1", tmp], log)
        os.replace(tmp, out)
    return out
