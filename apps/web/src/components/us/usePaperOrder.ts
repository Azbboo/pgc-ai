"use client";

import { useEffect, useRef, useState } from "react";
import { useAuthRedirect } from "@/hooks/useAuthRedirect";
import { ApiError } from "@/lib/httpClient";
import { usApi } from "@/lib/usApi";
import type { EditableLabLeg } from "@/lib/usLabHelpers";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { usToday } from "./usSession";
import { positionPayload, validateCombination } from "./usLedgerEvidence";

function submissionId() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), (byte) =>
    byte.toString(16).padStart(2, "0")
  ).join("");
}

export function usePaperOrder(symbol: string, name: string, legs: EditableLabLeg[], blocked: string | null) {
  const token = useAuthStore((s) => s.accessToken);
  const hidden = useTerminalStore((s) => s.privacyMode);
  const toast = useTerminalStore((s) => s.pushToast);
  const redirect = useAuthRedirect();
  const [refresh, setRefresh] = useState(0);
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [issue, setIssue] = useState("");
  const waiting = useRef(false);
  const receipt = useRef<string | null>(null);

  useEffect(() => {
    if (hidden || blocked || !token) setConfirming(false);
  }, [hidden, blocked, token]);

  async function record(reason?: string) {
    if (waiting.current || token !== useAuthStore.getState().accessToken) return;
    if (hidden) return toast({ title: "请先关闭隐私模式，再核对模拟开仓", tone: "info" });
    if (!token) return redirect("登录后可将推演策略记入模拟账本");
    const error = blocked || validateCombination(legs, symbol, usToday());
    if (error) return toast({ title: error, tone: "warn" });
    if (reason === undefined) {
      setIssue("");
      setConfirming(true);
      return;
    }
    if (!confirming) return;
    // Keep this key if the response is lost. An edited retry conflicts with the first accepted payload.
    const id = (receipt.current ??= submissionId());
    waiting.current = true;
    setBusy(true);
    setIssue("");
    try {
      await usApi.createPosition(token, {
        ...positionPayload(symbol, "lab-" + id, name, legs, reason),
        request_id: id,
      });
      receipt.current = null;
      setConfirming(false);
      if (token !== useAuthStore.getState().accessToken) return;
      setRefresh((n) => n + 1);
      toast({ title: "已记入模拟账本（" + legs.length + " 条合约腿）", tone: "success" });
    } catch (e) {
      if (token !== useAuthStore.getState().accessToken) return;
      if (e instanceof ApiError && e.status === 401) {
        useAuthStore.getState().clearAuth();
        return redirect("登录状态已过期，请重新登录");
      }
      if (e instanceof ApiError && e.status >= 400 && e.status < 500) {
        if (e.status === 409) {
          receipt.current = null;
          setConfirming(false);
          setRefresh((n) => n + 1);
          toast({ title: e.message, tone: "warn" });
        } else setIssue(e.message);
      } else {
        setRefresh((n) => n + 1);
        setIssue("尚未收到开仓确认。可保留原内容重试同一笔，或返回账本核对。");
      }
    } finally {
      waiting.current = false;
      setBusy(false);
    }
  }

  return {
    confirming: confirming && !hidden && !blocked,
    busy,
    refresh,
    issue,
    record,
    dismiss: () => {
      if (!waiting.current) setConfirming(false);
    },
  };
}
