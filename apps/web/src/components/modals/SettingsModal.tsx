"use client";

import { PersonalService } from "@/components/account/PersonalService";
import { FollowSystemToggle, ThemeCards } from "@/components/layout/ThemeCards";
import { InstallControl } from "@/components/layout/WorkspaceInstall";
import { LayoutSync } from "@/components/layout/LayoutSync";
import { WorkspacePreferences } from "@/components/layout/WorkspacePreferences";
import * as Dialog from "@/components/shared/ControlledDialog";
import { Check, ChevronRight, Clock, Keyboard, PanelLeft, Settings, X } from "lucide-react";
import { PrivacyControls } from "@/components/layout/PrivacyControls";
import type { ReactNode } from "react";
import Link from "next/link";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";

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
      className={`flex h-11 items-center gap-1 rounded-lg border px-1.5 text-xs sm:gap-2 font-medium transition-colors sm:px-3 sm:text-[13px] ${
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
  const authUser = useAuthStore((s) => s.authUser);
  const hideIdentity = useTerminalStore((s) => s.hideIdentity);
  const open = useTerminalStore((s) => s.settingsModalOpen);
  const setOpen = useTerminalStore((s) => s.setSettingsModalOpen);
  const scheme = useTerminalStore((s) => s.colorScheme);
  const setScheme = useTerminalStore((s) => s.setColorScheme);
  const density = useTerminalStore((s) => s.density);
  const font = useTerminalStore((s) => s.fontLevel);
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
        <Dialog.Overlay className="pgc-settings-overlay fixed inset-0 z-50 bg-black/55 backdrop-blur-sm" />
        <Dialog.Content
          returnTo="[data-mobile-menu]"
          className="pgc-settings pgc-pop-in fixed left-1/2 top-1/2 z-50 max-h-[92dvh] w-[min(94vw,520px)] -translate-x-1/2 -translate-y-1/2 overflow-y-auto scroll-pt-[72px] rounded-card border border-line-strong bg-panel shadow-2xl outline-none"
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
          <div className="space-y-5 px-3 py-5 sm:px-5">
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
            <fieldset className="min-w-0 space-y-3 text-[13px]">
              <legend className="font-semibold">看盘主题</legend>
              <ThemeCards variant="settings" />
              <FollowSystemToggle />
            </fieldset>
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
                  <svg width="20" height="20" viewBox="0 0 20 20" aria-hidden="true" strokeLinecap="round">
                    <g color={scheme === mode ? "var(--up)" : "var(--down)"}>
                      <path d="M5.5 1.5V14" stroke="currentColor" strokeWidth="1.4" />
                      <rect x="2.5" y="4" width="6" height="7.5" rx="1.3" fill="currentColor" />
                    </g>
                    <g color={scheme === mode ? "var(--down)" : "var(--up)"}>
                      <path d="M14.5 6V18.5" stroke="currentColor" strokeWidth="1.4" />
                      <rect x="11.5" y="8.5" width="6" height="7.5" rx="1.3" fill="currentColor" />
                    </g>
                  </svg>
                  {mode === "red-up" ? "红涨绿跌" : "绿涨红跌"}
                </Choice>
              ))}
            </Group>
            <ChartSwitch label="日线游资足迹" description="标出涨停、炸板和龙虎榜买卖记录"
              checked={markers} toggle={toggleMarkers} />
            <ChartSwitch
              label="K线战术预案层"
              description="切到有预案或持仓的个股时，在不复权日线自动显示三色战术带与盈亏比卡尺"
              checked={autoHud}
              toggle={toggleHud}
            />
            {authUser?.role === "admin" && !hideIdentity && (
              <Link href="/admin/ai-usage/models" onClick={() => setOpen(false)}
                className="flex w-full items-center gap-2 text-[13px] font-semibold hover:text-optic">
                <Settings size={17} />
                <span>研究模型管理
                  <small className="block text-xs font-normal text-ink2">前往后台管理多模型与路由</small>
                </span>
                <ChevronRight size={16} className="ml-auto text-ink2" />
              </Link>
            )}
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
