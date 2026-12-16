"use client";

import { Component, startTransition, useEffect, type ErrorInfo, type PropsWithChildren } from "react";
import { useRouter } from "next/navigation";
import { reportClientError, shouldIgnoreClientError } from "@/lib/clientErrorTelemetry";

function describeError(value: unknown, fallback: string) {
  if (typeof value === "string") return { message: value };
  if (value && typeof value === "object") {
    const { name, message, stack } = value as Partial<Error>;
    return {
      message: name === "AbortError" ? name : typeof message === "string" && message ? message : fallback,
      stackSummary: typeof stack === "string" ? stack : undefined,
    };
  }
  return { message: fallback };
}

export function ClientErrorListeners() {
  useEffect(() => {
    function onError(event: ErrorEvent) {
      if (event.filename && shouldIgnoreClientError(event.filename)) return;
      reportClientError({ source: "window_error", ...describeError(event.error, event.message || "") });
    }
    function onRejection(event: PromiseRejectionEvent) {
      reportClientError({ source: "unhandled_rejection", ...describeError(event.reason, "异步操作失败") });
    }
    window.addEventListener("error", onError);
    window.addEventListener("unhandledrejection", onRejection);
    return () => {
      window.removeEventListener("error", onError);
      window.removeEventListener("unhandledrejection", onRejection);
    };
  }, []);
  return null;
}

function Recovery({ reset }: { reset: () => void }) {
  const router = useRouter();
  function goHome() {
    startTransition(() => {
      router.replace("/");
      reset();
    });
  }
  return (
    <div role="alert" className="grid min-h-dvh place-items-center bg-app p-4 text-ink1">
      <section className="max-w-md space-y-4 rounded-xl border border-hairline bg-panel p-6">
        <h1 className="text-lg font-semibold">页面临时遇到异常</h1>
        <p className="text-sm leading-relaxed text-ink2">
          异常摘要已自动记录，不影响您的账户与历史数据。您可以重试刷新或返回看盘首页。
        </p>
        <div className="flex flex-wrap gap-2 text-xs font-semibold">
          <button type="button" className="rounded-md bg-optic px-3 py-2 text-[var(--control-ink)]"
            onClick={() => window.location.reload()}>重新加载页面</button>
          <button type="button" className="rounded-md border border-hairline px-3 py-2 hover:bg-subtle"
            onClick={goHome}>返回看盘首页</button>
        </div>
      </section>
    </div>
  );
}

export class ClientErrorBoundary extends Component<PropsWithChildren, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  componentDidCatch(error: unknown, info: ErrorInfo) {
    const { message, stackSummary } = describeError(error, "页面渲染异常");
    reportClientError({
      source: "error_boundary", message, stackSummary: stackSummary || info.componentStack || undefined,
    });
  }

  render() {
    return this.state.failed
      ? <Recovery reset={() => this.setState({ failed: false })} />
      : this.props.children;
  }
}
