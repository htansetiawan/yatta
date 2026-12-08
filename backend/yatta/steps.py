"""Steps every render shares, whichever engine draws the video.

Speech comes from ElevenLabs, Kokoro, Meta MMS, a cloned voice (narrate,
F5-TTS) or an upload, and is levelled and padded into a 16 kHz mono WAV.
Engines (``yatta.engines``) turn that WAV into a video, and ``encode`` makes
the final H.264 MP4 and its poster.
"""

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from yatta import core, elevenlabs
from yatta.config import PACKAGE, settings

# The GaussianTalker checkout, which has the MMS speech script.
GT_ROOT = settings.gaussian_talker
MMS_PYTHON = settings.mms_python
KOKORO_PYTHON = settings.kokoro_python
KOKORO_SCRIPT = PACKAGE.parent / "scripts/kokoro_tts.py"
NARRATE = settings.narrate
MAX_SECONDS = 300  # Longest speech a render accepts.


class StepError(RuntimeError):
    """A step failed.

    The message is shown to the user, so it should not contain server paths;
    the command and its output are in the step's log.
    """


def command_name(command: Sequence[str | Path]) -> str:
    """Returns what a command runs, for error messages.

    For a Python interpreter that is the script or ``-m`` module it runs, so
    a failure names ``reproduce.py`` rather than ``python``.
    """
    program = Path(str(command[0])).name
    args = [str(c) for c in command[1:]]
    if not program.startswith("python") or not args:
        return program
    if args[0] == "-m" and len(args) > 1:
        return args[1]
    if args[0].startswith("-"):
        return program
    return Path(args[0]).name


def run(
    command: Sequence[str | Path],
    log: Path,
    cwd: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> None:
    """Runs a command, appending the command line and its output to a log.

    Args:
        command: The program and its arguments.
        log: The log file, created if missing.
        cwd: Working directory; by default the server's own. Pass a checkout
            for tools that find their files relative to it.
        env: Variables added to the server's environment.

    Raises:
        StepError: The command exited with a non-zero status.
    """
    with open(log, "a") as out:
        out.write("$ " + " ".join(str(c) for c in command) + "\n")
        out.flush()
        result = subprocess.run(
            [str(c) for c in command],
            cwd=cwd,
            stdout=out,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            env={**os.environ, **(env or {})},
        )
    if result.returncode != 0:
        raise StepError(
            f"{command_name(command)} failed (exit {result.returncode})"
        )


def ffmpeg(args: Sequence[str | Path], log: Path) -> None:
    """Runs ffmpeg quietly, overwriting outputs; see ``run``."""
    run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-nostdin",
            "-y",
            *args,
        ],
        log,
    )


def mean_volume(path: str | Path) -> float | None:
    """Returns a recording's mean volume in dB, or None if it is silent."""
    out = subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-i",
            str(path),
            "-af",
            "volumedetect",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
    )
    return core.parse_mean_volume(out.stderr)


def duration(path: str | Path) -> float | None:
    """Returns a media file's length in seconds, or None if ffprobe can't."""
    out = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "csv=p=0",
            str(path),
        ],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
    )
    try:
        return float(out.stdout.strip())
    except ValueError:
        return None


def image_size(path: str | Path) -> tuple[int, int]:
    """Returns (width, height) of an image or of a video's first stream."""
    out = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height",
            "-of",
            "csv=p=0",
            str(path),
        ],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
    )
    width, height = out.stdout.strip().split(",")[:2]
    return int(width), int(height)


# ---- speech -----------------------------------------------------------------


def synthesize(
    voice: Mapping[str, str],
    text: str,
    upload: str | Path | None,
    out_wav: Path,
    log: Path,
) -> None:
    """Makes the speech for a job as a WAV file.

    Args:
        voice: ``{"provider": ..., "id": ...}``. The provider is
            "elevenlabs", "kokoro", "mms" or "clone", with the voice's id, or
            "upload", which uses ``upload`` instead of ``text``.
        text: What to say.
        upload: An uploaded recording, for the "upload" provider.
        out_wav: Where to write the speech.
        log: The job's log.

    Raises:
        StepError: The voice is unknown or not ready, or synthesis failed.
    """
    provider = voice["provider"]
    if provider == "elevenlabs":
        voices = json.loads((PACKAGE / "catalog/voices.json").read_text())
        run(
            [
                sys.executable,
                "-m",
                "yatta.elevenlabs",
                "--voice",
                voice["id"],
                "--text",
                text,
                "--output",
                out_wav,
                "--model",
                voices["elevenlabs_model"],
            ],
            log,
        )
    elif provider == "clone":
        profile = clone_profile(voice["id"])
        if profile.get("state") != "ready":
            raise StepError("this cloned voice is not ready yet")
        narrate(profile, text, out_wav, log)
    elif provider == "kokoro":
        if not kokoro_available():
            raise StepError("Kokoro is not installed on the server")
        run(
            [
                KOKORO_PYTHON,
                KOKORO_SCRIPT,
                "--voice",
                voice["id"],
                "--text",
                text,
                "--output",
                out_wav,
            ],
            log,
        )
    elif provider == "mms":
        run(
            [
                MMS_PYTHON,
                GT_ROOT / "scripts/synthesize_speech.py",
                "--lang",
                voice["id"],
                "--text",
                text,
                "--output",
                out_wav,
            ],
            log,
        )
    elif provider == "upload":
        if not upload or not Path(upload).is_file():
            raise StepError("uploaded audio is missing")
        ffmpeg(
            [
                "-i",
                upload,
                "-vn",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-c:a",
                "pcm_s16le",
                out_wav,
            ],
            log,
        )
    else:
        raise StepError(f"unknown voice provider {provider}")


