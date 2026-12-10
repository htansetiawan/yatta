"""Pure helpers, standard library only.

Pose looping, audio levels, training-log parsing, speech splitting and the
avatar registry. Nothing here runs a model or a subprocess, so all of it is
tested directly.
"""

import difflib
import itertools
import json
import math
import re
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from yatta.config import settings

DATA = settings.data
# Research avatars are listed in DATA/registry.json with paths relative to the
# GaussianTalker checkout.
GT_ROOT = settings.gaussian_talker

# Speech features a GaussianTalker avatar can be trained on:
# name -> (label, channels, note shown in the speech-model picker).
# "clip" marks Quick avatars, which have a face clip but no GaussianTalker
# model; "latentsync" means the same in renders made before engines were
# pluggable.
FEATURES = {
    "clip": ("Video clip", 0, "No trained model"),
    "latentsync": ("Video clip", 0, "No trained model"),
    "deepspeech": (
        "DeepSpeech",
        29,
        "GaussianTalker's default; English only, 2017",
    ),
    "esperanto": ("wav2vec2 · Esperanto", 44, "Best lip sync in our tests"),
    "hubert": ("HuBERT large", 1024, "Close second in our tests"),
    "whisper": ("Whisper small", 768, "Weakest lip sync in our tests"),
}
PROGRESS = re.compile(
    r"Training progress:\s*(\d+)%\|[^|]*\|\s*(\d+)/(\d+)"
    r"\s*\[([0-9:]+)<([0-9:?]+)"
)
LOG_LINE = re.compile(r"^(\d{4}-\d\d-\d\dT[0-9:.+-]+)\s+(.*)$")


def pingpong_indices(available: int, needed: int) -> list[int]:
    """Returns frame indices that loop a pose track back and forth.

    Playing 0..n-1 and then n-2..1 avoids the jump cut of restarting at 0.

    Args:
        available: Frames in the track.
        needed: Length of the result.

    Returns:
        ``needed`` indices, e.g. 0, 1, 2, 3, 2, 1, 0, 1 for four frames.

    Raises:
        ValueError: The track is empty.
    """
    if available < 1:
        raise ValueError("no frames to loop")
    if available == 1:
        return [0] * needed
    period = 2 * (available - 1)
    out = []
    for i in range(needed):
        k = i % period
        out.append(k if k < available else period - k)
    return out


def extend_frames(frames: Sequence[Any], needed: int) -> list[Any]:
    """Returns ``frames`` looped back and forth to ``needed`` items."""
    return [frames[i] for i in pingpong_indices(len(frames), needed)]


def slim_train_frames(frames: Sequence[dict]) -> list[dict]:
    """Keeps only the first and the highest-id training frame.

    At render time upstream reads training frames only for the camera extent
    and the timeline, and these two give the same values.

    Raises:
        ValueError: There are no frames.
    """
    if not frames:
        raise ValueError("no training frames")
    last = max(frames, key=lambda f: f["img_id"])
    return [frames[0]] if last is frames[0] else [frames[0], last]


def parse_mean_volume(text: str) -> float | None:
    """Returns the mean volume in dB from ffmpeg volumedetect output.

    Returns None for silence (-inf) or when the line is missing.
    """
    match = re.search(r"mean_volume:\s*(-?[0-9.]+|-inf) dB", text)
    if not match or match.group(1) == "-inf":
        return None
    return float(match.group(1))


def gain_db(
    target_db: float | None, source_db: float | None, limit: float = 30.0
) -> float:
    """Returns the gain that brings source to the target level.

    The gain is clamped to +-``limit`` dB, and 0 when either level is unknown.
    """
    if target_db is None or source_db is None:
        return 0.0
    return round(max(-limit, min(limit, target_db - source_db)), 1)


def slugify(text: str, fallback: str = "item") -> str:
    """Returns a lowercase ASCII slug of at most 40 characters for an id."""
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40].strip("-")
    return slug or fallback


