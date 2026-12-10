"""Realistic: LatentSync 1.6 keeps real footage and regenerates the mouth."""

import shutil
from pathlib import Path

from yatta import steps
from yatta.config import settings
from yatta.engines.base import Engine, RenderJob, face_clip

# bytedance/LatentSync a229c39 with the 1.6 checkpoints.
LATENTSYNC_ROOT = settings.latentsync
LATENTSYNC_PYTHON = settings.latentsync_python


class LatentSync(Engine):
    """Lip-syncs the avatar's face clip to the speech."""

    id = "latentsync"
    name = "Realistic"
    model = "LatentSync 1.6"
    summary = "Your real footage, new mouth"
    badge = "Recommended"
    needs = "clip"
    min_free_mib = 20000  # Inference peaks near 18 GB.
    load_seconds = 60
    seconds_per_second = 13  # Measured on an RTX PRO 5000.
    licence = "Apache-2.0"

    def available(self) -> bool:
        """Tells whether the checkpoint and the environment are installed."""
        return (
            LATENTSYNC_ROOT / "checkpoints/latentsync_unet.pt"
        ).is_file() and LATENTSYNC_PYTHON.is_file()

    def render(self, job: RenderJob, steps_count: int = 20) -> Path:
        """Runs LatentSync's inference script on the face clip.

        If the speech outlasts the clip, LatentSync plays the clip back and
        forth.

        Args:
            job: The render.
            steps_count: Diffusion steps.

        Returns:
            The lip-synced MP4.

        Raises:
            StepError: Inference failed or wrote no video.
        """
        base = face_clip(job.variant, job.log)
        out = job.dir / "latentsync.mp4"
        steps.run(
            [
                LATENTSYNC_PYTHON,
                "-m",
                "scripts.inference",
                "--unet_config_path",
                "configs/unet/stage2_512.yaml",
                "--inference_ckpt_path",
                "checkpoints/latentsync_unet.pt",
                "--inference_steps",
                str(steps_count),
                "--guidance_scale",
                "1.5",
                "--enable_deepcache",
                "--seed",
                "1247",
                "--temp_dir",
                job.dir / "latentsync-tmp",
                "--video_path",
                base,
                "--audio_path",
                job.speech,
                "--video_out_path",
                out,
            ],
            job.log,
            # The script, its configs and checkpoints are found from here.
            cwd=LATENTSYNC_ROOT,
            env={"PYTHONUNBUFFERED": "1"},
        )
        shutil.rmtree(job.dir / "latentsync-tmp", ignore_errors=True)
        if not out.is_file():
            raise steps.StepError("LatentSync produced no video")
        return out
