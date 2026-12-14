"use client";

import { useCallback, useEffect, useRef, useState, type Dispatch, type SetStateAction } from "react";
import { api } from "@/lib/api";
import { ApiError } from "@/lib/httpClient";
import { isAshareIntradayWindow } from "@/lib/klineHelpers";
import type { SectorLevelKey } from "@/lib/sectorResonanceApi";
import type { StrategyArenaPayload, StrategyArenaSelectionId } from "@/types/terminal";
import type { ScreenerWorkspaceMode } from "./ScreenerModeBar";

type Sector = { code: string; level: SectorLevelKey } | null;

export function useScreenerArena(
  selectionId: StrategyArenaSelectionId,
  drillSector: Sector,
  mode: ScreenerWorkspaceMode,
  setSelectedSyms: Dispatch<SetStateAction<string[]>>,
  day: string,
  origin: string
) {
  const [result, setResult] = useState<{ key: string; data: StrategyArenaPayload } | null>(null);
  const [arenaError, setArenaError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const reqSeqRef = useRef(0);
  const pending = useRef(new Map<string, Promise<StrategyArenaPayload>>());
  const sectorCode = drillSector?.code;
  const level = drillSector?.level;
  const enabled = mode !== "auction";
  const scope = [sectorCode, level, day, origin].join("/");
  const snapshot = result?.key === scope && enabled ? result.data : null;

  const arena =
    snapshot?.selected_strategy.strategy_id === selectionId &&
    (snapshot.sector_scope?.sector_code ?? "").toUpperCase() === (sectorCode ?? "").toUpperCase()
      ? snapshot
      : null;

  const fetchArena = useCallback(
    (opts?: { silent?: boolean; refresh?: boolean }) => {
      const seq = ++reqSeqRef.current;
      if (opts?.silent) {
        setRefreshing(true);
      } else {
        setLoading(true);
        setSelectedSyms([]);
      }
      setArenaError(null);
      // Cold starts can include historical verification. Reuse that request within this workspace.
      const key = [selectionId, scope, opts?.refresh ? "refresh" : "read"].join("/");
      const request =
        pending.current.get(key) ??
        api.strategyArena(selectionId, day || undefined, {
          refresh: opts?.refresh,
          sector_code: sectorCode,
          sector_level: level,
        });
      pending.current.set(key, request);
      request
        .then((res) => {
          if (seq !== reqSeqRef.current) return;
          if ((day || origin) && res.trade_date !== (day || origin)) {
            setArenaError(
              day
                ? "该日没有可核对的选股快照，请切换日期。"
                : "板块与选股的交易日不一致，请切到对应日期回看。"
            );
            return;
          }
          if (
            sectorCode &&
            (res.sector_scope?.unavailable ||
              res.sector_scope?.sector_code?.toUpperCase() !== sectorCode.toUpperCase())
          ) {
            setArenaError("无法取得指定板块的成分，请重试或清除板块限定。");
            return;
          }
          if (res.selected_strategy.strategy_id !== selectionId) {
            setArenaError("当前场景暂不可用，请切换其他策略。");
            return;
          }
          setSelectedSyms((current) => current.filter((sym) => res.items.some((row) => row.symbol === sym)));
          setResult({ key: scope, data: res });
        })
        .catch((error: unknown) => {
          if (seq !== reqSeqRef.current) return;
          setArenaError(
            day && error instanceof ApiError && error.status === 404
              ? day + " 没有可核对的选股快照，请选择其他交易日。"
              : "选股结果加载失败，请重试。"
          );
        })
        .finally(() => {
          if (pending.current.get(key) === request) pending.current.delete(key);
          if (seq === reqSeqRef.current) {
            setLoading(false);
            setRefreshing(false);
          }
        });
    },
    [selectionId, sectorCode, level, setSelectedSyms, day, origin, scope]
  );

  useEffect(() => {
    if (!enabled) return;
    fetchArena();
    return () => {
      reqSeqRef.current += 1;
    };
  }, [fetchArena, enabled]);

  useEffect(() => {
    if (day || mode !== "radar" || loading || refreshing) return;
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible" && isAshareIntradayWindow()) fetchArena({ silent: true });
    }, 20_000);
    return () => window.clearInterval(timer);
  }, [mode, fetchArena, loading, refreshing, day]);

  return { arena, snapshot, arenaError, loading, refreshing, fetchArena };
}
