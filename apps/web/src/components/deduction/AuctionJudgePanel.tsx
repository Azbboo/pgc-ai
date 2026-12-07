"use client";

import { useCallback, useEffect, useState } from "react";
import { Compass, ExternalLink, RefreshCw, ShieldCheck } from "lucide-react";
import { api } from "@/lib/api";
import { fmtPct } from "@/lib/formatters";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type {
  AuctionAnchorItem,
  AuctionJudgeResponse,
  AuctionLiveFactorsPayload,
} from "@/types/terminal";

type FactorLevel = "strong" | "mid" | "nuke";

interface FactorConfig {
  title: string;
  hint: string;
  anchor?: AuctionAnchorItem;
  value: FactorLevel;
  onChange: (v: FactorLevel) => void;
  options: Array<{ level: FactorLevel; short: string; sub: string }>;
}

function levelButtonStyle(level: FactorLevel, active: boolean): string {
  if (!active) return "border-hairline bg-panel text-ink2 hover:border-optic/40 hover:text-ink1";
  if (level === "strong") return "border-up/60 bg-up/15 text-up font-bold";
  if (level === "mid") return "border-gold/60 bg-gold/15 text-gold font-bold";
  return "border-down/60 bg-down/15 text-down font-bold";
}

interface AuctionJudgePanelProps {
  anchors?: AuctionAnchorItem[];
}

