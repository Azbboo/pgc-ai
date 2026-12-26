from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Observation(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)


class USAsset(Observation):
    symbol: str
    name_cn: str
    us_trade_date: date | None
    ret_1d: float | None
    ret_5d: float | None
    ret_20d: float | None
    source: str | None


class USSectorTrend(USAsset):
    subtheme_code: str
    subtheme_name: str
    leaders: list[USAsset]
    active: bool


class ClusterStock(Observation):
    symbol: str
    name: str
    pct_chg: float | None
    score: float
    strategies: list[str]


class StrategyClusterItem(Observation):
    cluster_code: str
    cluster_name: str
    cluster_kind: Literal["SUBTHEME", "INDUSTRY", "CONCEPT"]
    stock_count: int
    strategy_count: int
    avg_score: float
    symbols: list[str]
    stocks: list[ClusterStock]
    has_catalyst: bool
    us_etf_symbol: str | None
    us_etf_ret_1d: float | None
    signal_tag: str


class SubthemeMember(Observation):
    symbol: str
    name: str
    pct_chg: float
    amount_yi: float
    latent_selected: bool = False
    latent_wave: Literal["WAVE1", "WAVE2"] | None = None
    latent_score: float | None = None
    latent_reason: str | None = None


class LatentDirection(Observation):
    source: Literal["SUBTHEME_18", "DYNAMIC_CONCEPT"]
    code: str
    name: str
    wave: Literal["WAVE1", "WAVE2"]
    wave_label: Literal["一浪初动", "二波重启"]
    dir_score: float
    avg_pct: float
    rs_1d_pct: float
    red_ratio_pct: float
    mf_net_yi: float | None
    picks: list[SubthemeMember]


class SubthemePulse(Observation):
    trade_date: date
    subtheme_code: str
    subtheme_name: str
    member_count: int
    adv_count: int
    red_ratio_pct: float | None
    avg_pct: float | None
    median_pct: float | None
    rs_1d_pct: float | None
    rs_5d_pct: float | None
    rs_20d_pct: float | None
    amount_yi: float | None
    vol_ratio_5d: float | None
    mf_net_yi: float | None
    mf_net_5d_yi: float | None
    zt_cnt: int
    strategy_cluster_cnt: int
    strategy_cluster_symbols: list[str]
    catalyst_cnt_72h: int
    us_etf_symbol: str
    us_trade_date: date | None
    us_etf_ret_1d: float | None
    us_etf_ret_5d: float | None
    us_etf_ret_20d: float | None
    rank_today: int | None
    rank_delta_3d: int | None
    early_ignition_score: float = Field(ge=0, le=100)
    stage: Literal["EARLY_IGNITION", "FERMENTING", "CROWDED", "NEUTRAL"]
    stage_label: str
    top_members: list[SubthemeMember]
    signal_reasons: list[str]


class CrossMarketResponse(Observation):
    trade_date: date | None
    us_trends: list[USSectorTrend]
    subthemes: list[SubthemePulse]
    strategy_clusters: list[StrategyClusterItem]
    latent_directions: list[LatentDirection] = Field(default_factory=list)
