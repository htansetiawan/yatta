"""Lifelike: MiniMax H3 (reference-to-video) generates the video from one photo of the avatar, animated to the speech.

It runs locally through ComfyUI (``scripts/run_minimax_h3.py`` in the research repository, experiment 007); nothing is
sent to MiniMax. H3 makes at most about 15 s per generation and regenerates the speech it is given as a voice
reference: with the exact words in its prompt it says them correctly (word error rate 0.00 in experiment 007), without
them it babbles. So the speech is transcribed with Whisper (word timings), cut between words into pieces of up to 13 s,
and each piece is generated from the same photo with its audio as the voice and its words in the prompt. With a script, each
piece's words come from the script itself, matched to the transcript (Whisper mishears names and acronyms). H3 speaks
a little slower than the reference, so each piece gets 5 % + 0.2 s more frames (with 12 % it repeated a phrase to fill
the time), and the final video keeps H3's own soundtrack (which matches the lips), with each piece's trailing silence
trimmed before joining.

ComfyUI runs with --disable-pinned-memory: pinning took ~11 GB of RAM on top of the model, and on a 31 GB machine the
Whisper word check between takes then ran it out of memory (the system killed ComfyUI mid-render).

ComfyUI is started for each render, as its own systemd unit (``yatta-comfyui-<job>``) with its own memory limit, and
stopped afterwards: even idle it keeps about 40 GB of GPU memory, and loading H3 takes about 25 GB of RAM. Inside
Yatta's own unit (24 GB, no swap) running out of memory killed the whole service and the render looped.
"""

import json
import os
import shlex
import subprocess
import time
import urllib.request
from pathlib import Path

from yatta import core, steps
from yatta.config import settings
from yatta.engines.base import Engine, face_photo

ROOT = settings.gaussian_talker
COMFY = settings.comfyui
PY = settings.comfyui_python
PORT = settings.comfyui_port
RUNNER = ROOT / "scripts/run_minimax_h3.py"
UNETS = (
    "minimax_h3_ref2va_pruned_int8_convrot.safetensors",  # 21 GB; ComfyUI's template default, less RAM
    "minimax_h3_ref2va_int8_convrot.safetensors",
)  # 34 GB
MODELS = (
    "text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",
    "vae/minimax_h3_video_vae_fp16.safetensors",
    "vae/minimax_h3_audio_vae_fp32.safetensors",
    "loras/minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors",
)
SPEECHFEAT_PY = settings.speechfeat_python
TRANSCRIBE = ROOT / "scripts/transcribe_words.py"
MAX_PIECE = 13.0  # seconds of our speech; H3's trained range is 124-362 frames at 24 fps (5.2-15 s)
MIN_PIECE = 5.2
MAX_VIDEO = 15.0
WER_RETRY = 0.10  # regenerate a piece whose transcript differs from its words by more than this
ATTEMPTS = 3


