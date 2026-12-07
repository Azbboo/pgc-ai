"use client";

import * as Dialog from "@radix-ui/react-dialog";
import { Eye, Keyboard, Layers, Moon, Palette, Settings, Sparkles, Sun, X } from "lucide-react";
import { useTerminalStore } from "@/stores/useTerminalStore";

export function SettingsModal() {
  const open = useTerminalStore((s) => s.settingsModalOpen);
  const setOpen = useTerminalStore((s) => s.setSettingsModalOpen);
  const colorScheme = useTerminalStore((s) => s.colorScheme);
  const setColorScheme = useTerminalStore((s) => s.setColorScheme);
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const setOpticTheme = useTerminalStore((s) => s.setOpticTheme);
  const visualStyle = useTerminalStore((s) => s.visualStyle);
  const setVisualStyle = useTerminalStore((s) => s.setVisualStyle);
  const showKlineMarkers = useTerminalStore((s) => s.showKlineMarkers);
  const toggleKlineMarkers = useTerminalStore((s) => s.toggleKlineMarkers);
  const setShortcutsHelpOpen = useTerminalStore((s) => s.setShortcutsHelpOpen);
  const pushToast = useTerminalStore((s) => s.pushToast);

  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-black/65 backdrop-blur-sm" />
        <Dialog.Content className="fixed left-1/2 top-14 z-50 max-h-[calc(100vh-5rem)] w-[92vw] max-w-xl -translate-x-1/2 overflow-y-auto rounded-xl border border-hairline bg-panel p-5 shadow-2xl outline-none">
          <div className="flex items-center justify-between border-b border-hairline pb-3">
            <Dialog.Title className="flex items-center gap-2 text-sm font-bold text-ink1">
              <Settings className="h-4 w-4 text-optic" />
              看盘偏好设置
            </Dialog.Title>
            <Dialog.Close
              aria-label="关闭设置弹窗"
              className="rounded p-1 text-ink2 transition-colors hover:bg-subtle hover:text-ink1"
            >
              <X className="h-4 w-4" />
            </Dialog.Close>
          </div>

          <div className="mt-4 space-y-3.5 text-xs">
            {/* Global Color Scheme Preference */}
            <div className="subtle-card space-y-2 p-3">
              <div className="flex items-center justify-between">
                <span className="flex items-center gap-1.5 font-semibold text-ink1">
                  <Palette className="h-3.5 w-3.5 text-optic" />
                  涨跌配色方案
                </span>
                <span className="text-[11px] text-ink2">全站行情与图表实时生效</span>
              </div>
              <div className="grid grid-cols-2 gap-2">
                <button
                  type="button"
                  onClick={() => {
                    setColorScheme("red-up");
                    pushToast({ title: "已切换配色：红涨绿跌", tone: "info" });
                  }}
                  className={`flex items-center justify-center gap-1.5 rounded-md border py-2 font-medium transition-colors ${
                    colorScheme === "red-up"
                      ? "border-optic bg-optic/15 font-semibold text-ink1"
                      : "border-hairline bg-panel text-ink2 hover:text-ink1"
                  }`}
                >
                  <span className="inline-block h-2 w-2 rounded-full bg-[#f23645]" />
                  <span className="inline-block h-2 w-2 rounded-full bg-[#089981]" />
                  红涨绿跌（默认）
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setColorScheme("green-up");
                    pushToast({ title: "已切换配色：绿涨红跌", tone: "info" });
                  }}
                  className={`flex items-center justify-center gap-1.5 rounded-md border py-2 font-medium transition-colors ${
                    colorScheme === "green-up"
                      ? "border-optic bg-optic/15 font-semibold text-ink1"
                      : "border-hairline bg-panel text-ink2 hover:text-ink1"
                  }`}
                >
                  <span className="inline-block h-2 w-2 rounded-full bg-[#089981]" />
                  <span className="inline-block h-2 w-2 rounded-full bg-[#f23645]" />
                  绿涨红跌（美股习惯）
                </button>
              </div>
            </div>

            {/* Optic Theme (Dark / Light) */}
            <div className="subtle-card space-y-2 p-3">
              <div className="flex items-center justify-between">
                <span className="flex items-center gap-1.5 font-semibold text-ink1">
                  <Moon className="h-3.5 w-3.5 text-gold" />
                  界面明暗主题
                </span>
                <span className="text-[11px] text-ink2">适配夜盘专注与日间强光环境</span>
              </div>
              <div className="grid grid-cols-2 gap-2">
                <button
                  type="button"
                  onClick={() => setOpticTheme("midnight")}
                  className={`flex items-center justify-center gap-1.5 rounded-md border py-2 font-medium transition-colors ${
                    opticTheme === "midnight"
                      ? "border-optic bg-optic/15 font-semibold text-ink1"
                      : "border-hairline bg-panel text-ink2 hover:text-ink1"
                  }`}
                >
                  <Moon className="h-3.5 w-3.5" />
                  深色夜盘
                </button>
                <button
                  type="button"
                  onClick={() => setOpticTheme("daylight")}
                  className={`flex items-center justify-center gap-1.5 rounded-md border py-2 font-medium transition-colors ${
                    opticTheme === "daylight"
                      ? "border-optic bg-optic/15 font-semibold text-ink1"
                      : "border-hairline bg-panel text-ink2 hover:text-ink1"
                  }`}
                >
                  <Sun className="h-3.5 w-3.5" />
                  浅色日间
                </button>
              </div>
            </div>

            {/* Visual Style */}
            <div className="subtle-card space-y-2 p-3">
              <div className="flex items-center justify-between">
                <span className="flex items-center gap-1.5 font-semibold text-ink1">
                  <Sparkles className="h-3.5 w-3.5 text-optic" />
                  视觉皮肤风格
                </span>
                <span className="text-[11px] text-ink2">双套盘面质感即时切换</span>
              </div>
              <div className="grid grid-cols-2 gap-2">
                <button
                  type="button"
                  onClick={() => setVisualStyle("precision")}
                  className={`flex items-center justify-center gap-1.5 rounded-md border py-2 font-medium transition-colors ${
                    visualStyle === "precision"
                      ? "border-gold bg-gold/15 font-semibold text-ink1"
                      : "border-hairline bg-panel text-ink2 hover:text-ink1"
                  }`}
                >
                  <Sparkles className="h-3.5 w-3.5 text-gold" />
                  光学暗房
                </button>
                <button
                  type="button"
                  onClick={() => setVisualStyle("frosted")}
                  className={`flex items-center justify-center gap-1.5 rounded-md border py-2 font-medium transition-colors ${
                    visualStyle === "frosted"
                      ? "border-optic bg-optic/15 font-semibold text-ink1"
                      : "border-hairline bg-panel text-ink2 hover:text-ink1"
                  }`}
                >
                  <Layers className="h-3.5 w-3.5 text-optic" />
                  极简磨砂
                </button>
              </div>
            </div>

            {/* Chart & Shortcut Preferences */}
            <div className="subtle-card space-y-2.5 p-3">
              <div className="flex items-center justify-between">
                <div>
                  <div className="flex items-center gap-1.5 font-semibold text-ink1">
                    <Eye className="h-3.5 w-3.5 text-optic" />
                    主图信号与异动标注
                  </div>
                  <div className="mt-0.5 text-[11px] text-ink2">
                    在日线主图上叠加连板节点、异动放量与低吸买点标签
                  </div>
                </div>
                <button
                  type="button"
                  role="switch"
                  aria-checked={showKlineMarkers}
                  onClick={() => toggleKlineMarkers()}
                  className={`rounded-md border px-3 py-1 font-semibold transition-colors ${
                    showKlineMarkers
                      ? "border-optic bg-optic/15 text-optic"
                      : "border-hairline bg-panel text-ink2 hover:text-ink1"
                  }`}
                >
                  {showKlineMarkers ? "已开启" : "已隐藏"}
                </button>
              </div>

              <div className="flex items-center justify-between border-t border-hairline pt-2.5">
                <div>
                  <div className="flex items-center gap-1.5 font-semibold text-ink1">
                    <Keyboard className="h-3.5 w-3.5 text-gold" />
                    键盘快捷键速查
                  </div>
                  <div className="mt-0.5 text-[11px] text-ink2">
                    数字等宽显示已默认启用，按 <span className="pgc-kbd">?</span> 可随时呼出
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => {
                    setOpen(false);
                    setShortcutsHelpOpen(true);
                  }}
                  className="rounded-md border border-hairline bg-panel px-3 py-1 font-medium text-ink1 transition-colors hover:border-optic"
                >
                  查看快捷键
                </button>
              </div>
            </div>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
