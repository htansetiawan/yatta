"""Runtime settings, read from the environment.

Everything specific to a machine or a person (data folders, host names, model
installs) comes from the process environment or from ``$YATTA_ENV_FILE``
(default ``~/.config/yatta/env``), a KEY=VALUE file kept outside the
repository. The process environment wins. The repository itself holds no
paths to anyone's data, no keys and no model weights.

Engine installs default to ``$YATTA_TOOLS`` (``~/.local/share/yatta/tools``),
laid out as ``src/<project>`` for source checkouts and
``envs/<name>/bin/python`` for their Python environments. Each path can also
be set on its own; see the README for the full list.
"""

import os
from dataclasses import dataclass, field
from pathlib import Path

HOME = Path.home()
PACKAGE = Path(__file__).resolve().parent


def read_env_file(path: Path) -> dict[str, str]:
    """Parses a KEY=VALUE file, skipping blank lines and ``#`` comments.

    Args:
        path: The file to read. A missing file gives an empty dict.

    Returns:
        The keys and values, with surrounding quotes removed from values.
    """
    values = {}
    if path.is_file():
        for line in path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip().strip("'\"")
    return values


_FILE = read_env_file(
    Path(os.environ.get("YATTA_ENV_FILE", HOME / ".config/yatta/env"))
)


def env(key: str, default: str = "") -> str:
    """Returns a setting from the environment, then the env file."""
    return os.environ.get(key, _FILE.get(key, default))


def env_path(key: str, default: Path | str) -> Path:
    """Returns a path setting with ``~`` expanded."""
    return Path(os.path.expanduser(env(key, str(default))))


def _tools(*parts: str) -> Path:
    return env_path("YATTA_TOOLS", HOME / ".local/share/yatta/tools").joinpath(
        *parts
    )


def _python(key: str, env_name: str):
    """A default factory for an interpreter in ``$YATTA_TOOLS/envs``."""
    return lambda: env_path(key, _tools("envs", env_name, "bin/python"))


@dataclass(frozen=True)
class Settings:
    """Every setting the server reads, built once at import as ``settings``."""

    data: Path = field(
        default_factory=lambda: env_path(
            "YATTA_DATA", HOME / ".local/share/yatta"
        )
    )
    auth_file: Path = field(
        default_factory=lambda: env_path(
            "YATTA_AUTH_FILE", HOME / ".config/yatta/auth.json"
        )
    )
    # Public host names, comma-separated. The first is canonical and the
    # others redirect to it. With none set, only localhost is served.
    hosts: tuple[str, ...] = field(
        default_factory=lambda: tuple(
            h.strip() for h in env("YATTA_HOSTS").split(",") if h.strip()
        )
    )
    web_dist: Path = field(
        default_factory=lambda: env_path(
            "YATTA_WEB_DIST", PACKAGE.parents[1] / "web/dist"
        )
    )
    # GaussianTalker checkout: its scripts train and render 3D avatars, and
    # its helper scripts prepare Quick avatars and lip-sync features.
    gaussian_talker: Path = field(
        default_factory=lambda: env_path(
            "GAUSSIAN_TALKER_ROOT", _tools("src/GaussianTalker")
        )
    )
    gaussian_talker_python: Path = field(
        default_factory=lambda: env_path(
            "GAUSSIAN_TALKER_PYTHON", _tools("envs/gaussiantalker/bin/python")
        )
    )
    # Python with face-alignment and OpenCV, for Quick avatar crops.
    face_python: Path = field(
        default_factory=lambda: env_path(
            "FACE_PYTHON",
            env_path(
                "GAUSSIAN_TALKER_PYTHON",
                _tools("envs/gaussiantalker/bin/python"),
            ),
        )
    )
    latentsync: Path = field(
        default_factory=lambda: env_path(
            "LATENTSYNC_ROOT", _tools("src/LatentSync")
        )
    )
    latentsync_python: Path = field(
        default_factory=_python("LATENTSYNC_PYTHON", "latentsync")
    )
    longcat: Path = field(
        default_factory=lambda: env_path(
            "LONGCAT_ROOT", _tools("src/LongCat-Video")
        )
    )
    longcat_python: Path = field(
        default_factory=_python("LONGCAT_PYTHON", "longcat")
    )
    comfyui: Path = field(
        default_factory=lambda: env_path("COMFYUI_ROOT", _tools("src/ComfyUI"))
    )
    comfyui_python: Path = field(
        default_factory=_python("COMFYUI_PYTHON", "comfyui")
    )
    comfyui_port: int = field(
        default_factory=lambda: int(env("YATTA_COMFYUI_PORT", "8188"))
    )
    kokoro_python: Path = field(
        default_factory=_python("KOKORO_PYTHON", "kokoro")
    )
    mms_python: Path = field(default_factory=_python("MMS_PYTHON", "tts"))
    deepspeech_python: Path = field(
        default_factory=_python("DEEPSPEECH_PYTHON", "deepspeech")
    )
    speechfeat_python: Path = field(
        default_factory=_python("SPEECHFEAT_PYTHON", "speechfeat")
    )
    # F5-TTS voice cloning through the narrate command-line tool.
    narrate: Path = field(
        default_factory=lambda: env_path(
            "NARRATE_BIN", _tools("src/narrate/narrate")
        )
    )
    gpu_poll_seconds: int = field(
        default_factory=lambda: int(env("YATTA_GPU_POLL", "1800"))
    )
    min_free_gb: float = field(
        default_factory=lambda: float(env("YATTA_MIN_FREE_GB", "15"))
    )
    training_configs: Path = field(
        default_factory=lambda: env_path(
            "YATTA_TRAINING_CONFIGS", PACKAGE / "training/configs"
        )
    )
    # Clip list for the blind rating study (see yatta.study).
    study_manifest: Path = field(
        default_factory=lambda: env_path(
            "YATTA_STUDY_MANIFEST",
            env_path("YATTA_DATA", HOME / ".local/share/yatta")
            / "study/manifest.json",
        )
    )
    elevenlabs_api_key: str = field(
        default_factory=lambda: env("ELEVENLABS_API_KEY")
    )

    @property
    def canonical_host(self) -> str:
        """The host used in share links: the first of ``hosts``."""
        return self.hosts[0] if self.hosts else "localhost"

    def gt(self, *parts: str) -> Path:
        """A path inside the GaussianTalker checkout."""
        return self.gaussian_talker.joinpath(*parts)


settings = Settings()