def is_safe_id(value: str) -> bool:
    """Tells whether an id from a request can be used as one folder name.

    Rejects the empty string, path separators, ``..`` and a leading dot, so
    the id can neither leave its parent folder nor name a hidden file.
    """
    return (
        bool(value)
        and not value.startswith(".")
        and ".." not in value
        and "/" not in value
        and "\\" not in value
    )


def foreign_processes(
    processes: Iterable[tuple[int, str, str]],
    roots: str | Path | Iterable[str | Path] = (str(GT_ROOT),),
) -> list[tuple[int, str, str]]:
    """Keeps the GPU processes that belong to none of this project's folders.

    Args:
        processes: (pid, command line, working directory) tuples; the command
            line and directory may be empty when /proc could not be read.
        roots: This project's folders. A process is its own when its command
            line mentions one or its working directory is inside one.

    Returns:
        The processes started by other projects.
    """
    roots = (roots,) if isinstance(roots, str | Path) else roots

    def own(process: tuple[int, str, str]) -> bool:
        return any(
            str(r) in (process[1] or "")
            or (process[2] or "").startswith(str(r))
            for r in roots
        )

    return [p for p in processes if not own(p)]


def config_iterations(config_text: str) -> tuple[int, int]:
    """Returns (coarse_iterations, iterations) from a training config's source.

    Missing values fall back to GaussianTalker's defaults, 7999 and 10000.
    """
    coarse = re.search(r"coarse_iterations\s*=\s*(\d+)", config_text)
    fine = re.search(r"(?<!coarse_)\biterations\s*=\s*(\d+)", config_text)
    return (
        int(coarse.group(1)) if coarse else 7999,
        int(fine.group(1)) if fine else 10000,
    )


def training_progress(
    log_text: str, coarse_total: int = 7999, fine_total: int = 10000
) -> dict[str, Any] | None:
    """Reads the latest tqdm progress bar in an upstream train.log.

    Training runs a coarse stage and then a fine stage, each with its own bar;
    a bar counting to ``fine_total`` is the fine one.

    Args:
        log_text: The log; tqdm's carriage returns are treated as newlines.
        coarse_total: Iterations of the coarse stage.
        fine_total: Iterations of the fine stage.

    Returns:
        The stage, iteration, total, percent of the stage, overall percent,
        elapsed and remaining time, or None before the first bar.
    """
    last = None
    for match in PROGRESS.finditer(log_text.replace("\r", "\n")):
        last = match
    if not last:
        return None
    percent, it, total, elapsed, remaining = last.groups()
    fine = int(total) == fine_total and fine_total != coarse_total
    done = (coarse_total if fine else 0) + int(it)
    return {
        "stage": "fine" if fine else "coarse",
        "iteration": int(it),
        "total": int(total),
        "percent": int(percent),
        "overall": round(100 * done / (coarse_total + fine_total)),
        "elapsed": elapsed,
        "remaining": remaining,
    }


def log_events(log_text: str) -> list[tuple[str, str]]:
    """Returns (timestamp, message) pairs from a log written with ``date -Is``.

    Lines without a leading timestamp (tool output) are skipped.
    """
    events = []
    for line in log_text.splitlines():
        match = LOG_LINE.match(line.strip())
        if match:
            events.append((match.group(1), match.group(2)))
    return events


def resolve(path: str | Path, root: Path = GT_ROOT) -> Path:
    """Returns ``path``, taken relative to ``root`` unless it is absolute."""
    path = Path(path)
    return path if path.is_absolute() else root / path


def final_iteration(model: str | Path) -> int | None:
    """Returns the highest iteration saved with a point cloud in a model.

    Looks for ``<model>/point_cloud/iteration_N/point_cloud.ply``; None when
    there is none, which means training has not saved a model yet.
    """
    found = [
        int(p.parent.name.split("_")[1])
        for p in Path(model).glob("point_cloud/iteration_*/point_cloud.ply")
        if p.parent.name.split("_")[1].isdigit()
    ]
    return max(found) if found else None


