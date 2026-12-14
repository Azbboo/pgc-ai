"use client";

import { useEffect, useState } from "react";
import { create } from "zustand";
import { Download } from "lucide-react";
import { bindNotificationWindow, openAlertWindow } from "@/components/alerts/notificationWindow";

type InstallEvent = Event & {
  prompt: () => Promise<void>;
  userChoice: Promise<{ outcome: "accepted" | "dismissed" }>;
};
const useInstall = create<{ event: InstallEvent | null; installed: boolean }>(() => ({
  event: null,
  installed: false,
}));

export function WorkspaceInstall() {
  useEffect(() => {
    const capture = (e: Event) => {
      e.preventDefault();
      useInstall.setState({ event: e as InstallEvent });
    };
    const installed = () => useInstall.setState({ installed: true, event: null });
    if (
      window.matchMedia("(display-mode: standalone)").matches ||
      (navigator as Navigator & { standalone?: boolean }).standalone
    )
      installed();
    window.addEventListener("beforeinstallprompt", capture);
    window.addEventListener("appinstalled", installed);
    const container = navigator.serviceWorker;
    if (container && window.isSecureContext && process.env.NODE_ENV === "production") {
      void container
        .register("/workspace-sw.js", { scope: "/", updateViaCache: "none" })
        .catch(() => undefined);
    }
    const unbind = bindNotificationWindow();
    const receive = (e: MessageEvent) => {
      if (e.origin !== window.location.origin || !e.source || e.source !== container?.controller) return;
      if (e.data?.kind === "open-inbox") openAlertWindow(e.data.ticket);
    };
    container?.addEventListener("message", receive);
    return () => {
      window.removeEventListener("beforeinstallprompt", capture);
      window.removeEventListener("appinstalled", installed);
      container?.removeEventListener("message", receive);
      unbind();
    };
  }, []);
  return null;
}

export function InstallControl() {
  const { event, installed } = useInstall();
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  async function install() {
    if (!event || busy) return;
    setBusy(true);
    try {
      await event.prompt();
      const choice = await event.userChoice;
      setMessage(choice.outcome === "accepted" ? "已交给系统安装。" : "已取消，仍可在浏览器中使用。");
    } catch {
      setMessage("可从浏览器的分享或更多菜单中添加到主屏幕。");
    } finally {
      setBusy(false);
      useInstall.setState({ event: null });
    }
  }
  return (
    <div className="space-y-2 text-xs leading-5 text-ink2">
      <div className="flex items-center gap-2 text-ink1">
        <Download size={15} />
        <strong>{installed ? "正在独立窗口中使用" : "添加到主屏幕"}</strong>
        {!installed && event && (
          <button className="desk-button ml-auto" disabled={busy} onClick={() => void install()}>
            安装工作台
          </button>
        )}
      </div>
      {!installed && !event && (
        <p>{message || "在支持安装的浏览器中，打开分享或更多菜单，选择「添加到主屏幕」或「安装」。"}</p>
      )}
      <p>行情与个人记录需联网。到「消息中心 → 偏好」授权系统通知，页面或独立窗口保持连接时生效。</p>
    </div>
  );
}
