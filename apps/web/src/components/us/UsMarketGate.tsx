"use client";

import { ArrowLeft, Globe2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { useTerminalStore } from "@/stores/useTerminalStore";

export function UsMarketGate() {
  const router = useRouter();
  const setMarketMode = useTerminalStore((s) => s.setMarketMode);
  return (
    <main className="grid min-h-dvh place-items-center bg-app p-5 text-ink1">
      <section className="panel-card w-full max-w-md px-6 py-9 text-center sm:px-10" aria-labelledby="us-gate">
        <span className="mx-auto grid h-12 w-12 place-items-center rounded-full bg-subtle text-ink2">
          <Globe2 size={25} aria-hidden />
        </span>
        <h1 id="us-gate" className="mt-5 text-lg font-bold sm:text-xl">美股与期权工作台灰度准备中</h1>
        <p className="mt-3 text-sm leading-6 text-ink2">
          当前内测阶段聚焦 A 股盘中看盘与复盘体验，美股实时行情配置完成后将统一开放。
        </p>
        <button
          type="button"
          className="mt-7 inline-flex h-11 items-center gap-2 rounded-subtle bg-optic px-5 text-sm font-semibold text-[var(--control-ink)]"
          onClick={() => {
            setMarketMode("CN_A");
            router.replace("/");
          }}
        >
          <ArrowLeft size={16} aria-hidden />
          返回 A 股看盘台
        </button>
      </section>
    </main>
  );
}
