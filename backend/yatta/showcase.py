"""What a guest sees: a curated, ordered slice of the studio for reviewers.

The owner key sees everything. The guest key (``python -m yatta.auth --guest``)
sees only what ``<data>/showcase.json`` lists, plus whatever guests made
themselves, and can only render with the engines and voices that file allows.
Everything a guest creates (uploads, Quick avatars, cloned voices, renders) is
marked ``"guest": true``. Guests can change or delete only those items. See
docs/showcase.example.json.

The file is read again whenever it changes, so the owner can re-curate without
restarting the server.
"""

import json
from pathlib import Path

from yatta.config import settings

# Used when showcase.json leaves a field out.
DEFAULTS = {
    # Ids, or {"id": ..., "name": ...} to rename; guests see them in this order.
    "avatars": [],
    # Cloned-voice ids guests may use.
    "voices": [],
    # Voice sources guests may use (not paid ElevenLabs).
    "providers": ["kokoro", "mms", "clone", "upload"],
    # Engines guests may render with.
    "engines": ["latentsync", "gaussiantalker"],
    # Example videos: ids, or {"id": ..., "title": ...}.
    "renders": [],
    # About 40 s of speech, so one guest can't hold the GPU for long.
    "max_script_chars": 600,
}

_cache = {"stamp": None, "config": dict(DEFAULTS)}


def path() -> Path:
    """Returns the location of the showcase file."""
    return Path(settings.data) / "showcase.json"


def config() -> dict:
    """Returns the showcase settings, merged over ``DEFAULTS``.

    A missing or broken file means the defaults.
    """
    try:
        info = path().stat()
    except OSError:
        return dict(DEFAULTS)
    stamp = (info.st_mtime_ns, info.st_size)
    if stamp != _cache["stamp"]:
        try:
            loaded = json.loads(path().read_text())
        except (OSError, ValueError):
            loaded = {}
        _cache.update(
            stamp=stamp,
            config={
                **DEFAULTS,
                **{k: v for k, v in loaded.items() if k in DEFAULTS},
            },
        )
    return _cache["config"]


def _entries(key, label):
    """Returns (id, display name or None) pairs, in order, for list ``key``.

    The list holds ids or objects with an ``id`` and a ``label`` field.
    """
    out = []
    for item in config()[key]:
        if isinstance(item, str):
            out.append((item, None))
        elif isinstance(item, dict) and item.get("id"):
            out.append((item["id"], item.get(label)))
    return out


def avatars(all_avatars: list[dict]) -> list[dict]:
    """Returns the avatars a guest sees.

    First the curated avatars in showcase order, renamed if the file says so,
    then the guests' own Quick avatars.
    """
    by_id = {a["id"]: a for a in all_avatars}
    curated = [
        {
            **by_id[i],
            "name": name or by_id[i]["name"],
            "edition": "" if name else by_id[i].get("edition"),
        }
        for i, name in _entries("avatars", "name")
        if i in by_id
    ]
    return curated + [a for a in all_avatars if a.get("guest")]


def avatar_visible(avatar_id: str, all_avatars: list[dict]) -> bool:
    """Tells whether a guest may see and render the avatar ``avatar_id``."""
    return any(a["id"] == avatar_id for a in avatars(all_avatars))


def engine_allowed(engine_id: str) -> bool:
    """Tells whether guests may render with the engine ``engine_id``."""
    return engine_id in config()["engines"]


def provider_allowed(provider: str) -> bool:
    """Tells whether guests may use voices from ``provider``."""
    return provider in config()["providers"]


def voice_visible(profile: dict) -> bool:
    """Tells whether a cloned voice is visible: listed, or made by a guest."""
    return bool(profile.get("guest")) or profile["id"] in config()["voices"]


def renders(jobs: list[dict]) -> list[dict]:
    """Returns the renders a guest sees.

    First the guests' own renders (in the order of ``jobs``, newest first),
    then the finished example videos in showcase order, retitled and locked.
    """
    by_id = {j["id"]: j for j in jobs}
    own = [j for j in jobs if j.get("guest")]
    examples = [
        {**by_id[i], "title": title or by_id[i]["title"], "locked": True}
        for i, title in _entries("renders", "title")
        if i in by_id and by_id[i]["state"] == "done"
    ]
    return own + examples


def render_visible(job: dict) -> bool:
    """Tells whether a guest may see a render: a guest's own, or an example."""
    return bool(job.get("guest")) or any(
        i == job["id"] for i, _ in _entries("renders", "title")
    )
