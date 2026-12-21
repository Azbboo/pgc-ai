"use client";

import { useRouter } from "next/navigation";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { useResearchBridge } from "@/stores/researchBridge";
import { MemoryDesk } from "./Memory";
import { Methods } from "./Methods";
import { Materials } from "./Materials";
import type { Material, Method } from "./client";

export type PrivateArea = "library" | "memory" | "methods";
export function PersonalSpace({ area }: { area: PrivateArea }) {
  const router = useRouter();
  const gate = useGuestAuthGate();
  const user = useAuthStore((s) => s.authUser?.user_id);
  const input = useResearchBridge((s) => s.import);
  const hidden = useTerminalStore((s) => s.hideResearch || s.hideSymbols);
  if (hidden) return null;
  if (!user)
    return (
      <div className="grid min-h-72 place-items-center rounded-subtle bg-panel text-xs">
        <button className="desk-button !text-optic" onClick={() => gate("登录后查看个人资料与授权")}>
          登录后查看个人资料与授权
        </button>
      </div>
    );
  const start = (doc?: Material, method?: Method) => {
    const data = useResearchBridge.getState();
    const active = doc?.symbol || useTerminalStore.getState().activeSymbol;
    if (doc && !data.sources.some((m) => m.key === doc.key) && data.sources.length >= 6) {
      return useTerminalStore
        .getState()
        .pushToast({ tone: "warn", title: "一次最多引用六份，请先移除不需要的来源" });
    }
    if (!data.scope)
      data.prepare({
        symbols: [active],
        focus: active,
        question: "",
        source: method ? "个人方法" : "个人资料库",
        locked: true,
        returnTo: "/agent?mode=" + area,
      });
    if (doc) data.cite(doc);
    if (method) data.study(method);
    router.push("/agent?mode=study");
  };
  if (area === "memory") return <MemoryDesk key={user} owner={user} />;
  if (area === "methods")
    return (
      <Methods
        key={user}
        owner={user}
        onLibrary={() => router.push("/agent?mode=library")}
        onUse={(item) => start(undefined, item)}
      />
    );
  return (
    <Materials
      owner={user}
      key={user}
      initial={input}
      onMethods={() => router.push("/agent?mode=methods")}
      onUse={(item) => start(item)}
    />
  );
}
