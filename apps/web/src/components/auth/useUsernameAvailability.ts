"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { AuthFormFieldsProps } from "./AuthFormFields";

type Result = Pick<AuthFormFieldsProps, "unameStatus" | "unameHint">;
const idle: Result = { unameStatus: "idle", unameHint: "" };

export function useUsernameAvailability(username: string, enabled: boolean): Result {
  const [result, setResult] = useState<Result>(idle);
  useEffect(() => {
    const clean = username.trim();
    if (!enabled || !clean) {
      setResult(idle);
      return;
    }
    if (clean.length < 3) {
      setResult({ unameStatus: "invalid", unameHint: "用户名至少需要 3 位字符" });
      return;
    }
    setResult({ unameStatus: "checking", unameHint: "正在校验用户名可用性..." });
    let active = true;
    const timer = window.setTimeout(() => {
      api.checkUsername(clean).then((res) => {
        if (!active) return;
        setResult({
          unameStatus: !res.valid ? "invalid" : res.available ? "available" : "taken",
          unameHint: res.message,
        });
      }).catch(() => {
        if (active) setResult(idle);
      });
    }, 280);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [username, enabled]);
  return result;
}
