"use client";

import { useEffect, useState } from "react";
import type { Policy, Settings } from "./memberAlerts";
import css from "@/components/trade/TradeDesk.module.css";

function devicePermission() {
  return typeof Notification === "undefined" ? "unsupported" : Notification.permission;
}

export function AlertPreferences({
  policy,
  save,
  close,
  busy,
}: {
  policy: Policy;
  save: (settings: Settings) => void;
  close: () => void;
  busy: boolean;
}) {
  const [form, setForm] = useState(policy.settings);
  const [permission, setPermission] = useState(devicePermission);
  const [waiting, setWaiting] = useState(false);
  const [message, setMessage] = useState("");
  useEffect(() => {
    function refresh() {
      const next = devicePermission();
      setPermission(next);
      if (next === "granted") setMessage("");
    }
    window.addEventListener("focus", refresh);
    return () => window.removeEventListener("focus", refresh);
  }, []);
  const patch = (p: Partial<Settings>) => setForm((current) => ({ ...current, ...p }));
  const badWindow =
    !!form.quiet_start !== !!form.quiet_end || (!!form.quiet_start && form.quiet_start === form.quiet_end);
  const invalid = [form.single_limit, form.industry_limit].some(
    (n) => n != null && (!Number.isInteger(n) || n < 1 || n > 100)
  );
  async function desktop(on: boolean) {
    setMessage("");
    if (!on) return patch({ desktop: false });
    if (waiting) return;
    setWaiting(true);
    try {
      const current = devicePermission();
      const next = current === "default" ? await Notification.requestPermission() : current;
      setPermission(next);
      if (next === "granted") patch({ desktop: true });
      else if (next === "denied")
        setMessage("通知已被拦截，可在浏览器的网站设置中重新允许。提醒仍保存在消息中心。");
      else if (next === "unsupported") setMessage("此设备暂不支持系统通知，请在消息中心核对提醒。");
      else setMessage("未授权系统通知，提醒仍保存在消息中心。");
    } catch {
      setMessage("无法获取通知许可，请在消息中心核对提醒。");
    } finally {
      setWaiting(false);
    }
  }
  const ashare = policy.market === "CN_A";
  return (
    <fieldset disabled={busy || waiting} className="space-y-3 rounded-xl bg-subtle p-3 text-xs leading-5">
      <div className="grid grid-cols-[3fr_2fr] gap-2">
        <label className={css.field}>
          主动提示范围
          <select
            value={form.intensity}
            onChange={(e) => patch({ intensity: e.target.value as Settings["intensity"] })}
          >
            <option value="risk">仅个人风险</option>
            <option value="priority">风险与已确认计划</option>
            <option value="inbox">只收进消息中心</option>
          </select>
        </label>
        <label className={css.field}>
          重复合并时长
          <select
            value={form.cooldown}
            onChange={(e) => patch({ cooldown: Number(e.target.value) as Settings["cooldown"] })}
          >
            {[5, 15, 30, 60].map((n) => (
              <option value={n} key={n}>
                {n} 分钟
              </option>
            ))}
          </select>
        </label>
      </div>
      <div className="flex items-center gap-5">
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={form.sound}
            disabled={form.intensity === "inbox"}
            onChange={(e) => patch({ sound: e.target.checked })}
          />
          声音
        </label>
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={form.desktop}
            disabled={!form.desktop && form.intensity === "inbox"}
            onChange={(e) => void desktop(e.target.checked)}
          />
          系统通知
        </label>
      </div>
      {waiting && (
        <p role="status" className="text-ink2">
          正在等候系统授权…
        </p>
      )}
      {form.desktop && !waiting && permission !== "granted" && !message && (
        <div className="text-gold">
          {permission === "default" ? (
            <>
              已同步通知偏好，本设备还没有授权。
              <button type="button" className="desk-button !text-optic" onClick={() => void desktop(true)}>
                授权此设备
              </button>
            </>
          ) : permission === "denied" ? (
            "此设备已拦截系统通知，可在浏览器的网站设置中重新允许。"
          ) : (
            "此设备仅支持站内消息。"
          )}
        </div>
      )}
      {message && (
        <p role="status" className="text-gold">
          {message}
        </p>
      )}
      <p className="text-ink2">
        页面保持连接时才会主动提示。系统通知仅在页面位于后台且浏览器允许时显示，不含标的和价格。
      </p>
      <div className="grid grid-cols-2 gap-2">
        <label className={css.field}>
          每日免打扰 · 北京
          <input
            type="time"
            className="font-mono-num"
            value={form.quiet_start ?? ""}
            onChange={(e) => patch({ quiet_start: e.target.value || null })}
          />
        </label>
        <label className={css.field}>
          恢复时间 · 北京
          <input
            type="time"
            className="font-mono-num"
            value={form.quiet_end ?? ""}
            onChange={(e) => patch({ quiet_end: e.target.value || null })}
          />
        </label>
      </div>
      <p className="text-ink2">
        可跨午夜，两项留空可关闭。
        {form.quiet_start && (
          <button className="text-optic" onClick={() => patch({ quiet_start: null, quiet_end: null })}>
            清空时段
          </button>
        )}
      </p>
      {badWindow && <p className="text-gold">请完整填写两个不同的时间。</p>}
      {!ashare && (
        <label className="flex items-start gap-2">
          <input
            className="mt-1"
            type="checkbox"
            checked={form.delayed_watch ?? false}
            onChange={(e) => patch({ delayed_watch: e.target.checked })}
          />
          允许延迟行情参与观察，仅收进摘要，标注发生和接收时间
        </label>
      )}
      {ashare && (
        <>
          <div className="grid grid-cols-2 gap-2">
            {(["single_limit", "industry_limit"] as const).map((k) => (
              <label className={css.field} key={k}>
                {k === "single_limit" ? "单股" : "行业"}成本占比上限
                <input
                  type="number"
                  min="1"
                  max="100"
                  step="1"
                  placeholder="未设定（%）"
                  value={form[k] ?? ""}
                  onChange={(e) => patch({ [k]: e.target.value === "" ? null : Number(e.target.value) })}
                />
              </label>
            ))}
          </div>
          <p className="text-ink2">
            以真实记录的持仓成本为分母，1 至 100 的整数百分比。仅在主动记账或核对时检查。
          </p>
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={form.check_thesis}
              onChange={(e) => patch({ check_thesis: e.target.checked })}
            />
            已标记失效的持仓依据
          </label>
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={form.check_unplanned}
              onChange={(e) => patch({ check_unplanned: e.target.checked })}
            />
            本人复盘标记的计划外决定
          </label>
          <label className={css.field}>
            主动发现展示数量
            <select
              value={form.discoveries}
              onChange={(e) => patch({ discoveries: Number(e.target.value) as Settings["discoveries"] })}
            >
              {[0, 3, 5, 10].map((n) => (
                <option value={n} key={n}>
                  {n ? n + " 条" : "收起"}
                </option>
              ))}
            </select>
          </label>
        </>
      )}
      {invalid && <p className="text-gold">请填写 1 至 100 的整数百分比，或留空。</p>}
      <div className="flex gap-2">
        <button className={css.secondary} onClick={close}>
          取消
        </button>
        <button disabled={invalid || badWindow || busy} className={css.primary} onClick={() => save(form)}>
          保存提醒偏好
        </button>
      </div>
    </fieldset>
  );
}