class MiniMaxH3(Engine):
    id = "minimax_h3"
    name = "Lifelike"
    model = "MiniMax H3"
    summary = "Generated from one photo · keeps your look, natural motion"
    badge = "New"
    needs = "photo"
    background_note = "Keeps the room from the avatar's photo."
    min_free_mib = 40000
    load_seconds = (
        1500  # loading ~50 GB of weights from the Seagate drive dominates
    )
    seconds_per_second = 4  # 4-step turbo: 18 s of sampling for 5.9 s of video
    licence = "MiniMax H3 Community License; US use authorized by MiniMax for Harvard (Henry's final project)"

    def speed(self):
        return "~25 min to load, then ~40 s per 10 s of speech"

    def available(self):
        return (
            PY.is_file()
            and RUNNER.is_file()
            and TRANSCRIBE.is_file()
            and SPEECHFEAT_PY.is_file()
            and (COMFY / "main.py").is_file()
            and all((COMFY / "models" / m).exists() for m in MODELS)
            and unet() is not None
        )

    def render(self, job):
        photo = face_photo(job.variant, job.log)
        work = job.dir / "h3"
        work.mkdir(exist_ok=True)
        job.status("rendering", "MiniMax H3: transcribing the speech")
        steps.run(
            [
                SPEECHFEAT_PY,
                TRANSCRIBE,
                job.speech,
                "--out",
                work / "words.json",
            ],
            job.log,
        )
        words = json.loads((work / "words.json").read_text())["words"]
        pieces = core.split_words(words, job.seconds, MAX_PIECE, MIN_PIECE)
        if not pieces:
            raise steps.StepError("no words found in the speech")
        if (
            job.text.strip()
        ):  # the script's own words (Whisper mishears names and acronyms)
            texts = core.script_pieces(
                job.text, [w[2] for w in words], [p[3] for p in pieces[1:]]
            )
            pieces = [
                (start, end, text or heard)
                for (start, end, heard, _, _), text in zip(pieces, texts)
            ]
        else:
            pieces = [(start, end, heard) for start, end, heard, _, _ in pieces]
        # Generate at the photo's own shape: a square video from a tall photo gets black bars in some pieces and an
        # invented background in others, so the joins jump.
        width, height = core.generation_size(*steps.image_size(photo))
        server = start_server(
            job.dir / "comfyui.log", f"yatta-comfyui-{job.id}"
        )
        try:
            parts = []
            for index, (start, end, text) in enumerate(pieces):
                job.status(
                    "rendering",
                    f"MiniMax H3: piece {index + 1} of {len(pieces)}"
                    + (
                        " (loading the model first, about 25 min)"
                        if index == 0
                        else ""
                    ),
                )
                audio = work / f"speech_{index:02d}.wav"
                steps.ffmpeg(
                    [
                        "-ss",
                        f"{start:.3f}",
                        "-to",
                        f"{end:.3f}",
                        "-i",
                        job.speech,
                        "-c:a",
                        "pcm_s16le",
                        audio,
                    ],
                    job.log,
                )
                # A little room for H3's slightly slower speech; too much and it fills the time by repeating words.
                seconds = min(
                    MAX_VIDEO, max(MIN_PIECE, (end - start) * 1.05 + 0.2)
                )
                # H3 sometimes repeats or garbles a phrase (4-step sampling is random): check what it said, and
                # regenerate with another seed when it is off, keeping the closest take.
                best = None
                for attempt in range(ATTEMPTS):
                    take = work / f"h3_{index:02d}_{attempt}.mp4"
                    steps.run(
                        [
                            "python3",
                            RUNNER,
                            "--image",
                            photo,
                            "--audio",
                            audio,
                            "--text",
                            text,
                            "--out",
                            take,
                            "--turbo",
                            "--seed",
                            str(42 + attempt),
                            "--unet",
                            unet(),
                            "--width",
                            str(width),
                            "--height",
                            str(height),
                            "--seconds",
                            f"{seconds:.3f}",
                            "--server",
                            f"http://127.0.0.1:{PORT}",
                        ],
                        job.log,
                        env={"PYTHONUNBUFFERED": "1"},
                    )
                    error = core.word_error_rate(
                        text,
                        transcript(
                            take,
                            work / f"take_{index:02d}_{attempt}.json",
                            job.log,
                        ),
                    )
                    with open(job.log, "a") as out:
                        out.write(
                            f"piece {index + 1} take {attempt + 1}: word error rate {error:.2f}\n"
                        )
                    if best is None or error < best[0]:
                        best = (error, take)
                    if error <= WER_RETRY:
                        break
                    job.status(
                        "rendering",
                        f"MiniMax H3: piece {index + 1} of {len(pieces)}, retake {attempt + 2} "
                        f"({error:.0%} of the words were off)",
                    )
                raw = best[1]
                part = work / f"part_{index:02d}.mp4"
                steps.ffmpeg(
                    [
                        "-i",
                        raw,
                        "-t",
                        f"{spoken_length(raw):.3f}",
                        "-c:v",
                        "libx264",
                        "-crf",
                        "16",
                        "-pix_fmt",
                        "yuv420p",
                        "-c:a",
                        "aac",
                        "-b:a",
                        "192k",
                        "-ar",
                        "48000",
                        "-ac",
                        "2",
                        part,
                    ],
                    job.log,
                )
                parts.append(part)
        finally:
            stop_server(server)
        out = job.dir / "minimax_h3.mp4"
        if len(parts) == 1:
            os.replace(parts[0], out)
        else:
            listing = work / "parts.txt"
            listing.write_text("".join(f"file '{p}'\n" for p in parts))
            steps.ffmpeg(
                [
                    "-f",
                    "concat",
                    "-safe",
                    "0",
                    "-i",
                    listing,
                    "-c:v",
                    "libx264",
                    "-crf",
                    "16",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "192k",
                    out,
                ],
                job.log,
            )
        return out

    def cleanup(self, job, output):
        output.unlink(missing_ok=True)
        for path in (job.dir / "h3").glob("*"):
            path.unlink(missing_ok=True)


