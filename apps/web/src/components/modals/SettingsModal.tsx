"use client";

import { PersonalService } from "@/components/account/PersonalService";
import { InstallControl } from "@/components/layout/WorkspaceInstall";
import { LayoutSync } from "@/components/layout/LayoutSync";
import { WorkspacePreferences } from "@/components/layout/WorkspacePreferences";
import * as Dialog from "@/components/shared/ControlledDialog";
import { Check, ChevronRight, Clock, Keyboard, Layers, Moon, PanelLeft, Settings, Sparkles, Sun, X } from "lucide-react";
import { PrivacyControls } from "@/components/layout/PrivacyControls";
import type { ReactNode } from "react";
import { useTerminalStore } from "@/stores/useTerminalStore";

function Choice({
  active,
  children,
  onClick,
}: {
  active: boolean;
  children: ReactNode;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      aria-pressed={active}
      onClick={onClick}
      className={`flex h-11 items-center gap-2 rounded-lg border px-2.5 text-xs font-medium transition-colors sm:px-3 sm:text-[13px] ${
        active
          ? "border-optic/60 bg-optic/10 text-optic"
          : "border-hairline bg-subtle/50 text-ink2 hover:text-ink1"
      }`}
    >
      {children}
      {active && <Check size={15} className="ml-auto shrink-0" />}
    </button>
  );
}

function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <fieldset>
      <legend className="mb-2.5 text-[13px] font-semibold">{title}</legend>
      <div className="grid grid-cols-2 gap-2 sm:grid-flow-col sm:auto-cols-fr sm:grid-cols-none">
        {children}
      </div>
    </fieldset>
  );
}

function ChartSwitch({ label, description, checked, toggle }: {
  label: string;
  description: string;
  checked: boolean;
  toggle: () => void;
}) {
  return (
    <div className="flex items-center justify-between gap-3 border-t border-hairline pt-5">
      <div>
        <div className="text-[13px] font-semibold">{label}</div>
        <p className="mt-1 text-xs text-ink2">{description}</p>
      </div>
      <button
        type="button"
        role="switch"
        aria-label={label}
        aria-checked={checked}
        onClick={toggle}
        className={`flex h-6 w-11 shrink-0 items-center rounded-full p-[3px] transition-colors ${checked ? "bg-optic" : "bg-ink2/50"}`}
      >
        <span
          className={`h-[18px] w-[18px] rounded-full bg-white shadow transition-transform ${checked ? "translate-x-5" : ""}`}
        />
      </button>
    </div>
  );
}

