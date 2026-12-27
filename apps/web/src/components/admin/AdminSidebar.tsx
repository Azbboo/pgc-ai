"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  ArrowLeft,
  Bot,
  ChartNoAxesCombined,
  DatabaseZap,
  Gauge,
  Megaphone,
  Moon,
  Palette,
  Settings2,
  Sun,
  Users,
  X,
  type LucideIcon,
} from "lucide-react";
import { PgcBrandMark } from "@/components/shared/PgcBrandMark";
import { isLightTheme } from "@/lib/themeRegistry";
import { useTerminalStore } from "@/stores/useTerminalStore";
import css from "./admin.module.css";

export interface AdminNavItem {
  href: string;
  label: string;
  subtitle: string;
  icon: LucideIcon;
}

export const ADMIN_NAV_ITEMS: AdminNavItem[] = [
  { href: "/admin", label: "运营与活跃总览", subtitle: "活跃趋势与研究周报", icon: Gauge },
  { href: "/admin/users", label: "用户与商业会员", subtitle: "账号、套餐与台账", icon: Users },
  { href: "/admin/ai", label: "AI 模型与计量", subtitle: "模型、用量与评测", icon: Bot },
  { href: "/admin/data", label: "数据质检与同步", subtitle: "质量检查与行情同步", icon: DatabaseZap },
  { href: "/admin/strategy", label: "策略治理中心", subtitle: "验证、审批与版本", icon: ChartNoAxesCombined },
  { href: "/admin/content", label: "内容与选手运营", subtitle: "站内公告与选手维护", icon: Megaphone },
  { href: "/admin/ops", label: "系统与安全审计", subtitle: "访问、弹幕与审计", icon: Settings2 },
];

export function isAdminNavActive(pathname: string, href: string): boolean {
  if (href === "/admin") return pathname === "/admin";
  return pathname === href || pathname.startsWith(href + "/");
}

export function SectionLinks({ onMenu }: { onMenu: () => void }) {
  const path = usePathname() ?? "/admin";
  const section = ADMIN_NAV_ITEMS.find((x) => isAdminNavActive(path, x.href));
  return (
    <>
      <h1 className="sr-only">{section?.label ?? "管理后台"}</h1>
      <div className={`${css.bar} ${css.solo}`}>
        <button type="button" aria-label="打开管理导航" onClick={onMenu} className={css.mobile}>
          <PgcBrandMark size={25} />
          <span>{section?.label ?? "管理后台"}</span>
        </button>
      </div>
    </>
  );
}

interface AdminSidebarProps {
  currentPath?: string;
  adminDisplayName?: string;
  adminUsername?: string;
  mobileOpen?: boolean;
  onNavigate?: () => void;
}

export function AdminSidebar({
  currentPath,
  adminDisplayName,
  adminUsername,
  mobileOpen = false,
  onNavigate,
}: AdminSidebarProps) {
  const hookPath = usePathname();
  const pathname = currentPath ?? hookPath ?? "/admin";
  const optic = useTerminalStore((s) => s.opticTheme);
  const color = useTerminalStore((s) => s.colorScheme);
  const toggleOptic = useTerminalStore((s) => s.toggleOpticTheme);
  const toggleColor = useTerminalStore((s) => s.toggleColorScheme);
  return (
    <aside className={css.rail + " " + (mobileOpen ? css.open : "")}>
      <div className={css.brand}>
        <PgcBrandMark size={32} />
        <span>PGC 管理后台</span>
        {mobileOpen && (
          <button type="button" aria-label="收起导航" onClick={onNavigate} className="desk-button ml-auto">
            <X size={17} />
          </button>
        )}
      </div>
      <nav aria-label="管理后台模块导航" className={css.links}>
        {ADMIN_NAV_ITEMS.map(({ icon: Icon, ...item }) => (
          <Link
            key={item.href}
            href={item.href}
            aria-current={isAdminNavActive(pathname, item.href) ? "page" : undefined}
            onClick={onNavigate}
          >
            <Icon size={18} strokeWidth={1.75} />
            <span>
              <b>{item.label}</b>
              <small>{item.subtitle}</small>
            </span>
          </Link>
        ))}
      </nav>
      <div className={css.actions}>
        <div className="min-w-0 flex-1 truncate text-xs" title={adminUsername}>
          {adminDisplayName || adminUsername || "管理员"}
        </div>
        <button
          className="desk-button"
          onClick={toggleColor}
          aria-label="切换涨跌配色"
          title={"当前" + (color === "red-up" ? "红涨绿跌" : "绿涨红跌") + "，点击切换"}
        >
          <Palette size={15} />
        </button>
        <button
          className="desk-button"
          onClick={toggleOptic}
          aria-label="切换深浅色主题"
          title="切换深浅色主题"
        >
          {!isLightTheme(optic) ? <Sun size={15} /> : <Moon size={15} />}
        </button>
      </div>
      <Link href="/" className={css.back} onClick={onNavigate}>
        <ArrowLeft size={15} />
        返回看盘终端
      </Link>
    </aside>
  );
}
