"""US Market & Options Vertical HTTP Routes (`/api/v1/us/*`) — Zero Raw SQL."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Request

from app.auth.owner import private_owner
from app.auth.security import AuthUser, get_current_user, get_optional_user, require_admin
from app.config import Settings, get_settings
from app.connectors.us_market.us_events_calendar import get_us_symbol_events_bundle
from app.domains.admin.ops_service import get_us_universe_symbol_snapshot
from app.domains.audit.logger import extract_client_context, write_audit_log
from app.domains.copilot.service import enforce_copilot_quota
from app.domains.copilot.us_copilot_service import (
    run_us_copilot_analyze,
    run_us_copilot_strategy_draft,
)
from app.domains.us_options.flow_service import list_us_flow
from app.domains.us_options.lab_service import (
    create_us_strategy,
    delete_us_strategy,
    list_us_strategies,
    simulate_us_lab,
)
from app.domains.us_options.market_service import (
    get_us_expirations,
    get_us_gex_structure,
    get_us_option_chain,
    get_us_quote_and_bars,
    validate_pool_symbol,
)
from app.domains.us_options.positions_service import (
    close_us_position,
    create_us_positions,
    delete_us_position,
    list_us_positions,
    patch_us_position,
)
from app.domains.us_options.rules_service import (
    create_us_monitor_rule,
    delete_us_monitor_rule,
    list_us_monitor_rules,
    patch_us_monitor_rule,
)
from app.domains.us_options.schemas import (
    OptionStrategyDraft,
    UsCopilotAnalyzeRequest,
    UsCopilotAnalyzeResponse,
    UsCopilotDraftRequest,
    UsExpirationsResponse,
    UsFlowListResponse,
    UsGexStructureResponse,
    UsLabSimulateRequest,
    UsLabSimulateResponse,
    UsMonitorRuleCreateRequest,
    UsMonitorRuleItem,
    UsMonitorRulePatchRequest,
    UsOptionChainResponse,
    UsPortfolioGreeks,
    UsPositionCloseRequest,
    UsPositionCreateRequest,
    UsPositionItem,
    UsPositionPatchRequest,
    UsPositionsCreateResponse,
    UsPositionsListResponse,
    UsQuoteBundleResponse,
    UsStrategyCreateRequest,
    UsStrategyItem,
    UsUniverseCreateRequest,
    UsUniverseDeleteResponse,
    UsUniversePatchRequest,
    UsUniverseSymbolItem,
)
from app.domains.us_options.stress import StressRequest, StressResponse, compare
from app.domains.us_options.universe_service import (
    delete_us_universe_symbol,
    list_us_universe,
    update_us_universe_symbol,
    upsert_us_universe_symbol,
)
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(prefix="/us", tags=["us-options"])


# --- 1. Elite Pool Universe (Admin RBAC for mutations) ---


@router.get("/universe", response_model=list[UsUniverseSymbolItem])
def get_us_universe(
    include_disabled: bool = Query(default=False),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    rows = list_us_universe(db, enabled_only=not include_disabled)
    return [{**r, "updated_at": str(r["updated_at"]) if r.get("updated_at") else None} for r in rows]


@router.post("/universe", response_model=UsUniverseSymbolItem)
def add_us_universe_symbol(
    body: UsUniverseCreateRequest,
    request: Request,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    ctx = extract_client_context(request, settings=settings)
    before = get_us_universe_symbol_snapshot(db, body.symbol)
    row = upsert_us_universe_symbol(
        db,
        symbol=body.symbol,
        name_cn=body.name_cn,
        sector=body.sector,
        asset_class=body.asset_class,
        enabled=body.enabled,
        sort_order=body.sort_order,
    )
    after = {**row, "updated_at": str(row["updated_at"]) if row.get("updated_at") else None}
    write_audit_log(
        db,
        category="admin_action",
        action="us_universe_upsert",
        actor_user_id=admin.user_id,
        actor_username=admin.username,
        resource_type="us_universe",
        resource_id=str(row["symbol"]),
        ip_address=ctx["ip_address"],
        before=before,
        after=after,
        detail={"asset_class": row["asset_class"], "enabled": row["enabled"]},
    )
    return after


@router.patch("/universe/{symbol}", response_model=UsUniverseSymbolItem)
def patch_us_universe_symbol(
    symbol: str,
    body: UsUniversePatchRequest,
    request: Request,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    ctx = extract_client_context(request, settings=settings)
    before = get_us_universe_symbol_snapshot(db, symbol)
    row = update_us_universe_symbol(db, symbol, **body.model_dump(exclude_unset=True))
    after = {**row, "updated_at": str(row["updated_at"]) if row.get("updated_at") else None}
    write_audit_log(
        db,
        category="admin_action",
        action="us_universe_patch",
        actor_user_id=admin.user_id,
        actor_username=admin.username,
        resource_type="us_universe",
        resource_id=str(row["symbol"]),
        ip_address=ctx["ip_address"],
        before=before,
        after=after,
        detail=body.model_dump(exclude_unset=True),
    )
    return after


@router.delete("/universe/{symbol}", response_model=UsUniverseDeleteResponse)
def remove_us_universe_symbol(
    symbol: str,
    request: Request,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    ctx = extract_client_context(request, settings=settings)
    before = get_us_universe_symbol_snapshot(db, symbol)
    res = delete_us_universe_symbol(db, symbol)
    write_audit_log(
        db,
        category="admin_action",
        action="us_universe_delete",
        actor_user_id=admin.user_id,
        actor_username=admin.username,
        resource_type="us_universe",
        resource_id=str(res["symbol"]),
        ip_address=ctx["ip_address"],
        before=before,
        after={},
    )
    return res


# --- 2. Underlying Quotes, Option Expirations, T-Chain & GEX Structure ---


@router.get("/quotes/{symbol}", response_model=UsQuoteBundleResponse)
def get_us_quote(
    symbol: str,
    period: Literal["day", "intraday", "week"] = Query(default="day"),
    limit: int = Query(default=120, ge=10, le=365),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    return get_us_quote_and_bars(db, symbol, period=period, limit=limit, settings=settings)


@router.get("/options/{underlying}/expirations", response_model=UsExpirationsResponse)
def get_option_expirations(
    underlying: str,
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    return get_us_expirations(db, underlying, settings=settings)


@router.get("/options/{underlying}/chain", response_model=UsOptionChainResponse)
def get_option_chain(
    underlying: str,
    expiration: str | None = Query(default=None),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    return get_us_option_chain(db, underlying, expiration=expiration, settings=settings)


@router.get("/options/{underlying}/structure", response_model=UsGexStructureResponse)
def get_option_structure(
    underlying: str,
    expiration: str | None = Query(default=None),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    return get_us_gex_structure(db, underlying, expiration=expiration, settings=settings)


# --- 3. Unusual Flow Radar ---


@router.get("/flow", response_model=UsFlowListResponse)
def get_us_flow(
    underlying: str | None = Query(default=None, max_length=16),
    min_premium: float = Query(default=0.0, ge=0.0),
    sentiment: str | None = Query(default=None, max_length=16),
    min_dte: int | None = Query(default=None, ge=0),
    max_dte: int | None = Query(default=None, ge=0),
    vol_gt_oi_only: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=500),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    return list_us_flow(
        db,
        underlying=underlying,
        min_premium=min_premium,
        sentiment=sentiment,
        min_dte=min_dte,
        max_dte=max_dte,
        vol_gt_oi_only=vol_gt_oi_only,
        limit=limit,
        settings=settings,
    )


# --- 4. Payoff Sandbox & Saved Strategy Templates ---


@router.post("/lab/compare", response_model=StressResponse)
def post_lab_compare(body: StressRequest) -> StressResponse:
    return compare(body)


@router.post("/lab/simulate", response_model=UsLabSimulateResponse)
def post_lab_simulate(
    body: UsLabSimulateRequest,
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    return simulate_us_lab(db, body, settings=settings)


@router.get("/strategies", response_model=list[UsStrategyItem])
def get_strategies(
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    if user is None:
        return []
    return list_us_strategies(db, user.user_id)


@router.post("/strategies", response_model=UsStrategyItem)
def post_strategy(
    body: UsStrategyCreateRequest,
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return create_us_strategy(db, user.user_id, body)


@router.delete("/strategies/{strategy_id}")
def delete_strategy(
    strategy_id: str,
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return delete_us_strategy(db, user.user_id, strategy_id)


# --- 5. Simulation / Recording Ledger (`us_option_positions`) ---


@router.get("/positions", response_model=UsPositionsListResponse)
def get_positions(
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    if user is None:
        return {"positions": [], "portfolio_greeks": UsPortfolioGreeks().model_dump()}
    return list_us_positions(db, user.user_id, settings=settings)


@router.post("/positions", response_model=UsPositionsCreateResponse)
def post_positions(
    body: UsPositionCreateRequest,
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    return create_us_positions(db, user.user_id, body, settings=settings)


@router.post("/positions/{position_id}/close", response_model=UsPositionItem)
def post_close_position(
    position_id: str,
    body: UsPositionCloseRequest,
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    return close_us_position(db, user.user_id, position_id, body, settings=settings)


@router.patch("/positions/{position_id}", response_model=UsPositionItem)
def patch_position(
    position_id: str,
    body: UsPositionPatchRequest,
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    return patch_us_position(db, user.user_id, position_id, body, settings=settings)


@router.delete("/positions/{position_id}")
def delete_position(
    position_id: str,
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return delete_us_position(db, user.user_id, position_id)


# --- 6. Option & GEX Monitor Rules ---


@router.get("/monitor/rules", response_model=list[UsMonitorRuleItem])
def get_us_rules(
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    if user is None:
        return []
    return list_us_monitor_rules(db, user.user_id)


@router.post("/monitor/rules", response_model=UsMonitorRuleItem)
def post_us_rule(
    body: UsMonitorRuleCreateRequest,
    _owner: str = Depends(private_owner),
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return create_us_monitor_rule(db, user.user_id, body, role=user.role)


@router.patch("/monitor/rules/{rule_id}", response_model=UsMonitorRuleItem)
def patch_us_rule(
    rule_id: str,
    body: UsMonitorRulePatchRequest,
    _owner: str = Depends(private_owner),
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return patch_us_monitor_rule(db, user.user_id, rule_id, body, role=user.role)


@router.delete("/monitor/rules/{rule_id}")
def delete_us_rule(
    rule_id: str,
    _owner: str = Depends(private_owner),
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return delete_us_monitor_rule(db, user.user_id, rule_id)


@router.get("/events/{symbol}")
def get_us_events(
    symbol: str,
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Return US earnings calendar, macro catalysts, Massive news, corporate actions, SEC financials & market status."""
    sym, _ = validate_pool_symbol(db, symbol)
    return get_us_symbol_events_bundle(sym, settings=settings)


# --- 7. US AI Options Copilot ---


@router.post("/copilot/analyze", response_model=UsCopilotAnalyzeResponse)
async def post_copilot_analyze(
    body: UsCopilotAnalyzeRequest,
    request: Request,
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    enforce_copilot_quota(
        request, user, settings, db=db, agent_role="us_options_copilot", symbol=body.underlying
    )
    uid = user.user_id if user else ""
    return await run_us_copilot_analyze(db, uid, body.underlying, body.question, settings=settings)


@router.post("/copilot/strategy-draft", response_model=OptionStrategyDraft)
async def post_copilot_strategy_draft(
    body: UsCopilotDraftRequest,
    request: Request,
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> OptionStrategyDraft:
    enforce_copilot_quota(
        request, user, settings, db=db, agent_role="us_options_draft", symbol=body.underlying
    )
    uid = user.user_id if user else ""
    return await run_us_copilot_strategy_draft(
        db,
        uid,
        body.underlying,
        body.prompt,
        max_loss_usd=body.max_loss_usd,
        settings=settings,
    )
