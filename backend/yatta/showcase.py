"""What a guest sees: a curated, ordered slice of the studio for reviewers.

The owner key sees everything. The guest key (``python -m yatta.auth --guest``) sees only what
``<data>/showcase.json`` lists, plus whatever guests made themselves, and can only render with the engines and
voices that file allows. Everything a guest creates (uploads, Quick avatars, cloned voices, renders) is marked
``"guest": true``. Guests can change or delete only those items. See docs/showcase.example.json.

The file is read again whenever it changes, so the owner can re-curate without restarting the server.
"""

import json
from pathlib import Path

from yatta.config import settings

# Used when showcase.json leaves a field out.
DEFAULTS = {
    "avatars": [],  # ids, or {"id": ..., "name": ...} to rename; guests see them in this order
    "voices": [],  # cloned-voice ids guests may use
    "providers": [
        "kokoro",
        "mms",
        "clone",
        "upload",
    ],  # voice sources guests may use (not paid ElevenLabs)
    "engines": [
        "latentsync",
        "gaussiantalker",
    ],  # engines guests may render with
    "renders": [],  # example videos: ids, or {"id": ..., "title": ...}
    "max_script_chars": 600,  # about 40 s of speech, so one guest can't hold the GPU for long
}

_cache = {"stamp": None, "config": dict(DEFAULTS)}


def path():
    return Path(settings.data) / "showcase.json"


def config():
    """The showcase settings, merged over ``DEFAULTS``; a missing or broken file means the defaults."""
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
    """Ordered (id, display name or None) pairs for a list of ids or {"id", label} objects."""
    out = []
    for item in config()[key]:
        if isinstance(item, str):
            out.append((item, None))
        elif isinstance(item, dict) and item.get("id"):
            out.append((item["id"], item.get(label)))
    return out


def avatars(all_avatars):
    """Curated avatars in showcase order, renamed if the file says so, then the guests' own Quick avatars."""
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


def avatar_visible(avatar_id, all_avatars):
    return any(a["id"] == avatar_id for a in avatars(all_avatars))


def engine_allowed(engine_id):
    return engine_id in config()["engines"]


def provider_allowed(provider):
    return provider in config()["providers"]


def voice_visible(profile):
    """A cloned voice is visible if it is listed or a guest made it."""
    return bool(profile.get("guest")) or profile["id"] in config()["voices"]


def renders(jobs):
    """The guests' own renders (newest first), then the example videos in showcase order, retitled."""
    by_id = {j["id"]: j for j in jobs}
    own = [j for j in jobs if j.get("guest")]
    examples = [
        {**by_id[i], "title": title or by_id[i]["title"], "locked": True}
        for i, title in _entries("renders", "title")
        if i in by_id and by_id[i]["state"] == "done"
    ]
    return own + examples


def render_visible(job):
    return bool(job.get("guest")) or any(
        i == job["id"] for i, _ in _entries("renders", "title")
    )