def transcript(media, out_json, log):
    steps.run([SPEECHFEAT_PY, TRANSCRIBE, media, "--out", out_json], log)
    return json.loads(Path(out_json).read_text())["text"]


def spoken_length(video, tail=0.3):
    """Length of ``video`` up to its last speech plus ``tail`` seconds (drops trailing silence)."""
    length = steps.duration(video) or 0
    quiet = silences(video)
    if quiet and quiet[-1][1] >= length - 0.05 and quiet[-1][0] > 1.0:
        return min(length, quiet[-1][0] + tail)
    return length


def silences(wav):
    out = subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-i",
            str(wav),
            "-af",
            "silencedetect=noise=-35dB:d=0.2",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
    )
    return core.parse_silences(out.stderr)


def unet():
    """The H3 video model to use: the pruned one when it is installed."""
    return next(
        (
            name
            for name in UNETS
            if (COMFY / "models/diffusion_models" / name).exists()
        ),
        None,
    )


def start_server(log, unit, timeout=300, memory="27G"):
    """Start ComfyUI as a transient systemd unit on 127.0.0.1 only, offline (no partner/API nodes, frontend without
    internet). Returns the unit name; ``stop_server`` stops it.
    """
    subprocess.run(
        ["systemctl", "--user", "stop", unit], capture_output=True
    )  # leftovers of an interrupted render
    command = (
        f"exec {shlex.quote(str(PY))} main.py --listen 127.0.0.1 --port {PORT} --offline --disable-metadata "
        f"--disable-pinned-memory "
        f">> {shlex.quote(str(log))} 2>&1"
    )
    subprocess.run(
        [
            "systemd-run",
            "--user",
            f"--unit={unit}",
            "--collect",
            "-p",
            f"MemoryMax={memory}",
            "-p",
            "MemorySwapMax=4G",
            "-p",
            "LimitNOFILE=1048576",
            f"--working-directory={COMFY}",
            "/bin/bash",
            "-c",
            command,
        ],
        check=True,
        capture_output=True,
    )
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not unit_active(unit):
            raise steps.StepError(
                f"ComfyUI stopped while starting (possibly out of memory); see {log}"
            )
        try:
            with urllib.request.urlopen(
                f"http://127.0.0.1:{PORT}/system_stats", timeout=5
            ) as response:
                json.loads(response.read())
                return unit
        except OSError:
            time.sleep(2)
    stop_server(unit)
    raise steps.StepError(
        f"ComfyUI did not start within {timeout} s; see {log}"
    )


def unit_active(unit):
    return (
        subprocess.run(
            ["systemctl", "--user", "is-active", "--quiet", unit]
        ).returncode
        == 0
    )


def stop_server(unit):
    subprocess.run(["systemctl", "--user", "stop", unit], capture_output=True)
