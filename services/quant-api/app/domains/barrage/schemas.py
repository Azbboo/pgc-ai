"""Public feed models never carry account identifiers. Mute records are admin-only."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

Channel = Literal["CN_A", "US", "ALL"]
UserStance = Literal["CHAT", "BULL", "RELAY", "BEAR"]
Stance = Literal["CHAT", "BULL", "RELAY", "BEAR", "SIGNAL"]
SourceFilter = Literal["ALL", "SIGNAL", "TRADER"]


class BarrageMention(BaseModel):
    symbol: str
    name: str
    market: Literal["CN_A", "US"]
    pct_chg: float | None = None


class BarrageMessageItem(BaseModel):
    message_id: str
    channel: Channel
    author_label: str
    is_anonymous: bool
    is_self: bool
    content: str
    stance: Stance
    is_resonance: bool = False
    symbol: str
    symbol_name: str
    symbol_market: Literal["CN_A", "US", ""]
    mentions: list[BarrageMention] = Field(max_length=3)
    like_count: int
    liked_by_me: bool
    created_at: str


class BarrageHotSymbol(BarrageMention):
    mention_count: int
    bull_count: int
    relay_count: int
    bear_count: int


class BarrageFeedResponse(BaseModel):
    enabled: bool
    strategy_signals_enabled: bool = True
    channel: Channel
    online_count: int
    muted_until: str | None = Field(description="未禁言时为空，永久禁言时也为空且禁言原因非空")
    mute_reason: str
    hot_symbols: list[BarrageHotSymbol]
    items: list[BarrageMessageItem] = Field(description="按发送时间倒序，最新在前")


class BarragePostRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    channel: Channel = "CN_A"
    content: str = Field(description="清理空白与控制字符后限 1 至 60 字")
    stance: UserStance = "CHAT"
    symbol: str | None = Field(None, max_length=32)
    is_anonymous: StrictBool = False


class BarrageReactResponse(BaseModel):
    message_id: str
    like_count: int
    liked_by_me: bool


class BarrageMuteRequest(BaseModel):
    message_id: str | None = Field(None, min_length=1, max_length=32)
    user_id: str | None = Field(None, min_length=1, max_length=64)
    duration: Literal["10m", "24h", "permanent"] = "24h"
    reason: str = Field("", max_length=160)


class BarrageMuteItem(BaseModel):
    user_id: str
    username: str
    display_name: str
    muted_until: str | None
    reason: str
    muted_by: str
    created_at: str


class BarrageSettingsRequest(BaseModel):
    enabled: StrictBool | None = None
    strategy_signals_enabled: StrictBool | None = None

    @model_validator(mode="after")
    def require_setting(self) -> "BarrageSettingsRequest":
        if self.enabled is None and self.strategy_signals_enabled is None:
            raise ValueError("至少提供一个设置项")
        return self


class BarrageSettingsResponse(BaseModel):
    enabled: bool
    strategy_signals_enabled: bool


class BarrageActionResponse(BaseModel):
    ok: bool