def load_registry(
    path: str | Path, root: Path = GT_ROOT
) -> list[dict[str, Any]]:
    """Loads the research avatars listed in a registry file.

    Args:
        path: The registry, ``{"avatars": [{..., "variants": [...]}]}``.
        root: Folder that relative paths in the registry start from.

    Returns:
        The avatars with absolute paths and each variant's final iteration.
        Variants without a saved model are dropped, and so are avatars left
        with no variant.
    """
    avatars = []
    for avatar in json.loads(Path(path).read_text())["avatars"]:
        variants = []
        for variant in avatar["variants"]:
            model = resolve(variant["model"], root)
            iteration = final_iteration(model)
            if iteration is None:
                continue
            variants.append(
                {
                    **variant,
                    "iteration": iteration,
                    "model": str(model),
                    "data": str(resolve(variant["data"], root)),
                    "config": str(resolve(variant["config"], root)),
                    "preview": str(resolve(variant["preview"], root))
                    if variant.get("preview")
                    else None,
                }
            )
        if variants:
            avatars.append(
                {**avatar, "variants": variants, "source": "experiment"}
            )
    return avatars


def studio_variants(
    avatar_dir: str | Path, features: Iterable[str]
) -> list[dict[str, Any]]:
    """Lists the ready variants of an avatar trained in the studio.

    A variant is ready when ``runs/<feature>/done`` exists and its model has a
    final point cloud; both are checked on disk, so a half-written run never
    shows up.

    Args:
        avatar_dir: The avatar's folder.
        features: The speech features it was trained on.

    Returns:
        One variant per ready feature, with face metrics from ``eval.json``
        when the evaluation ran.
    """
    avatar_dir = Path(avatar_dir)
    variants = []
    for feature in features:
        run = avatar_dir / "runs" / feature
        iteration = final_iteration(run / "model")
        if not (run / "done").is_file() or iteration is None:
            continue
        metrics = {}
        if (run / "eval.json").is_file():
            report = json.loads((run / "eval.json").read_text())
            face = report.get("face_region", {})
            metrics = {
                "face_psnr": round(face.get("psnr", {}).get("mean", 0), 2),
                "face_lpips": round(face.get("lpips", {}).get("mean", 0), 3),
            }
        data = (
            avatar_dir
            / "data"
            / ("identity" if feature == "deepspeech" else feature)
        )
        variants.append(
            {
                "feature": feature,
                "run": feature,
                "iteration": iteration,
                "model": str(run / "model"),
                "data": str(data),
                "config": str(run / "config.py"),
                "preview": str(run / "preview.mp4")
                if (run / "preview.mp4").is_file()
                else None,
                "metrics": metrics,
            }
        )
    return variants


def load_studio_avatars(data: str | Path = DATA) -> list[dict[str, Any]]:
    """Loads avatars trained in the studio that have a ready variant.

    Each one is ``<data>/avatars/<id>/avatar.json``.
    """
    avatars = []
    for manifest in sorted((Path(data) / "avatars").glob("*/avatar.json")):
        avatar = json.loads(manifest.read_text())
        variants = studio_variants(manifest.parent, avatar.get("features", []))
        if variants:
            avatars.append({**avatar, "variants": variants, "source": "studio"})
    return avatars


