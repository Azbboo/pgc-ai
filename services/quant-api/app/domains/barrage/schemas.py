"""Public feed models never carry account identifiers. Mute records are admin-only."""

from typing import Literal

from pydantic import BaseModel, Field, StrictBool

Channel = Literal["CN_A", "US", "ALL"]
Stance = Literal["CHAT", "BULL", "RELAY", "BEAR"]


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
    channel: Channel
    online_count: int
    muted_until: str | None = Field(description="未禁言时为空，永久禁言时也为空且禁言原因非空")
    mute_reason: str
    hot_symbols: list[BarrageHotSymbol]
    items: list[BarrageMessageItem] = Field(description="按发送时间倒序，最新在前")


class BarragePostRequest(BaseModel):
    channel: Channel = "CN_A"
    content: str = Field(description="清理空白与控制字符后限 1 至 60 字")
    stance: Stance = "CHAT"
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
    enabled: StrictBool


class BarrageSettingsResponse(BaseModel):
    enabled: bool


class BarrageActionResponse(BaseModel):
    ok: bool
