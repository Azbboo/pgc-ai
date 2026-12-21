"use client";

import * as Dialog from "@/components/shared/ControlledDialog";
import { Keyboard, X } from "lucide-react";
import { useTerminalStore } from "@/stores/useTerminalStore";

const SHORTCUT_GROUPS: Array<{
  title: string;
  items: Array<{ keys: string[]; desc: string }>;
}> = [
  {
    title: "工作台导航",
    items: [
      { keys: ["⌘K", "Ctrl K", "/"], desc: "搜索股票或功能" },
      { keys: ["1", "2", "3", "4", "5", "6"], desc: "看盘 / 市场 / 选股 / 精选 / 交易 / 复盘" },
      { keys: ["0"], desc: "市场情报" },
      { keys: ["D"], desc: "打开 / 收起全站实时互动弹幕" },
      { keys: ["7", "8", "9"], desc: "连板梯队 / 产业全景 / 强弱回放" },
      { keys: ["B"], desc: "盘中速记成交（看盘或市场主线）" },
      { keys: ["[", "]"], desc: "展开或收起左侧自选栏 / 右侧副驾驶栏" },
      { keys: ["F"], desc: "进入 / 退出「专注看图模式」（收起左右侧栏）" },
      { keys: ["?"], desc: "查看快捷键" },
      { keys: ["ESC"], desc: "逐层关闭菜单、搜索、快览或退出专注" },
    ],
  },
  {
    title: "个股快览",
    items: [
      { keys: ["左右滑动"], desc: "在单股报价或快览标题区切换同一列表的股票" },
      { keys: ["空格", "长按"], desc: "在股票列表原位快览。历史列表保留截止日" },
      { keys: ["Shift", "F10"], desc: "在股票上打开右键菜单" },
      { keys: ["←", "→"], desc: "不关窗连翻当前列表上一只 / 下一只股票（也支持 J / K）" },
      { keys: ["W"], desc: "一键加入 / 移出我的自选" },
      { keys: ["P"], desc: "加入或移出明日观察" },
      { keys: ["R"], desc: "加入研究池" },
      { keys: ["Q"], desc: "加入四股同看" },
      { keys: ["↵"], desc: "进入看盘，聚焦按钮时执行该按钮" },
    ],
  },
  {
    title: "实盘看盘与鼠标联动",
    items: [
      { keys: ["↑", "↓"], desc: "在实盘看盘页快速上下翻阅当前列表标的" },
      { keys: ["T"], desc: "切换 K 线战术推演 / 纯裸 K" },
      { keys: ["双击主图"], desc: "恢复默认缩放范围" },
      { keys: ["拖动分隔线"], desc: "调整侧栏宽度，双击可还原" },
      { keys: ["右键股票"], desc: "在股票列表打开快捷菜单，选择快览、对比或研究" },
      { keys: ["ESC"], desc: "取消画线或退出专注模式" },
    ],
  },
];

const US_SHORTCUT_GROUPS: Array<{
  title: string;
  items: Array<{ keys: string[]; desc: string }>;
}> = [
  {
    title: "美股与期权",
    items: [
      { keys: ["⌘K", "Ctrl K", "/"], desc: "搜索标的或切换市场" },
      { keys: ["1", "2", "3"], desc: "期权看盘 / 异动大单雷达 / 多腿盈亏沙盘" },
      { keys: ["4", "5"], desc: "核心正股 / 美股复盘" },
      { keys: ["D"], desc: "打开 / 收起全站实时互动弹幕" },
      { keys: ["F"], desc: "进入 / 退出「专注看图模式」（或点击顶栏侧栏开关还原）" },
      { keys: ["ESC"], desc: "关闭当前弹窗或退出专注模式" },
    ],
  },
];

export function ShortcutsHelpModal() {
  const open = useTerminalStore((s) => s.shortcutsHelpOpen);
  const setOpen = useTerminalStore((s) => s.setShortcutsHelpOpen);
  const marketMode = useTerminalStore((s) => s.marketMode);
  const groups = marketMode === "US" ? US_SHORTCUT_GROUPS : SHORTCUT_GROUPS;

  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/55 backdrop-blur-sm" />
        <Dialog.Content
          aria-describedby={undefined}
          className="glass-surface pgc-pop-in fixed left-1/2 top-1/2 z-50 max-h-[90dvh] w-[min(560px,94vw)] -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-card border border-line-strong outline-none"
        >
          <div className="flex items-center justify-between border-b border-hairline px-4 py-3">
            <Dialog.Title className="flex items-center gap-2 text-sm font-bold text-ink1">
              <Keyboard className="h-4 w-4 text-optic" />
              键盘与鼠标操作
            </Dialog.Title>
            <button
              type="button"
              aria-label="关闭快捷键帮助"
              onClick={() => setOpen(false)}
              className="rounded p-1 text-ink2 hover:bg-subtle hover:text-ink1"
            >
              <X className="h-4 w-4" />
            </button>
          </div>

          <div className="space-y-4 p-4 text-xs">
            {groups.map((grp) => (
              <div key={grp.title}>
                <div className="mb-1.5 text-[11px] font-bold text-optic">{grp.title}</div>
                <div className="divide-y divide-hairline rounded-lg border border-hairline bg-subtle/40">
                  {grp.items.map((it) => (
                    <div key={it.desc} className="flex items-center justify-between gap-3 px-3 py-2">
                      <span className="text-ink1">{it.desc}</span>
                      <div className="flex max-w-[48%] shrink-0 flex-wrap items-center justify-end gap-1">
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