/** 09:25 Call-Auction 3-Factor Scenario Cockpit automatically bound to real Space Dragon & Capacity Core anchors. */
export function AuctionJudgePanel({ anchors = [] }: AuctionJudgePanelProps) {
  const activeScenario = useTerminalStore((s) => s.activeScenario);
  const setActiveScenario = useTerminalStore((s) => s.setActiveScenario);
  const selectStock = useTerminalStore((s) => s.selectStock);

  const [highOpen, setHighOpen] = useState<FactorLevel>("mid");
  const [undertake, setUndertake] = useState<FactorLevel>("strong");
  const [turnover, setTurnover] = useState<FactorLevel>("mid");
  const [result, setResult] = useState<AuctionJudgeResponse | null>(null);
  const [liveMeta, setLiveMeta] = useState<AuctionLiveFactorsPayload | null>(null);
  const [syncingLive, setSyncingLive] = useState(false);

  const dragonAnchor = anchors.find((a) => a.role.includes("空间龙")) ?? anchors[0];
  const coreAnchor = anchors.find((a) => a.role.includes("中军")) ?? anchors[1];
  const dragonSym = dragonAnchor?.symbol ?? "";
  const coreSym = coreAnchor?.symbol ?? "";

  const syncLiveFactors = useCallback(async () => {
    setSyncingLive(true);
    try {
      const res = await api.auctionLiveFactors(dragonSym || null, coreSym || null);
      setLiveMeta(res);
      setHighOpen(res.high_leader_open);
      setUndertake(res.core_undertake);
      setTurnover(res.est_turnover);
      setResult(res.scenario);
      setActiveScenario(res.scenario.matched_scenario);
    } catch {
      // keep manual selection safely
    } finally {
      setSyncingLive(false);
    }
  }, [dragonSym, coreSym, setActiveScenario]);

  // Auto-bind real 09:25 auction quotes whenever anchors update
  useEffect(() => {
    void syncLiveFactors();
  }, [syncLiveFactors]);

  useEffect(() => {
    let active = true;
    api
      .auctionJudge({
        high_leader_open: highOpen,
        core_undertake: undertake,
        est_turnover: turnover,
      })
      .then((res) => {
        if (!active) return;
        setResult(res);
        setActiveScenario(res.matched_scenario);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [highOpen, undertake, turnover, setActiveScenario]);

  const factors: FactorConfig[] = [
    {
      title: "因子 1 · 最高连板标竞价开盘",
      hint: dragonAnchor
        ? `明日核心锚定：${dragonAnchor.name}（${dragonAnchor.boards}板），看它竞价有没有退潮核按钮`
        : "看连板高度标杆的竞价强弱，判断短线情绪有没有退潮核按钮",
      anchor: dragonAnchor,
      value: highOpen,
      onChange: setHighOpen,
      options: [
        { level: "strong", short: "一字 / 放量高开", sub: "> +5% 强示范" },
        { level: "mid", short: "温和平开分歧", sub: "-2% ~ +4%" },
        { level: "nuke", short: "低开核按钮", sub: "< -5% 退潮警报" },
      ],
    },
    {
      title: "因子 2 · 前排容量核心承接力度",
      hint: coreAnchor
        ? `明日核心锚定：${coreAnchor.name}（成交${coreAnchor.amount_yi.toFixed(1)}亿），看早盘有没有资金护盘抢筹`
        : "看昨日主线大成交中军早盘有没有资金主动抢筹护盘",
      anchor: coreAnchor,
      value: undertake,
      onChange: setUndertake,
      options: [
        { level: "strong", short: "主动抢筹翻红", sub: "低吸带承接强" },
        { level: "mid", short: "缩量小幅分歧", sub: "观望均线回踩" },
        { level: "nuke", short: "无承接破 5日线", sub: "资金出逃转弱" },
      ],
    },
    {
      title: "因子 3 · 09:25 预估两市全天成交额",
      hint: "有增量资金才能支撑主线全面进攻，大幅缩量只做防守",
      value: turnover,
      onChange: setTurnover,
      options: [
        { level: "strong", short: "放量 ≥ 2.0万亿", sub: "增量进攻行情" },
        { level: "mid", short: "平量 1.6~2.0万亿", sub: "存量主线轮动" },
        { level: "nuke", short: "缩量 < 1.4万亿", sub: "退潮缩量防守" },
      ],
    },
  ];

  const scenarios: Array<{ id: "base" | "bull" | "bear"; name: string; cap: string; color: string }> = [
    { id: "base", name: "剧本 A · 强分歧低吸", cap: "仓位 ≤ 50%", color: "border-gold bg-gold/15 text-gold" },
    { id: "bull", name: "剧本 B · 弱转强共振", cap: "仓位 ≤ 70%", color: "border-up bg-up/15 text-up" },
    { id: "bear", name: "剧本 C · 核按钮防守", cap: "仓位 ≤ 15%", color: "border-down bg-down/15 text-down" },
  ];

  return (
    <div className="space-y-3 text-xs">
      {/* Header + Live Auto-Fill + Live Max Position Cap */}
      <div className="flex items-center justify-between gap-2">
        <div>
          <div className="flex items-center gap-1.5 font-bold text-ink1">
            <Compass className="h-3.5 w-3.5 text-gold" />
            09:25 集合竞价三因子推演
          </div>
          <p className="mt-0.5 text-[11px] text-ink2">
            {liveMeta?.auto_detected
              ? `已自动读取实时竞价预选（预估两市 ${liveMeta.est_turnover_wan_yi.toFixed(2)}万亿），可随时手动微调`
              : "已自动绑定当日真实最高标与中军，明早对照点选即出仓位剧本"}
          </p>
        </div>
        <div className="flex shrink-0 items-center gap-1.5">
          <button
            type="button"
            disabled={syncingLive}
            onClick={() => void syncLiveFactors()}
            title="重新读取 09:25 最高标与中军真实竞价数据并自动匹配剧本"
            className="inline-flex items-center gap-1 rounded-md border border-optic/40 bg-optic/10 px-2 py-1 text-[10px] font-semibold text-optic hover:bg-optic hover:text-slate-950 disabled:opacity-40"
          >
            <RefreshCw className={`h-3 w-3 ${syncingLive ? "animate-spin" : ""}`} />
            读竞价
          </button>
          {result && (
            <span className="font-mono-num shrink-0 rounded-md border border-gold/40 bg-gold/10 px-2 py-1 text-[11px] font-bold text-gold">
              仓位 ≤ {result.max_position_pct}%
            </span>
          )}
        </div>
      </div>

      {/* Live Anchor Auction Telemetry Strip */}
      {liveMeta && (liveMeta.dragon_auc || liveMeta.core_auc) && (
        <div className="flex flex-wrap items-center gap-2 rounded-md border border-hairline bg-panel/80 px-2.5 py-1.5 text-[10.5px]">
          {liveMeta.dragon_auc && (
            <span className="font-mono-num text-ink2">
              空间龙 <b className="text-ink1">{liveMeta.dragon_auc.name}</b>{" "}
              <b className={liveMeta.dragon_auc.aucPct >= 0 ? "text-up" : "text-down"}>
                {fmtPct(liveMeta.dragon_auc.aucPct)}
              </b>
              {liveMeta.dragon_auc.aucStrength != null && (
                <span className="ml-1 rounded bg-subtle px-1 text-[9.5px] text-gold">
                  竞{liveMeta.dragon_auc.aucStrength}
                </span>
              )}
            </span>
          )}
          {liveMeta.core_auc && (
            <span className="font-mono-num text-ink2">
              中军 <b className="text-ink1">{liveMeta.core_auc.name}</b>{" "}
              <b className={liveMeta.core_auc.aucPct >= 0 ? "text-up" : "text-down"}>
                {fmtPct(liveMeta.core_auc.aucPct)}
              </b>
              {liveMeta.core_auc.aucStrength != null && (
                <span className="ml-1 rounded bg-subtle px-1 text-[9.5px] text-gold">
                  竞{liveMeta.core_auc.aucStrength}
                </span>
              )}
            </span>
          )}
        </div>
      )}

      {/* 3-Factor Clickable Segmented Controls Bound to Real Anchors */}
      <div className="space-y-2.5">
        {factors.map((f) => (
          <div key={f.title} className="panel-card p-2.5">
            <div className="flex items-center justify-between gap-2">
              <div className="text-[11px] font-semibold text-ink1">{f.title}</div>
              {f.anchor && (
                <button
                  type="button"
                  onClick={() => selectStock(f.anchor!.symbol, true)}
                  className="inline-flex shrink-0 items-center gap-1 rounded border border-optic/40 bg-optic/10 px-1.5 py-0.5 text-[10px] font-semibold text-optic hover:bg-optic hover:text-slate-950"
                >
                  <span>{f.anchor.name}</span>
                  <span className="font-mono-num">
                    {f.anchor.boards > 0 ? `${f.anchor.boards}板` : fmtPct(f.anchor.pct_chg)}
                  </span>
                  <ExternalLink className="h-2.5 w-2.5" />
                </button>
              )}
            </div>
            <div className="mt-0.5 text-[10px] text-ink2">{f.hint}</div>
            <div className="mt-2 grid grid-cols-3 gap-1.5">
              {f.options.map((opt) => {
                const active = f.value === opt.level;
                return (
                  <button
                    key={opt.level}
                    type="button"
                    onClick={() => f.onChange(opt.level)}
                    className={`rounded-md border px-2 py-1.5 text-left transition-all ${levelButtonStyle(
                      opt.level,
                      active
                    )}`}
                  >
                    <div className="truncate text-[11px]">{opt.short}</div>
                    <div className="mt-0.5 truncate text-[9.5px] opacity-80">{opt.sub}</div>
                  </button>
                );
              })}
            </div>
          </div>
        ))}
      </div>

      {/* Matched Scenario Cards */}
      <div className="grid grid-cols-3 gap-1.5">
        {scenarios.map((sc) => {
          const matched = activeScenario === sc.id;
          return (
            <div
              key={sc.id}
              className={`rounded-lg border p-2 text-center transition-all ${
                matched ? sc.color : "border-hairline bg-panel/60 text-ink2 opacity-50"
              }`}
            >
              <div className="text-[11px] font-bold">{sc.name}</div>
              <div className="font-mono-num mt-0.5 text-[10px]">{sc.cap}</div>
            </div>
          );
        })}
      </div>

      {/* Execution Directive & Checklist */}
      {result && (
        <div className="panel-card p-3">
          <div className="font-bold text-ink1">{result.scenario_title}</div>
          <p className="mt-1 leading-relaxed text-[11px] text-ink2">{result.directive}</p>
          <ul className="mt-2.5 space-y-1.5 border-t border-hairline pt-2">
            {result.action_checklist.map((item, i) => (
              <li key={i} className="flex items-start gap-1.5 text-[11px] text-ink1">
                <ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0 text-optic" />
                <span>{item}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
