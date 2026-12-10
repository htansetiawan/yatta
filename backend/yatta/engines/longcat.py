"""Expressive: LongCat-Video-Avatar 1.5 makes the whole video from one photo.

Head, face and shoulders move with the speech, so the motion is not limited
to the avatar's footage; the price is identity drift and slow renders. The
model is Meituan's, MIT-licensed. It runs through ``scripts/run_longcat.py``
in the GaussianTalker checkout, with the int8 DiT and the 8-step distilled
LoRA.
"""

from pathlib import Path

from yatta import steps
from yatta.config import settings
from yatta.engines.base import Engine, RenderJob, face_photo

GT_ROOT = settings.gaussian_talker
LONGCAT_ROOT = settings.longcat
LONGCAT_PYTHON = settings.longcat_python
RUNNER = GT_ROOT / "scripts/run_longcat.py"
WEIGHTS = LONGCAT_ROOT / "weights"


class LongCat(Engine):
    """Generates a talking video from the avatar's photo."""

    id = "longcat"
    name = "Expressive"
    model = "LongCat-Video-Avatar 1.5"
    summary = "Generated from one photo · head and face move freely"
    badge = "Experimental"
    needs = "photo"
    background_note = "Keeps the room from the avatar's photo."
    min_free_mib = 40000
    load_seconds = 240
    seconds_per_second = 45
    licence = "MIT"

    def available(self) -> bool:
        """Tells whether the environment, runner and weights are installed."""
        return (
            LONGCAT_PYTHON.is_file()
            and RUNNER.is_file()
            and (
                WEIGHTS
                / "LongCat-Video-Avatar-1.5/base_model_int8"
                / "quantized_model.safetensors.index.json"
            ).is_file()
            and (
                WEIGHTS
                / "LongCat-Video/text_encoder/model.safetensors.index.json"
            ).is_file()
        )

    def render(self, job: RenderJob) -> Path:
        """Generates the video from the avatar's photo and the speech.

        Raises:
            StepError: The runner failed or wrote no video.
        """
        photo = face_photo(job.variant, job.log)
        out = job.dir / "longcat.mp4"
        steps.run(
            [
                LONGCAT_PYTHON,
                RUNNER,
                "--image",
                photo,
                "--audio",
                job.speech,
                "--out",
                out,
            ],
            job.log,
            env={"PYTHONUNBUFFERED": "1", "LONGCAT_ROOT": str(LONGCAT_ROOT)},
        )
        if not out.is_file():
            raise steps.StepError("LongCat produced no video")
        return out

    def cleanup(self, job: RenderJob, output: Path) -> None:
        """Removes the raw video and the runner's report beside it."""
        output.unlink(missing_ok=True)
        output.with_suffix(".json").unlink(missing_ok=True)