export function SettingsModal() {
  const open = useTerminalStore((s) => s.settingsModalOpen);
  const setOpen = useTerminalStore((s) => s.setSettingsModalOpen);
  const scheme = useTerminalStore((s) => s.colorScheme);
  const setScheme = useTerminalStore((s) => s.setColorScheme);
  const density = useTerminalStore((s) => s.density);
  const followSystem = useTerminalStore((s) => s.followSystem);
  const font = useTerminalStore((s) => s.fontLevel);
  const theme = useTerminalStore((s) => s.opticTheme);
  const setTheme = useTerminalStore((s) => s.setOpticTheme);
  const skin = useTerminalStore((s) => s.visualStyle);
  const setSkin = useTerminalStore((s) => s.setVisualStyle);
  const navMode = useTerminalStore((s) => s.navMode);
  const setNavMode = useTerminalStore((s) => s.setNavMode);
  const markers = useTerminalStore((s) => s.showKlineMarkers);
  const toggleMarkers = useTerminalStore((s) => s.toggleKlineMarkers);
  const autoHud = useTerminalStore((s) => s.tacticalAutoHud);
  const toggleHud = useTerminalStore((s) => s.toggleTacticalAutoHud);
  const openHelp = useTerminalStore((s) => s.setShortcutsHelpOpen);

  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/55 backdrop-blur-sm" />
        <Dialog.Content
          returnTo="[data-mobile-menu]"
          className="pgc-pop-in fixed left-1/2 top-1/2 z-50 max-h-[92dvh] w-[min(94vw,520px)] -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-2xl border border-line-strong bg-panel shadow-2xl outline-none"
        >
          <header className="sticky top-0 z-10 flex items-center justify-between bg-panel/95 px-5 py-4 backdrop-blur">
            <Dialog.Title className="flex items-center gap-2 text-base font-bold">
              <Settings size={18} className="text-optic" />
              看盘偏好设置
            </Dialog.Title>
            <Dialog.Close className="desk-button" aria-label="关闭设置弹窗">
              <X size={18} />
            </Dialog.Close>
          </header>
          <div className="space-y-5 px-5 py-5">
            <div>
              <Group title="导航模式">
                <Choice active={navMode === "flight"} onClick={() => setNavMode("flight")}>
                  <Clock size={16} />
                  时间轨
                </Choice>
                <Choice active={navMode === "classic"} onClick={() => setNavMode("classic")}>
                  <PanelLeft size={16} />
                  经典侧栏
                </Choice>
              </Group>
              <p className="mt-2 text-xs leading-5 text-ink2">
                {navMode === "flight"
                  ? "顶部四幕交易日时间轨，释放全宽看盘视野，进阶工具收纳在右上角工具箱。"
                  : "保留左侧可折叠图标导航栏与经典顶部工具条，延续原有工作台操作习惯。"}
              </p>
            </div>
            <Group title="界面明暗">
              <Choice active={theme === "midnight"} onClick={() => setTheme("midnight")}>
                <Moon size={16} />
                深色夜盘
              </Choice>
              <Choice active={theme === "daylight"} onClick={() => setTheme("daylight")}>
                <Sun size={16} />
                浅色日间
              </Choice>
              <Choice active={theme === "oled"} onClick={() => setTheme("oled")}>
                <Moon size={16} fill="currentColor" />
                纯黑夜间
              </Choice>
            </Group>
            <label className="flex cursor-pointer items-center justify-between text-[13px]">
              跟随系统明暗
              <input
                type="checkbox"
                checked={followSystem}
                className="h-4 w-4 accent-optic"
                onChange={(e) => useTerminalStore.setState({ followSystem: e.target.checked })}
              />
            </label>
            <Group title="列表密度">
              {(
                [
                  ["compact", "紧凑"],
                  ["standard", "标准"],
                  ["relaxed", "舒适"],
                ] as const
              ).map(([value, label]) => (
                <Choice
                  key={value}
                  active={density === value}
                  onClick={() => useTerminalStore.setState({ density: value })}
                >
                  {label}
                </Choice>
              ))}
            </Group>
            <Group title="文字大小">
              {(
                [
                  ["small", "小"],
                  ["normal", "标准"],
                  ["large", "大"],
                ] as const
              ).map(([value, label]) => (
                <Choice
                  key={value}
                  active={font === value}
                  onClick={() => useTerminalStore.setState({ fontLevel: value })}
                >
                  {label}
                </Choice>
              ))}
            </Group>
            <PrivacyControls />
            <PersonalService />
            <InstallControl />
            <div className="space-y-4 pt-3">
              <WorkspacePreferences />
              <LayoutSync />
            </div>
            <Group title="涨跌配色">
              {(["red-up", "green-up"] as const).map((mode) => (
                <Choice key={mode} active={scheme === mode} onClick={() => setScheme(mode)}>
                  <svg width="18" height="18" viewBox="0 0 18 18" aria-hidden>
                    <path d="M5 1V13 M5 4V10" stroke={mode === "red-up" ? "#f23645" : "#089981"} />
                    <path d="M5 4V10" stroke={mode === "red-up" ? "#f23645" : "#089981"} strokeWidth="5" />
                    <path d="M13 5V17" stroke={mode === "red-up" ? "#089981" : "#f23645"} />
                    <path d="M13 7V14" stroke={mode === "red-up" ? "#089981" : "#f23645"} strokeWidth="5" />
                  </svg>
                  {mode === "red-up" ? "红涨绿跌" : "绿涨红跌"}
                </Choice>
              ))}
            </Group>
            <Group title="界面风格">
              <Choice active={skin === "precision"} onClick={() => setSkin("precision")}>
                <Sparkles size={16} />
                光学暗房
              </Choice>
              <Choice active={skin === "frosted"} onClick={() => setSkin("frosted")}>
                <Layers size={16} />
                极简磨砂
              </Choice>
            </Group>
            <ChartSwitch label="日线游资足迹" description="标出涨停、炸板和龙虎榜买卖记录"
              checked={markers} toggle={toggleMarkers} />
            <ChartSwitch
              label="K线战术预案层"
              description="切到有预案或持仓的个股时，在不复权日线自动显示三色战术带与盈亏比卡尺"
              checked={autoHud}
              toggle={toggleHud}
            />
            <button
              type="button"
              className="flex w-full items-center gap-2 text-[13px] font-semibold hover:text-optic"
              onClick={() => {
                setOpen(false);
                openHelp(true);
              }}
            >
              <Keyboard size={17} />
              查看快捷键
              <ChevronRight size={16} className="ml-auto text-ink2" />
            </button>
          </div>
          <Dialog.Description className="border-t border-hairline bg-rail px-5 py-3 text-xs text-ink2">
            显示偏好保存在本机，服务授权随账号生效。
          </Dialog.Description>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
