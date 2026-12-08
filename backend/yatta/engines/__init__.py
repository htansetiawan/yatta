"""Video engines, one module each.

The studio, the API and the web app read this registry and nothing else. To
add a model, write ``yatta/engines/<name>.py`` with an ``Engine`` subclass
(see ``base.py``) and list it in ENGINES. Its ``available()`` check hides it
until the model is installed on the server.
"""

from typing import Any

from yatta.engines.base import Engine, RenderJob, face_clip, face_photo
from yatta.engines.gaussiantalker import GaussianTalker
from yatta.engines.latentsync import LatentSync
from yatta.engines.longcat import LongCat
from yatta.engines.minimax_h3 import MiniMaxH3

__all__ = [
    "ENGINES",
    "Engine",
    "RenderJob",
    "face_clip",
    "face_photo",
    "for_avatar",
    "get",
    "info",
]

# In picker order.
ENGINES = {
    engine.id: engine
    for engine in (LatentSync(), MiniMaxH3(), LongCat(), GaussianTalker())
}


def get(engine_id: str) -> Engine:
    """Returns the engine with this id.

    Raises:
        KeyError: There is no such engine.
    """
    return ENGINES[engine_id]


def info() -> list[dict[str, Any]]:
    """Returns every engine as /api/v1/engines lists it, in picker order."""
    return [engine.info() for engine in ENGINES.values()]


def for_avatar(avatar: dict[str, Any]) -> list[str]:
    """Returns the ids of the installed engines that can render this avatar."""
    return [
        engine.id
        for engine in ENGINES.values()
        if engine.available() and engine.supports(avatar)
    ]
