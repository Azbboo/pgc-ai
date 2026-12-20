"""Separate input and output models so credentials are never serialized in responses."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.services.llm_route import ProtocolName

ProfileId = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{2,48}$")]
ModelName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Url = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=512)]


class ProfileFields(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    display_name: str = Field(min_length=1, max_length=40)
    protocol: ProtocolName
    base_url: Url
    model: ModelName
    enabled: bool = True
    sort_order: int = 0
    note: str = Field(default="", max_length=80)


class ProfileInput(ProfileFields):
    id: ProfileId | None = None
    api_key: str | None = Field(default=None, max_length=2048, repr=False)


class ProfileOutput(ProfileFields):
    id: ProfileId
    has_api_key: bool


class SceneBindings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fast: str = ""
    reasoning: str = ""
    brief: str = ""


class LlmHubFields(BaseModel):
    model_config = ConfigDict(extra="forbid")
    profiles: list[ProfileInput] = Field(max_length=20)
    scene_bindings: SceneBindings = Field(default_factory=SceneBindings)
    fallback_order: list[ProfileId] = Field(default_factory=list)


class AdminLlmHubUpdate(LlmHubFields):
    expected_version: int = Field(ge=0, strict=True)


class AdminLlmPreset(BaseModel):
    label: str
    protocol: ProtocolName
    base_url: str
    model: str


class AdminLlmHubResponse(BaseModel):
    version: int = 0
    llm_configured: bool
    engine_mode: str
    profiles: list[ProfileOutput]
    scene_bindings: SceneBindings
    fallback_order: list[str]
    presets: list[AdminLlmPreset]


class AdminLlmTestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int | None = Field(default=None, ge=0, strict=True)
    profile_id: ProfileId | None = None
    protocol: ProtocolName | None = None
    base_url: Url | None = None
    model: ModelName | None = None
    api_key: str | None = Field(default=None, max_length=2048, repr=False)


class AdminLlmTestResponse(BaseModel):
    version: int = 0
    ok: bool
    latency_ms: int
    protocol: ProtocolName
    model: str
    status_code: int | None
    error_code: str
    message_cn: str
    reply_preview: str


class ChatModelOption(BaseModel):
    id: str
    label: str
    scenes: list[str]
    is_default: bool


class ChatModelCatalogResponse(BaseModel):
    default_mode: Literal["auto"]
    llm_configured: bool
    models: list[ChatModelOption]
