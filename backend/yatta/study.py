"""Rating study on Yatta's own site: one private link per rater, no account needed.

    python -m yatta.study new "Rater A"      # prints https://<host>/rate/<token>
    python -m yatta.study new "Rater F" --study finetune   # another study (see STUDIES; its manifest sits beside the main one)
    python -m yatta.study list               # links, progress

The trials (blind A/B clips and their model mapping) come from a study manifest kept outside this repository
(``YATTA_STUDY_MANIFEST``, default the research repo's experiments/008-proposal-study/runs/rating/manifest.json, with the
clips in ``clips/`` beside it). Only trials published there (with an ``asset``) are shown, so a person's clips stay out
until their consent is recorded. Answers are written under ``<data>/study/votes/<token>/answers/<trial>.json``, the
layout the study's analysis script reads; the page never learns which model is which.
"""

import argparse
import datetime
import json
import os
import random
import secrets
from pathlib import Path

from yatta.config import settings

# Each study: (manifest file beside MANIFEST, pairs per rater, whether "same" -- can't tell them apart -- is allowed).
# The main study is forced choice; the others compare clips close enough that "can't tell" is a real answer.
STUDIES = {
    "main": (
        "manifest.json",
        36,
        False,
    ),  # every model against real footage and each other
    "finetune": (
        "manifest_ft.json",
        40,
        True,
    ),  # fine-tuned vs stock LatentSync vs real footage
    "backyard": (
        "manifest_backyard.json",
        40,
        True,
    ),  # a self-test: real footage vs fine-tuned
    "backyard3": (
        "manifest_backyard_stock.json",
        3,
        True,
    ),  # three-pair quick tests: real vs stock LatentSync
    "backyard3b": ("manifest_backyard_stock2.json", 3, True),
    "backyard3c": ("manifest_backyard_stock3.json", 3, True),
}
ROOT = Path(settings.data) / "study"
MANIFEST = Path(
    os.environ.get("YATTA_STUDY_MANIFEST")
    or settings.gt("experiments/008-proposal-study/runs/rating/manifest.json")
)


def now():
    return datetime.datetime.now(datetime.UTC).isoformat()


def raters():
    path = ROOT / "raters.json"
    return json.loads(path.read_text()) if path.is_file() else {}


def valid(token):
    return (
        isinstance(token, str)
        and 16 <= len(token) <= 64
        and token.replace("-", "").replace("_", "").isalnum()
        and token in raters()
    )


def study_of(token):
    return STUDIES.get(
        raters().get(token, {}).get("study", "main"), STUDIES["main"]
    )


def trials(token):
    """{trial id: {"sequential": bool, "catch": bool}} for the published trials of this rater's study."""
    manifest = json.loads((MANIFEST.parent / study_of(token)[0]).read_text())[
        "trials"
    ]
    return {
        t: {
            "sequential": bool(v.get("sequential")),
            "catch": bool(v.get("catch")),
        }
        for t, v in manifest.items()
        if v.get("asset")
    }


def clip(token, trial_id):
    if trial_id not in trials(token):
        return None
    path = MANIFEST.parent / "clips" / f"{trial_id}.mp4"
    return path if path.is_file() else None


def state_path(token):
    return ROOT / "votes" / f"{token}.json"


def state(token):
    """The rater's order (fixed at first visit), answers so far and whether they finished."""
    path = state_path(token)
    st = json.loads(path.read_text()) if path.is_file() else {}
    available = trials(token)
    per_rater = study_of(token)[1]
    if not st.get("order"):
        rng = random.Random(token)
        catches = [t for t, v in available.items() if v["catch"]]
        rest = sorted(t for t, v in available.items() if not v["catch"])
        rng.shuffle(rest)
        order = rest[: max(0, per_rater - len(catches))] + catches
        rng.shuffle(order)
        st = {"order": order, "startedAt": now()}
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(st, indent=1))
    answers = {
        p.stem: json.loads(p.read_text())
        for p in (ROOT / "votes" / token / "answers").glob("*.json")
    }
    order = [t for t in st["order"] if t in available]
    return {
        "order": order,
        "trials": {t: available[t] for t in order},
        "answers": answers,
        "finished": bool(st.get("finishedAt")),
        "allowSame": study_of(token)[2],
    }


def answer(token, trial_id, body):
    if trial_id not in state(token)["order"]:
        raise KeyError(trial_id)
    allowed = ("A", "B", "same") if study_of(token)[2] else ("A", "B")
    if body.get("real") not in allowed or body.get("sync") not in allowed:
        raise ValueError(f"answer {' or '.join(allowed)} to both questions")
    row = {
        "real": body["real"],
        "sync": body["sync"],
        "ms": int(body.get("ms") or 0),
        "position": int(body.get("position") or 0),
        "at": now(),
    }
    path = ROOT / "votes" / token / "answers" / f"{trial_id}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(row))
    return row


def finish(token):
    path = state_path(token)
    st = json.loads(path.read_text())
    st["finishedAt"] = now()
    path.write_text(json.dumps(st, indent=1))


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    new = sub.add_parser("new", help="create a private rating link")
    new.add_argument("label", help="who it is for (only you see this)")
    new.add_argument("--study", choices=sorted(STUDIES), default="main")
    sub.add_parser("list", help="links and progress")
    args = parser.parse_args()
    ROOT.mkdir(parents=True, exist_ok=True)
    everyone = raters()
    base = f"https://{settings.canonical_host}/rate/"
    if args.cmd == "new":
        token = secrets.token_urlsafe(16)
        everyone[token] = {
            "label": args.label,
            "study": args.study,
            "created": now(),
        }
        (ROOT / "raters.json").write_text(json.dumps(everyone, indent=1))
        os.chmod(ROOT / "raters.json", 0o600)
        print(f"{args.label}: {base}{token}")
    else:
        for token, r in everyone.items():
            answered = len(
                list((ROOT / "votes" / token / "answers").glob("*.json"))
            )
            done = state_path(token).is_file() and json.loads(
                state_path(token).read_text()
            ).get("finishedAt")
            print(
                f"{r['label']} [{r.get('study', 'main')}]: {answered} answered{' · finished' if done else ''} · {base}{token}"
            )


if __name__ == "__main__":
    main()
