"use client";

import { composing } from "@/lib/composition";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import type { ApiStudyPlan } from "@pgc-ai/api-contract";
import { X } from "lucide-react";
import { api } from "@/lib/api";
import { request } from "@/lib/httpClient";
import type { ApiResults } from "@pgc-ai/api-contract";
import { useDirectory } from "./useDirectory";
import { beijingInstant, beijing, accessLabel, filingRequest } from "./links";
import css from "./StockResearch.module.css";

type Kind = ApiStudyPlan["kind"];
export type Draft = { us: string; cn: string; kind: Kind; filing: string };
export const directions = { higher: "偏强", lower: "偏弱", unknown: "方向待核" };
const choices = { filing: "公开财报", event: "已发生事件", plan: "待公布计划" };

function SymbolPicker({
  domestic = false,
  code,
  pick,
}: {
  domestic?: boolean;
  code: string;
  pick: (v: string) => void;
}) {
  const [term, setTerm] = useState("");
  const query = term.trim().slice(0, 60);
  const labels = domestic ? "关联 A 股" : "美股标的";
  const companies = useDirectory(query, 0, 5, !domestic && !code && !!query);
  const cn = useQuery({
    queryKey: ["market", "study", query],
    queryFn: () => api.marketSearch(query, 5),
    enabled: domestic && !code && !!query,
    staleTime: 60_000,
    retry: false,
  });
  const results = domestic
    ? cn.data?.map((row) => ({ id: row.symbol, desc: row.name }))
    : companies.data?.rows.map((item) => ({
        id: item.symbol,
        desc: (item.name_cn || item.name) + " · " + accessLabel[item.access],
      }));
  return (
    <div className="min-w-0 flex-1 space-y-1">
      <p className="text-ink2">
        {labels} {domestic && "· 可选"}
      </p>
      {code ? (
        <button
          type="button"
          className={css.field + " flex items-center justify-between gap-1 font-mono-num"}
          onClick={() => pick("")}
        >
          {code}
          <X size={14} />
        </button>
      ) : (
        <>
          <input
            className={css.field}
            aria-label={labels}
            value={term}
            maxLength={60}
            placeholder={domestic ? "代码、简称、首字母" : "代码、公司名"}
            onChange={(e) => setTerm(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !composing(e.nativeEvent)) {
                e.preventDefault();
                if (results?.length === 1) {
                  pick(results[0].id);
                  setTerm("");
                }
              }
            }}
          />
          {query && (
            <div className="space-y-1">
              {results?.map((row) => (
                <button
                  type="button"
                  key={row.id}
                  className={css.pick}
                  onClick={() => {
                    pick(row.id);
                    setTerm("");
                  }}
                >
                  <b className="font-mono-num">{row.id}</b>
                  <span className="min-w-0 truncate">{row.desc}</span>
                </button>
              ))}
              {results?.length === 0 && <p>没有匹配项</p>}
              {(domestic ? cn.isError : companies.isError) && (
                <p className="text-gold">未能查到目录，请重试。</p>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}

function id() {
  return [...crypto.getRandomValues(new Uint8Array(16))].map((n) => n.toString(16).padStart(2, "0")).join("");
}

export function StudyComposer({
  draft,
  send,
  cancel,
  pending,
}: {
  draft: Draft;
  send: (v: ApiStudyPlan) => void;
  cancel: () => void;
  pending: boolean;
}) {
  const [us, setUs] = useState(draft.us);
  const [cn, setCn] = useState(draft.cn);
  const [kind, setKind] = useState<Kind>(draft.kind);
  const [direction, setDirection] = useState<ApiStudyPlan["direction"]>("unknown");
  const [caption, setCaption] = useState("");
  const [local, setLocal] = useState("");
  const [url, setUrl] = useState("");
  const [risk, setRisk] = useState("");
  const [path, setPath] = useState("");
  const [thesis, setThesis] = useState("");
  const [error, setError] = useState("");
  const [study_id] = useState(id);
  const filing = kind === "filing";
  const reports = useQuery({
    queryKey: ["us", "financials", us, "", draft.filing],
    retry: false,
    enabled: filing && !!us,
    staleTime: 60_000,
    queryFn: ({ signal }) => request<ApiResults>(filingRequest(us, "", draft.filing), { signal }),
  });
  const source = reports.data?.releases.find((r) => r.release.accession === draft.filing);
  return (
    <form
      className="space-y-4"
      onSubmit={(e) => {
        e.preventDefault();
        if (pending) return;
        const at = beijingInstant(local);
        if (!us) {
          setError("请先从目录选择标的");
          return;
        }
        if (filing && !source) {
          setError("暂未找到对应财报，请回到原文重试");
          return;
        }
        if (
          !filing &&
          (!at || (kind === "plan" ? Date.parse(at) <= Date.now() : Date.parse(at) > Date.now()))
        ) {
          setError(kind === "plan" ? "预计时间须晚于当前时刻" : "事件时间不能晚于当前时刻");
          return;
        }
        if (!filing && url && !/^https:\/\/[^?\s@#]+(#page=\d+)?$/.test(url.trim())) {
          setError("仅支持不含登录信息与查询参数的公开加密网址");
          return;
        }
        if (!thesis.trim() || !risk.trim() || (!filing && !caption.trim())) {
          setError("请写下判断和失效条件");
          return;
        }
        setError("");
        send({
          action: "record",
          study_id,
          revision: 0,
          us,
          cn,
          direction,
          kind,
          thesis,
          risk,
          propagation: cn ? path : "",
          ...(filing ? { accession: draft.filing } : { caption, at, url }),
        });
      }}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex min-w-0 flex-wrap gap-1">
          {(Object.keys(choices) as Kind[])
            .filter((k) => k !== "filing" || (draft.filing && us === draft.us))
            .map((k) => (
              <button
                type="button"
                key={k}
                className={css.quiet}
                aria-pressed={k === kind}
                onClick={() => {
                  setKind(k);
                  setError("");
                }}
              >
                {choices[k]}
              </button>
            ))}
        </div>
        <button type="button" className={css.quiet} onClick={cancel} aria-label="取消新记录">
          <X size={16} />
        </button>
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        {filing ? (
          <div>
            <p className="text-ink2">美股标的</p>
            <b className="font-mono-num text-base">{us}</b>
          </div>
        ) : (
          <SymbolPicker code={us} pick={setUs} />
        )}
        <SymbolPicker code={cn} pick={setCn} domestic />
      </div>
      {filing ? (
        <div className={css.soft}>
          {source ? (
            <>
              <b>
                {source.release.fiscal_year} 财年第{source.release.quarter}季
              </b>
              <p className="font-mono-num">北京时间 {beijing(source.release.accepted_et)} 受理</p>
              <a className="text-optic" href={source.source_url} target="_blank" rel="noreferrer">
                核对原文 ↗
              </a>
            </>
          ) : reports.isPending ? (
            "正在读取财报…"
          ) : (
            "当前无法核对这份披露。"
          )}
        </div>
      ) : (
        <>
          <label className="block">
            事件名称
            <input
              required
              className={css.field}
              maxLength={120}
              placeholder="公司财报、行业消息或宏观事件"
              value={caption}
              onChange={(e) => setCaption(e.target.value)}
            />
          </label>
          <label className="block">
            {kind === "event" ? "公开时间" : "预计公布时间"} · 北京时间
            <input
              type="datetime-local"
              required
              className={css.field + " font-mono-num"}
              value={local}
              onChange={(e) => setLocal(e.target.value)}
            />
          </label>
          <label className="block">
            公开资料地址{kind === "plan" ? " · 可选" : ""}
            <input
              className={css.field}
              maxLength={500}
              type="url"
              placeholder="https://"
              required={kind === "event"}
              value={url}
              onChange={(e) => setUrl(e.target.value)}
            />
          </label>
        </>
      )}
      {cn && (
        <label className="block">
          我推测的传导路径
          <input
            className={css.field}
            maxLength={220}
            value={path}
            onChange={(e) => setPath(e.target.value)}
            placeholder="没有公开关联时必填。如设备需求影响光模块出货"
          />
        </label>
      )}
      <div className="flex flex-wrap items-center gap-1">
        <span className="mr-2 font-mono-num">{cn || us}</span>
        {(Object.keys(directions) as (keyof typeof directions)[]).map((k) => (
          <button
            key={k}
            type="button"
            className={css.quiet}
            aria-pressed={k === direction}
            onClick={() => setDirection(k)}
          >
            {directions[k]}
          </button>
        ))}
      </div>
      <label className="block">
        原始判断
        <textarea
          className={css.field}
          rows={3}
          placeholder="我预计什么会发生，收盘后看哪项证据？"
          required
          maxLength={1000}
          value={thesis}
          onChange={(e) => setThesis(e.target.value)}
        />
      </label>
      <label className="block">
        失效条件
        <textarea
          className={css.field}
          rows={2}
          placeholder="什么结果会让我改变判断？"
          required
          maxLength={500}
          value={risk}
          onChange={(e) => setRisk(e.target.value)}
        />
      </label>
      <p className={css.caption}>
        原判断以保存时刻为准，只能追加核验。
        {cn ? "取事件后首次尚未开始竞价的交易日。" : "以美东事件前后收盘对照。"}
        {kind === "plan" && "按预计时间留档，后续实际披露另行核对。"}
      </p>
      {error && (
        <p role="alert" className="text-gold">
          {error}
        </p>
      )}
      <button disabled={pending} className={css.action}>
        保存原判断
      </button>
    </form>
  );
}
