"""Request and response models of the public API (/api/v1).

They define the OpenAPI schema the web client is typed from.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Engine = str  # an id from GET /api/v1/engines


class Model(BaseModel):
    """Base of the response models: undeclared fields are passed through."""

    model_config = ConfigDict(extra="allow")


class Ok(Model):
    """A reply that only confirms the request succeeded."""

    ok: bool = True


# ---- session ----------------------------------------------------------------


class SessionCreate(BaseModel):
    """A sign-in request."""

    key: str = Field(description="Access key")


class Session(Model):
    """This browser's session."""

    signed_in: bool
    role: Literal["owner", "guest"] | None = Field(
        None, description="guest: a reviewer's curated view"
    )
    max_script_chars: int | None = Field(
        None, description="Longest script this session may render"
    )


# ---- system -----------------------------------------------------------------


class GpuProcess(Model):
    """A process using the GPU; memory in MiB."""

    pid: int
    memory: int
    own: bool
    label: str


class Gpu(Model):
    """The GPU's load and the processes using it."""

    available: bool
    name: str | None = None
    utilization: int | None = None
    memory_used: int | None = None
    memory_total: int | None = None
    foreign_busy: bool | None = None
    processes: list[GpuProcess] = []


class Status(Model):
    """Server status: GPU, disk space, voices, engines, queue and training."""

    gpu: Gpu
    disk_free_gb: float
    elevenlabs: bool
    kokoro: bool = False
    clone: bool
    engines: dict[str, bool]
    queue: dict
    training: int
    poll_minutes: int


# ---- engines and avatars ----------------------------------------------------


class EngineInfo(Model):
    """A video engine and what it needs from an avatar."""

    id: str
    name: str = Field(description="Picker title, e.g. Realistic")
    model: str = Field(
        description="The model behind the engine, e.g. LatentSync 1.6"
    )
    summary: str
    badge: str | None = None
    needs: Literal["clip", "photo", "trained"] = Field(
        description="What an avatar must provide"
    )
    backgrounds: bool = Field(description="Can replace the background")
    speech_models: bool = Field(
        description="Offers the avatar's speech-feature variants"
    )
    background_note: str = ""
    speed: str
    licence: str
    available: bool = Field(description="Installed on this server")


class Variant(Model):
    """One speech-feature variant of an avatar, with its preview video."""

    feature: str
    label: str
    note: str
    metrics: dict = {}
    preview_url: str | None = None
    poster_url: str | None = None


class Avatar(Model):
    """An avatar, the engines that can render it and its variants."""

    id: str
    name: str
    edition: str | None = ""
    summary: str | None = ""
    experiment: str | None = None
    default_feature: str
    source: Literal["experiment", "studio", "quick"]
    engines: list[Engine]
    variants: list[Variant]


class QuickCreate(BaseModel):
    """A request to make a Quick avatar from an uploaded video."""

    name: str = "Quick avatar"
    upload: str
    consent: bool


class Quick(Model):
    """A Quick avatar and how far its preparation has got."""

    id: str
    name: str
    state: Literal["preparing", "ready", "failed"]
    detail: str | None = None
    created: str
    seconds: float | None = None


# ---- voices -----------------------------------------------------------------


class Voice(Model):
    """A stock voice from the catalogue, or a cloned voice."""

    id: str
    name: str
    gender: str | None = ""
    accent: str | None = ""
    style: str | None = ""
    state: Literal["preparing", "ready", "failed"] | None = None
    detail: str | None = None
    sample_url: str | None = None
    locked: bool = Field(
        False, description="True if this session may not delete it"
    )


class VoiceCatalogue(Model):
    """The voices this session may use, by provider."""

    elevenlabs: list[Voice]
    kokoro: list[Voice] = []
    mms: list[Voice]
    clone: list[Voice]
    clone_available: bool


class VoiceSampleRequest(BaseModel):
    """A request for a short sample of a stock voice."""

    provider: Literal["elevenlabs", "kokoro", "mms"]
    id: str


class Url(Model):
    """A link to a media file."""

    url: str


class CloneCreate(BaseModel):
    """A request to clone a voice from an uploaded recording."""

    name: str = "My voice"
    upload: str
    consent: bool
    clip: str | None = None
    text: str | None = None


# ---- uploads ----------------------------------------------------------------


class UploadStart(BaseModel):
    """A request to begin a chunked upload of ``size`` bytes."""

    kind: Literal["video", "audio", "background"]
    name: str = "file"
    size: int


class UploadTicket(Model):
    """A started upload and the largest chunk the server accepts, in bytes."""

    id: str
    chunk_limit: int


class UploadProgress(Model):
    """The number of bytes of an upload stored so far."""

    received: int


class Upload(Model):
    """A finished upload."""

    id: str
    kind: str
    name: str
    size: int
    sha256: str | None = None
    seconds: float | None = None
    created: str


class Background(Model):
    """An uploaded background image."""

    id: str
    name: str
    url: str


# ---- renders ----------------------------------------------------------------


class VoiceChoice(BaseModel):
    """The voice a render speaks with, or ``upload`` for recorded audio."""

    provider: Literal["elevenlabs", "kokoro", "mms", "clone", "upload"]
    id: str | None = None


class BackgroundChoice(BaseModel):
    """What goes behind the avatar: the original, a colour or an image."""

    type: Literal["original", "color", "image"] = "original"
    value: str | None = None
    upload: str | None = None


class RenderCreate(BaseModel):
    """A request to render a video."""

    avatar: str
    feature: str | None = Field(
        None, description="Speech model, for engines with speech_models"
    )
    engine: Engine = "latentsync"
    text: str = ""
    voice: VoiceChoice
    audio_upload: str | None = None
    background: BackgroundChoice = BackgroundChoice()
    title: str | None = None


class Render(Model):
    """A render job and, once it is done, its video."""

    id: str
    created: str
    updated: str
    state: Literal[
        "queued",
        "voicing",
        "features",
        "waiting_gpu",
        "rendering",
        "encoding",
        "done",
        "failed",
        "cancelled",
    ]
    detail: str = ""
    title: str
    text: str = ""
    avatar: str
    avatar_name: str
    feature: str
    engine: Engine = "gaussiantalker"
    engine_name: str | None = None
    engine_model: str | None = None
    voice: dict
    duration: float | None = None
    published: str | None = None
    video_url: str | None = None
    poster_url: str | None = None
    watch_url: str | None = None
    locked: bool = Field(
        False,
        description="True for an example video this session may not change",
    )


class PublishRequest(BaseModel):
    """A request to share a render, optionally under a new title."""

    title: str | None = None


# ---- training ---------------------------------------------------------------


class TrainingCreate(BaseModel):
    """A request to train a 3D avatar from uploaded videos."""

    name: str = "My avatar"
    uploads: list[str]
    consent: bool


class Crop(BaseModel):
    """A square crop of a video, in pixels of the upright frame."""

    x: int
    y: int
    size: int


class TrainingApprove(BaseModel):
    """Reviewed crops, one per video, and the speech models to train."""

    crops: list[Crop]
    features: list[str]


class Training(Model):
    """A trained or training avatar and its progress."""

    id: str
    name: str
    state: Literal["framing", "review", "training", "ready", "failed"]
    created: str
    features: list[str] = []
    crops: list[dict] | None = None
    events: list[list[str]] = []
    progress: dict = {}
    ready_features: list[str] = []
    failure: str | None = None
    active: bool = False
