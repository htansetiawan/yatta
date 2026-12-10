"""Speech from the ElevenLabs text-to-speech API, as a 16 kHz mono WAV.

    python -m yatta.elevenlabs --list-voices
    python -m yatta.elevenlabs --voice VOICE_ID --text "Hello" --output a.wav

Standard library only. Requests ``pcm_16000`` output and writes it as 16-bit
mono PCM, the format the speech-feature extractors expect, then prints a JSON
summary. The text is sent to ElevenLabs.

The API key is ``ELEVENLABS_API_KEY`` from the environment or Yatta's env file
(``yatta.config``); failing that, the file ~/.config/elevenlabs/api_key, or an
env-style ~/.elevenlabs/env. Keep it chmod 600 and out of Git.
"""

import argparse
import json
import urllib.error
import urllib.request
import wave
from pathlib import Path

from yatta.config import read_env_file, settings

API = "https://api.elevenlabs.io/v1"
KEY_FILE = Path("~/.config/elevenlabs/api_key").expanduser()
ENV_FILE = Path("~/.elevenlabs/env").expanduser()
RATE = 16000


def env_file_key(path: Path) -> str | None:
    """Finds the API key in an env-style file.

    Takes ``ELEVENLABS_API_KEY``, else the file's only non-empty entry whose
    name ends in KEY, so a file holding just ``API_KEY=...`` works too.
    ``export`` prefixes are allowed.

    Args:
        path: The file; a missing file has no key.

    Returns:
        The key, or None when there is none or the choice is ambiguous.
    """
    entries = {
        name.removeprefix("export ").strip(): value
        for name, value in read_env_file(path).items()
    }
    if entries.get("ELEVENLABS_API_KEY"):
        return entries["ELEVENLABS_API_KEY"]
    keys = [
        value
        for name, value in entries.items()
        if name.upper().endswith("KEY") and value
    ]
    return keys[0] if len(keys) == 1 else None


def read_api_key(
    key_file: Path = KEY_FILE, env_file: Path = ENV_FILE
) -> str | None:
    """Returns the API key, or None when none is configured.

    Looks in Yatta's settings first, then ``key_file``, then ``env_file``.
    The two files are read on every call, so a key added there is picked up
    without a restart.
    """
    key = settings.elevenlabs_api_key.strip()
    if not key and key_file.is_file():
        key = key_file.read_text().strip()
    if not key:
        key = env_file_key(env_file) or ""
    return key or None


def write_wav(pcm: bytes, path: Path, rate: int = RATE) -> float:
    """Writes raw little-endian 16-bit mono PCM as a WAV file.

    A trailing odd byte, half a sample, is dropped.

    Returns:
        The length in seconds.
    """
    if len(pcm) % 2:
        pcm = pcm[:-1]
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(pcm)
    return len(pcm) / 2 / rate


def request(key: str, url: str, body: dict | None = None) -> bytes:
    """Calls the API, with a JSON body as a POST.

    Raises:
        SystemExit: The API answered with an HTTP error. Its body says why
            (invalid key, missing permission, quota), so it is included.
    """
    data = None if body is None else json.dumps(body).encode()
    headers = {"xi-api-key": key, "Content-Type": "application/json"}
    try:
        with urllib.request.urlopen(
            urllib.request.Request(url, data=data, headers=headers), timeout=120
        ) as response:
            return response.read()
    except urllib.error.HTTPError as error:
        detail = error.read().decode(errors="replace")[:500]
        raise SystemExit(
            f"ElevenLabs HTTP {error.code} for {url.split('?')[0]}: {detail}"
        ) from error


def main() -> None:
    """Lists the account's voices, or speaks text into a WAV file."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--list-voices", action="store_true")
    parser.add_argument("--voice", help="ElevenLabs voice ID")
    parser.add_argument("--text")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--model", default="eleven_multilingual_v2")
    args = parser.parse_args()
    key = read_api_key()
    if not key:
        parser.error(
            "set ELEVENLABS_API_KEY in the environment or Yatta's env file, "
            f"or put the key in {KEY_FILE} or {ENV_FILE}"
        )
    if args.list_voices:
        for voice in json.loads(request(key, f"{API}/voices"))["voices"]:
            labels = voice.get("labels") or {}
            print(
                json.dumps(
                    {
                        "voice_id": voice["voice_id"],
                        "name": voice["name"],
                        "category": voice.get("category"),
                        **labels,
                    }
                )
            )
        return
    if not (args.voice and args.text and args.output):
        parser.error("--voice, --text and --output are required")
    pcm = request(
        key,
        f"{API}/text-to-speech/{args.voice}?output_format=pcm_{RATE}",
        {"text": args.text, "model_id": args.model},
    )
    seconds = write_wav(pcm, args.output)
    print(
        json.dumps(
            {
                "voice": args.voice,
                "model": args.model,
                "text": args.text,
                "output": str(args.output),
                "seconds": round(seconds, 3),
            }
        )
    )


if __name__ == "__main__":
    main()
