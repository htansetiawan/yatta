"""Speaks text with Kokoro-82M (Apache 2.0) locally into a 16 kHz mono WAV.

    <kokoro env>/bin/python kokoro_tts.py --voice af_heart --text "Hello" \
        --output out.wav [--speed 1.0]

Runs in its own environment (kokoro, misaki, soundfile), not Yatta's. The
voice id's first letter picks the language pipeline: a = American English,
b = British English. The model (~330 MB) downloads from Hugging Face on first
use.
"""

import argparse
import subprocess
import sys
import tempfile
from pathlib import Path


def main() -> None:
    """Synthesizes at Kokoro's 24 kHz, then resamples with ffmpeg."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--voice", required=True)
    parser.add_argument("--text", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--speed", type=float, default=1.0)
    args = parser.parse_args()

    # Imported here so --help works outside the Kokoro environment.
    import numpy as np
    import soundfile as sf
    from kokoro import KPipeline

    lang = args.voice[:1]
    if lang not in ("a", "b"):
        sys.exit(
            f"unsupported Kokoro voice {args.voice!r}"
            " (English voices start with a or b)"
        )
    pipeline = KPipeline(lang_code=lang, repo_id="hexgrad/Kokoro-82M")
    chunks = [
        audio
        for _, _, audio in pipeline(
            args.text, voice=args.voice, speed=args.speed
        )
        if audio is not None
    ]
    if not chunks:
        sys.exit("Kokoro produced no audio")
    audio = np.concatenate([np.asarray(c, dtype=np.float32) for c in chunks])
    with tempfile.TemporaryDirectory() as tmp:
        raw = Path(tmp) / "kokoro.wav"
        sf.write(raw, audio, 24000)
        subprocess.run(
            [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-nostdin",
                "-y",
                "-i",
                str(raw),
                "-ac",
                "1",
                "-ar",
                "16000",
                "-c:a",
                "pcm_s16le",
                args.output,
            ],
            check=True,
        )


if __name__ == "__main__":
    main()