def load_quick_avatars(data: str | Path = DATA) -> list[dict[str, Any]]:
    """Loads the ready Quick avatars, ``<data>/quick/<id>/quick.json``.

    A Quick avatar is only a face clip, for engines that start from a clip or
    a photo; its single variant has the feature "clip".
    """
    avatars = []
    for manifest in sorted((Path(data) / "quick").glob("*/quick.json")):
        quick = json.loads(manifest.read_text())
        clip = manifest.parent / "clip.mp4"
        if quick.get("state") != "ready" or not clip.is_file():
            continue
        avatars.append(
            {
                "id": quick["id"],
                "name": quick["name"],
                "edition": "",
                "summary": quick.get("summary", ""),
                "default_feature": "clip",
                "source": "quick",
                "guest": bool(quick.get("guest")),
                "variants": [
                    {
                        "feature": "clip",
                        "base": str(clip),
                        "preview": str(clip),
                        "metrics": {},
                    }
                ],
            }
        )
    return avatars


def split_at_pauses(
    silences: Sequence[tuple[float, float]],
    total: float,
    max_len: float = 14.5,
    min_len: float = 5.2,
) -> list[tuple[float, float]]:
    """Cuts speech into the fewest pieces of about equal length.

    Each cut goes to the middle of the pause closest to the balanced cut
    point, among pauses that keep this piece at most ``max_len`` and both
    this piece and the rest at least ``min_len`` long. Without such a pause
    it is a hard cut at the balanced point.

    Args:
        silences: (start, end) pauses, in seconds.
        total: Length of the speech, in seconds.
        max_len: Longest piece.
        min_len: Shortest piece, unless the whole speech is shorter.

    Returns:
        (start, end) pieces covering 0 to ``total``.
    """
    pieces, start = [], 0.0
    while total - start > max_len:
        remaining = total - start
        target = start + remaining / math.ceil(remaining / max_len)
        cuts = [(a + b) / 2 for a, b in silences]
        cuts = [
            c
            for c in cuts
            if start + min_len <= c <= start + max_len and total - c >= min_len
        ]
        cut = round(
            min(cuts, key=lambda c: abs(c - target)) if cuts else target, 3
        )
        pieces.append((start, cut))
        start = cut
    pieces.append((start, round(total, 3)))
    return pieces


def split_words(
    words: Sequence[Sequence[Any]],
    total: float,
    max_len: float = 13.0,
    min_len: float = 5.2,
) -> list[tuple[float, float, str, int, int]]:
    """Cuts speech into pieces between words.

    The gaps between consecutive words are the pauses for
    ``split_at_pauses``, and each word belongs to the piece holding its
    midpoint. Pieces without words are dropped.

    Args:
        words: Whisper's words, [start, end, text] each.
        total: Length of the speech, in seconds.
        max_len: Longest piece.
        min_len: Shortest piece.

    Returns:
        (start, end, text, first, stop) per piece, where
        ``words[first:stop]`` are the piece's words.
    """
    gaps = [(a[1], b[0]) for a, b in itertools.pairwise(words)]
    pieces = []
    for start, end in split_at_pauses(gaps, total, max_len, min_len):
        inside = [
            i
            for i, w in enumerate(words)
            if start <= (w[0] + w[1]) / 2 < end
            or (end == total and (w[0] + w[1]) / 2 >= end)
        ]
        if inside:
            pieces.append(
                (
                    start,
                    end,
                    " ".join(words[i][2] for i in inside).strip(),
                    inside[0],
                    inside[-1] + 1,
                )
            )
    return pieces


def _normalize_word(word: str) -> str:
    return re.sub(r"[^\w']", "", word.lower())


def script_pieces(
    script: str, heard: Sequence[str], starts: Sequence[int]
) -> list[str]:
    """Splits the original script where its transcript was split.

    Words are matched (difflib) after lower-casing and dropping punctuation,
    so each piece keeps the script's own spelling where Whisper mishears
    names and acronyms.

    Args:
        script: The text the speech was made from.
        heard: Whisper's words for the speech.
        starts: Indices in ``heard`` where pieces 2, 3, ... begin.

    Returns:
        ``len(starts) + 1`` pieces of the script; a piece can be empty when
        the transcript has words the script lacks.
    """
    tokens = script.split()
    matcher = difflib.SequenceMatcher(
        a=[_normalize_word(w) for w in heard],
        b=[_normalize_word(t) for t in tokens],
        autojunk=False,
    )
    mapping = {}
    for block in matcher.get_matching_blocks():
        for k in range(block.size):
            mapping[block.a + k] = block.b + k
    cuts, previous = [], 0
    for start in starts:
        later = [j for j in range(start, len(heard)) if j in mapping]
        index = mapping[later[0]] - (later[0] - start) if later else len(tokens)
        index = min(max(index, previous), len(tokens))
        cuts.append(index)
        previous = index
    bounds = [0, *cuts, len(tokens)]
    return [" ".join(tokens[a:b]) for a, b in itertools.pairwise(bounds)]


