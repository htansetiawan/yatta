"""Blind rating study on Yatta's own site: one private link per rater.

    python -m yatta.study new "Rater A"                    # prints the link
    python -m yatta.study new "Rater B" --study finetune   # another study
    python -m yatta.study list                             # links, progress

Raters need no account. The trials (pairs of clips, A and B, and which model
made each) come from a study manifest kept outside this repository,
``YATTA_STUDY_MANIFEST`` (default ``<data>/study/manifest.json``), with the
clips in ``clips/`` beside it. Only trials published there (with an
``asset``) are shown, so a person's clips stay out until their consent is
recorded. The page never learns which model made which clip. Answers are
written to ``<data>/study/votes/<token>/answers/<trial>.json``, the layout the
study's analysis script reads.
"""

import argparse
import datetime
import json
import os
import random
import secrets
from pathlib import Path
from typing import Any, NamedTuple

from yatta.config import settings


class Study(NamedTuple):
    """One study raters can be assigned to."""

    manifest: str  # File name, beside MANIFEST.
    pairs: int  # Trials per rater, attention checks included.
    allow_same: bool  # Whether "can't tell" is an answer.


# The main study is forced choice. The others compare clips close enough that
# "can't tell" is a real answer.
STUDIES = {
    # Every model against real footage and against each other.
    "main": Study("manifest.json", 36, False),
    # Fine-tuned against stock LatentSync and real footage.
    "finetune": Study("manifest_ft.json", 40, True),
    # A self-test: real footage against the fine-tuned model.
    "backyard": Study("manifest_backyard.json", 40, True),
    # Three-pair quick tests: real footage against stock LatentSync.
    "backyard3": Study("manifest_backyard_stock.json", 3, True),
    "backyard3b": Study("manifest_backyard_stock2.json", 3, True),
    "backyard3c": Study("manifest_backyard_stock3.json", 3, True),
}
STUDY_DIR = Path(settings.data) / "study"
MANIFEST = settings.study_manifest


def now() -> str:
    """Returns the current UTC time in ISO 8601."""
    return datetime.datetime.now(datetime.UTC).isoformat()


def raters() -> dict[str, dict[str, Any]]:
    """Returns every rater, keyed by token, from ``raters.json``."""
    path = STUDY_DIR / "raters.json"
    return json.loads(path.read_text()) if path.is_file() else {}


def valid(token: object) -> bool:
    """Tells whether a token from a URL belongs to a rater.

    The format is checked first, so a token is safe to use as a file name.
    """
    return (
        isinstance(token, str)
        and 16 <= len(token) <= 64
        and token.replace("-", "").replace("_", "").isalnum()
        and token in raters()
    )


def study_of(token: str) -> Study:
    """Returns the rater's study; unknown names fall back to the main one."""
    return STUDIES.get(
        raters().get(token, {}).get("study", "main"), STUDIES["main"]
    )


def trials(token: str) -> dict[str, dict[str, bool]]:
    """Returns the published trials of the rater's study.

    Only whether each trial plays its clips one after the other
    (``sequential``) and whether it is an attention check (``catch``) leave
    the manifest; which model made which clip stays on the server.
    """
    manifest = json.loads(
        (MANIFEST.parent / study_of(token).manifest).read_text()
    )["trials"]
    return {
        t: {
            "sequential": bool(v.get("sequential")),
            "catch": bool(v.get("catch")),
        }
        for t, v in manifest.items()
        if v.get("asset")
    }


def clip(token: str, trial_id: str) -> Path | None:
    """Returns a trial's video for this rater, or None if they may not see it.

    ``trial_id`` comes from the URL; it is used in a path only after it is
    found among the rater's trials.
    """
    if trial_id not in trials(token):
        return None
    path = MANIFEST.parent / "clips" / f"{trial_id}.mp4"
    return path if path.is_file() else None


def state_path(token: str) -> Path:
    """Returns the file holding the rater's trial order and finish time."""
    return STUDY_DIR / "votes" / f"{token}.json"