def kokoro_available() -> bool:
    """Tells whether Kokoro's environment and script are installed."""
    return Path(KOKORO_PYTHON).is_file() and KOKORO_SCRIPT.is_file()


def clone_available() -> bool:
    """Tells whether the narrate tool for cloned voices is installed."""
    return NARRATE.is_file()


def clone_profile(voice_id: str) -> dict[str, Any]:
    """Reads a cloned voice's ``voice.json``.

    Raises:
        StepError: The id is not a safe folder name or the voice is unknown.
    """
    if not core.is_safe_id(voice_id):
        raise StepError("bad voice id")
    path = core.DATA / "voices" / voice_id / "voice.json"
    if not path.is_file():
        raise StepError("unknown cloned voice")
    return json.loads(path.read_text())


def narrate(
    profile: Mapping[str, Any],
    text: str,
    out_wav: Path,
    log: Path,
    out_dir: Path | None = None,
) -> dict[str, Any]:
    """Speaks text in a cloned voice with narrate (F5-TTS).

    Args:
        profile: The voice's ``voice.json``: its reference recording, and
            optionally a clip of it and that clip's transcript.
        text: What to say.
        out_wav: Where to write the speech, as 16 kHz mono WAV.
        log: The job's log.
        out_dir: narrate's working folder, emptied first; by default
            ``narrate/`` beside ``out_wav``.

    Returns:
        narrate's ``narration.json`` report.

    Raises:
        StepError: narrate failed or produced no audio.
    """
    folder = Path(out_dir or Path(out_wav).parent / "narrate")
    shutil.rmtree(folder, ignore_errors=True)
    command = [
        NARRATE,
        "--voice",
        profile["reference"],
        "--text",
        text,
        "--out",
        folder,
    ]
    if profile.get("clip"):
        command += ["--clip", profile["clip"]]
    if profile.get("text"):
        command += ["--voice-text", profile["text"]]
    run(command, log)
    takes = sorted(folder.glob("*.mp3"))
    if not takes:
        raise StepError("narrate produced no audio")
    ffmpeg(
        [
            "-i",
            takes[0],
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            out_wav,
        ],
        log,
    )
    return json.loads((folder / "narration.json").read_text())


def level_audio(
    raw_wav: Path,
    reference_wav: Path | None,
    out_wav: Path,
    log: Path,
    lead: float = 0.2,
    tail: float = 0.4,
) -> tuple[float, float]:
    """Matches speech to the avatar's training level and pads it.

    DeepSpeech features change with loudness, so speech for a GaussianTalker
    avatar must sit at the level of the audio it was trained on.

    Args:
        raw_wav: The speech.
        reference_wav: The avatar's training audio; None leaves the level.
        out_wav: Where to write the result, as 16 kHz mono WAV.
        log: The job's log.
        lead: Silence added before the speech, in seconds.
        tail: Silence added after it, in seconds.

    Returns:
        (gain in dB, length in seconds) of the result.

    Raises:
        StepError: The speech is longer than ``MAX_SECONDS``.
    """
    gain = (
        core.gain_db(mean_volume(reference_wav), mean_volume(raw_wav))
        if reference_wav
        else 0.0
    )
    delay = int(lead * 1000)
    ffmpeg(
        [
            "-i",
            raw_wav,
            "-af",
            f"volume={gain}dB,adelay={delay}|{delay},apad=pad_dur={tail}",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            out_wav,
        ],
        log,
    )
    seconds = duration(out_wav) or 0
    if seconds > MAX_SECONDS:
        raise StepError(
            f"speech is {seconds:.0f} s; Yatta renders at most {MAX_SECONDS} s"
        )
    return gain, seconds


def elevenlabs_available() -> bool:
    """Tells whether an ElevenLabs API key is configured.

    See ``yatta.elevenlabs.read_api_key`` for where it is looked up.
    """
    return bool(elevenlabs.read_api_key())


# ---- video ------------------------------------------------------------------


def encode(video: Path, out_mp4: Path, poster: Path, log: Path) -> None:
    """Encodes an engine's output as the final MP4 and grabs a poster frame.

    H.264 and AAC with the index at the front, so browsers start playing
    before the download ends.
    """
    ffmpeg(
        [
            "-i",
            video,
            "-c:v",
            "libx264",
            "-crf",
            "18",
            "-preset",
            "medium",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "160k",
            "-movflags",
            "+faststart",
            out_mp4,
        ],
        log,
    )
    ffmpeg(
        ["-ss", "0.6", "-i", out_mp4, "-frames:v", "1", "-q:v", "3", poster],
        log,
    )


def poster_for(video: Path, out_jpg: Path, log: Path, at: float = 1.0) -> None:
    """Saves the frame at ``at`` seconds as a JPEG, creating its folder."""
    out_jpg.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg(
        ["-ss", str(at), "-i", video, "-frames:v", "1", "-q:v", "3", out_jpg],
        log,
    )
