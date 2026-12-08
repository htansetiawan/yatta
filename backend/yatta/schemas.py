"""Request and response models of the public API (/api/v1). They define the OpenAPI schema the web client is typed from."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Engine = str  # an id from GET /api/v1/engines


class Model(BaseModel):
    model_config = ConfigDict(extra="allow")


class Ok(Model):
    ok: bool = True


# ---- session ---------------------------------------------------------------------------------------


class SessionCreate(BaseModel):
    key: str = Field(description="Access key")


class Session(Model):
    signed_in: bool
    role: Literal["owner", "guest"] | None = Field(
        None, description="guest: a reviewer's curated view"
    )
    max_script_chars: int | None = Field(
        None, description="Longest script this session may render"
    )


# ---- system ----------------------------------------------------------------------------------------


class GpuProcess(Model):
    pid: int
    memory: int
    own: bool
    label: str


class Gpu(Model):
    available: bool
    name: str | None = None
    utilization: int | None = None
    memory_used: int | None = None
    memory_total: int | None = None
    foreign_busy: bool | None = None
    processes: list[GpuProcess] = []


class Status(Model):
    gpu: Gpu
    disk_free_gb: float
    elevenlabs: bool
    kokoro: bool = False
    clone: bool
    engines: dict[str, bool]
    queue: dict
    training: int
    poll_minutes: int


# ---- engines and avatars ---------------------------------------------------------------------------


class EngineInfo(Model):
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
    feature: str
    label: str
    note: str
    metrics: dict = {}
    preview_url: str | None = None
    poster_url: str | None = None


class Avatar(Model):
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
    name: str = "Quick avatar"
    upload: str
    consent: bool


class Quick(Model):
    id: str
    name: str
    state: Literal["preparing", "ready", "failed"]
    detail: str | None = None
    created: str
    seconds: float | None = None


# ---- voices ----------------------------------------------------------------------------------------


class Voice(Model):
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
    elevenlabs: list[Voice]
    kokoro: list[Voice] = []
    mms: list[Voice]
    clone: list[Voice]
    clone_available: bool


class VoiceSampleRequest(BaseModel):
    provider: Literal["elevenlabs", "kokoro", "mms"]
    id: str


class Url(Model):
    url: str


class CloneCreate(BaseModel):
    name: str = "My voice"
    upload: str
    consent: bool
    clip: str | None = None
    text: str | None = None


# ---- uploads ---------------------------------------------------------------------------------------


class UploadStart(BaseModel):
    kind: Literal["video", "audio", "background"]
    name: str = "file"
    size: int


class UploadTicket(Model):
    id: str
    chunk_limit: int


class UploadProgress(Model):
    received: int


class Upload(Model):
    id: str
    kind: str
    name: str
    size: int
    sha256: str | None = None
    seconds: float | None = None
    created: str


class Background(Model):
    id: str
    name: str
    url: str


# ---- renders ---------------------------------------------------------------------------------------


class VoiceChoice(BaseModel):
    provider: Literal["elevenlabs", "kokoro", "mms", "clone", "upload"]
    id: str | None = None


class BackgroundChoice(BaseModel):
    type: Literal["original", "color", "image"] = "original"
    value: str | None = None
    upload: str | None = None


class RenderCreate(BaseModel):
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
    title: str | None = None


# ---- training --------------------------------------------------------------------------------------


class TrainingCreate(BaseModel):
    name: str = "My avatar"
    uploads: list[str]
    consent: bool


class Crop(BaseModel):
    x: int
    y: int
    size: int


class TrainingApprove(BaseModel):
    crops: list[Crop]
    features: list[str]


class Training(Model):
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