def state(token: str) -> dict[str, Any]:
    """Returns what the rating page needs, fixing the order on first visit.

    The order is the study's attention checks plus a random sample of its
    other trials, ``pairs`` in all, shuffled with the token as the seed and
    saved, so a rater who comes back sees the same order.

    Returns:
        ``order`` (trial ids), ``trials`` (``sequential`` and ``catch`` per
        trial), ``answers`` so far, ``finished``, and ``allowSame``.
    """
    path = state_path(token)
    st = json.loads(path.read_text()) if path.is_file() else {}
    available = trials(token)
    study = study_of(token)
    if not st.get("order"):
        rng = random.Random(token)
        catches = [t for t, v in available.items() if v["catch"]]
        rest = sorted(t for t, v in available.items() if not v["catch"])
        rng.shuffle(rest)
        order = rest[: max(0, study.pairs - len(catches))] + catches
        rng.shuffle(order)
        st = {"order": order, "startedAt": now()}
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(st, indent=1))
    answers = {
        p.stem: json.loads(p.read_text())
        for p in (STUDY_DIR / "votes" / token / "answers").glob("*.json")
    }
    # A trial withdrawn from the manifest after the order was fixed drops out.
    order = [t for t in st["order"] if t in available]
    return {
        "order": order,
        "trials": {t: available[t] for t in order},
        "answers": answers,
        "finished": bool(st.get("finishedAt")),
        "allowSame": study.allow_same,
    }


def answer(token: str, trial_id: str, body: dict[str, Any]) -> dict[str, Any]:
    """Saves the rater's answer to one trial, replacing an earlier one.

    Args:
        token: The rater.
        trial_id: A trial in the rater's order.
        body: ``real`` and ``sync``, each "A", "B" or, where the study allows
            it, "same"; optionally ``ms`` spent and the ``position`` in the
            order.

    Returns:
        The saved answer.

    Raises:
        KeyError: The trial is not in the rater's order.
        ValueError: An answer is missing or not allowed in this study.
    """
    if trial_id not in state(token)["order"]:
        raise KeyError(trial_id)
    allowed = ("A", "B", "same") if study_of(token).allow_same else ("A", "B")
    if body.get("real") not in allowed or body.get("sync") not in allowed:
        raise ValueError(f"answer {' or '.join(allowed)} to both questions")
    row = {
        "real": body["real"],
        "sync": body["sync"],
        "ms": int(body.get("ms") or 0),
        "position": int(body.get("position") or 0),
        "at": now(),
    }
    path = STUDY_DIR / "votes" / token / "answers" / f"{trial_id}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(row))
    return row


def finish(token: str) -> None:
    """Records that the rater finished; ``state`` must have run first."""
    path = state_path(token)
    st = json.loads(path.read_text())
    st["finishedAt"] = now()
    path.write_text(json.dumps(st, indent=1))


def main() -> None:
    """Creates a rater link, or lists raters and their progress."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    new = sub.add_parser("new", help="create a private rating link")
    new.add_argument("label", help="who it is for (only you see this)")
    new.add_argument("--study", choices=sorted(STUDIES), default="main")
    sub.add_parser("list", help="links and progress")
    args = parser.parse_args()
    STUDY_DIR.mkdir(parents=True, exist_ok=True)
    everyone = raters()
    base = f"https://{settings.canonical_host}/rate/"
    if args.cmd == "new":
        token = secrets.token_urlsafe(16)
        everyone[token] = {
            "label": args.label,
            "study": args.study,
            "created": now(),
        }
        (STUDY_DIR / "raters.json").write_text(json.dumps(everyone, indent=1))
        os.chmod(STUDY_DIR / "raters.json", 0o600)
        print(f"{args.label}: {base}{token}")
    else:
        for token, rater in everyone.items():
            answered = len(
                list((STUDY_DIR / "votes" / token / "answers").glob("*.json"))
            )
            done = state_path(token).is_file() and json.loads(
                state_path(token).read_text()
            ).get("finishedAt")
            print(
                f"{rater['label']} [{rater.get('study', 'main')}]: "
                f"{answered} answered{' · finished' if done else ''} · "
                f"{base}{token}"
            )


if __name__ == "__main__":
    main()