def word_error_rate(reference: str, heard: str) -> float:
    """Returns the word edit distance divided by the reference length.

    Case and punctuation are ignored. An empty reference gives 0 when
    nothing was heard and 1 otherwise.
    """
    ref = re.findall(r"[\w']+", reference.lower())
    hyp = re.findall(r"[\w']+", heard.lower())
    if not ref:
        return 0.0 if not hyp else 1.0
    row = list(range(len(hyp) + 1))
    for i in range(1, len(ref) + 1):
        previous, row[0] = row[0], i
        for j in range(1, len(hyp) + 1):
            previous, row[j] = (
                row[j],
                min(
                    row[j] + 1,
                    row[j - 1] + 1,
                    previous + (ref[i - 1] != hyp[j - 1]),
                ),
            )
    return row[len(hyp)] / len(ref)


def generation_size(
    width: int, height: int, megapixels: float = 0.4, multiple: int = 32
) -> tuple[int, int]:
    """Returns a video size with the photo's aspect ratio.

    The area is about ``megapixels``, and both sides are multiples of
    ``multiple``, as video models need.
    """
    scale = math.sqrt(megapixels * 1e6 / (width * height))
    return (
        max(multiple, round(width * scale / multiple) * multiple),
        max(multiple, round(height * scale / multiple) * multiple),
    )


def parse_silences(text: str) -> list[tuple[float, float]]:
    """Returns (start, end) pauses from ffmpeg ``silencedetect`` output."""
    starts = [float(x) for x in re.findall(r"silence_start: (-?[0-9.]+)", text)]
    ends = [float(x) for x in re.findall(r"silence_end: ([0-9.]+)", text)]
    # A silence still open when the input ends can have a start and no end;
    # zip drops it.
    return list(zip(starts, ends, strict=False))


def npy_shape(path: str | Path) -> tuple[int, ...]:
    """Reads the shape of a .npy array from its header, without numpy.

    Raises:
        ValueError: The file is not a .npy file.
    """
    with open(path, "rb") as handle:
        if handle.read(6) != b"\x93NUMPY":
            raise ValueError(f"{path} is not a .npy file")
        major = handle.read(2)[0]
        size = int.from_bytes(handle.read(2 if major == 1 else 4), "little")
        header = handle.read(size).decode("latin1")
    match = re.search(r"'shape':\s*\(([^)]*)\)", header)
    return tuple(int(x) for x in match.group(1).split(",") if x.strip())


def find_variant(
    avatars: Iterable[dict[str, Any]],
    avatar_id: str,
    feature: str | None = None,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Finds an avatar and one of its variants.

    Args:
        avatars: Avatars as the loaders above return them.
        avatar_id: The avatar's id.
        feature: The variant's speech feature. Without one, the avatar's
            default variant, or its first.

    Returns:
        (avatar, variant), or (None, None) if either is missing.
    """
    for avatar in avatars:
        if avatar["id"] == avatar_id:
            variants = avatar["variants"]
            wanted = feature or avatar.get("default_feature")
            match = next((v for v in variants if v["feature"] == wanted), None)
            if match is None and not feature and variants:
                match = variants[0]
            return (avatar, match) if match else (None, None)
    return None, None
