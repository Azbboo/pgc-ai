"use client";

import * as Dialog from "@radix-ui/react-dialog";
import { Keyboard, X } from "lucide-react";
import { useTerminalStore } from "@/stores/useTerminalStore";

const SHORTCUT_GROUPS: Array<{
  title: string;
  items: Array<{ keys: string[]; desc: string }>;
}> = [
  {
    title: "全局极速导航",
    items: [
      { keys: ["⌘K", "/"], desc: "呼出「游资键盘精灵」（全市场搜股 + 指令直达）" },
      { keys: ["1", "2", "3", "4", "5", "6", "7"], desc: "一键切换：实盘 / 情报 / 选股 / 题材 / 梯队 / 复盘 / 全景" },
      { keys: ["["], desc: "展开 / 收起左侧主导航栏" },
      { keys: ["F"], desc: "进入 / 退出「专注看图模式」（收起左右侧栏）" },
      { keys: ["?"], desc: "打开 / 关闭当前快捷键速查表" },
      { keys: ["ESC"], desc: "逐层关闭菜单、键盘精灵、详情浮窗或退出专注" },
    ],
  },
  {
    title: "极速扫票连翻流（个股详情浮窗内）",
    items: [
      { keys: ["←", "→"], desc: "不关窗连翻当前列表上一只 / 下一只股票（也支持 J / K）" },
      { keys: ["W"], desc: "一键加入 / 移出我的自选" },
      { keys: ["P"], desc: "一键加入 / 移出《明日博弈计划》" },
      { keys: ["R"], desc: "一键加入研究池并触发量化风控评级" },
      { keys: ["↵"], desc: "切入全屏实盘看盘主屏（保留一键返回）" },
    ],
  },
  {
    title: "实盘看盘与鼠标联动",
    items: [
      { keys: ["↑", "↓"], desc: "在实盘看盘页快速上下翻阅自选股列表" },
      { keys: ["右键股票"], desc: "任意页面右键弹出游资快捷菜单（装四宫格 / 对比 / 诊股）" },
      { keys: ["鼠标后退"], desc: "浏览器或鼠标侧键后退，自动关闭浮窗或返回上一视图" },
    ],
  },
];

export function ShortcutsHelpModal() {
  const open = useTerminalStore((s) => s.shortcutsHelpOpen);
  const setOpen = useTerminalStore((s) => s.setShortcutsHelpOpen);

  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/55 backdrop-blur-sm" />
        <Dialog.Content
          aria-describedby={undefined}
          className="glass-surface pgc-pop-in fixed left-1/2 top-1/2 z-50 w-[min(560px,94vw)] -translate-x-1/2 -translate-y-1/2 overflow-hidden rounded-2xl border border-line-strong outline-none"
        >
          <div className="flex items-center justify-between border-b border-hairline px-4 py-3">
            <Dialog.Title className="flex items-center gap-2 text-sm font-bold text-ink1">
              <Keyboard className="h-4 w-4 text-optic" />
              PGC 游资极速快捷键速查
            </Dialog.Title>
            <button
              type="button"
              onClick={() => setOpen(false)}
              className="rounded p-1 text-ink2 hover:bg-subtle hover:text-ink1"
            >
              <X className="h-4 w-4" />
            </button>
          </div>

          <div className="space-y-4 p-4 text-xs">
            {SHORTCUT_GROUPS.map((grp) => (
              <div key={grp.title}>
                <div className="mb-1.5 text-[11px] font-bold text-optic">{grp.title}</div>
                <div className="divide-y divide-hairline rounded-lg border border-hairline bg-subtle/40">
                  {grp.items.map((it) => (
                    <div
                      key={it.desc}
                      className="flex items-center justify-between gap-3 px-3 py-2"
                    >
                      <span className="text-ink1">{it.desc}</span>
                      <div className="flex shrink-0 items-center gap-1">
                        {it.keys.map((k) => (
                          <span key={k} className="pgc-kbd">
                            {k}
                          </span>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
