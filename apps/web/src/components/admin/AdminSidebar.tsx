"use client";

import { isLightTheme } from "@/lib/themeRegistry";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  ArrowLeft,
  Bot,
  ChartNoAxesCombined,
  Crown,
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
import { useTerminalStore } from "@/stores/useTerminalStore";
import css from "./admin.module.css";

interface Section {
  href: string;
  label: string;
}
export interface AdminNavItem extends Section {
  subtitle: string;
  icon: LucideIcon;
  pages?: Section[];
}

export const ADMIN_NAV_ITEMS: AdminNavItem[] = [
  {
    href: "/admin",
    label: "运营总览",
    subtitle: "研究流程与留存",
    icon: Gauge,
    pages: [
      { href: "/admin", label: "研究周报" },
      { href: "/admin/activity", label: "账号与活跃" },
    ],
  },
  { href: "/admin/users", label: "用户管理", subtitle: "账号、权限与设备", icon: Users },
  { href: "/admin/membership", label: "商业管理", subtitle: "会员、兑换与台账", icon: Crown },
  {
    href: "/admin/ai-usage",
    label: "AI 管理",
    subtitle: "研究质量与用量",
    icon: Bot,
    pages: [
      { href: "/admin/ai-usage", label: "用量与预算" },
      { href: "/admin/ai-usage/queue", label: "任务积压" },
      { href: "/admin/ai-usage/quality", label: "质量评测" },
      { href: "/admin/ai-usage/models", label: "模型服务" },
    ],
  },
  {
    href: "/admin/data",
    label: "数据管理",
    subtitle: "质量检查与采集",
    icon: DatabaseZap,
    pages: [
      { href: "/admin/data", label: "质量检查" },
      { href: "/admin/data/sync", label: "行情同步" },
      { href: "/admin/data/universe", label: "美股标的池" },
    ],
  },
  { href: "/admin/strategy", label: "策略管理", subtitle: "验证、审批与版本", icon: ChartNoAxesCombined },
  {
    href: "/admin/announcements",
    label: "内容管理",
    subtitle: "公告与选手维护",
    icon: Megaphone,
    pages: [
      { href: "/admin/announcements", label: "公告与通知" },
      { href: "/admin/kol", label: "选手维护" },
    ],
  },
  {
    href: "/admin/ops",
    label: "系统管理",
    subtitle: "准入与操作记录",
    icon: Settings2,
    pages: [
      { href: "/admin/ops", label: "注册与访问" },
      { href: "/admin/logs", label: "操作与审计" },
    ],
  },
];

export function isAdminNavActive(pathname: string, href: string): boolean {
  if (href === "/admin") return pathname === "/admin" || pathname === "/admin/activity";
  if (ADMIN_NAV_ITEMS.find((item) => item.href === href)?.pages?.some((p) => p.href === pathname)) return true;
  return pathname === href || pathname.startsWith(href + "/");
}

export function SectionLinks({ onMenu }: { onMenu: () => void }) {
  const path = usePathname();
  const section = ADMIN_NAV_ITEMS.find((x) => isAdminNavActive(path, x.href));
  return (
    <>
      <h1 className="sr-only">{section?.label ?? "管理后台"}</h1>
      <div className={css.bar + " " + (!section?.pages ? css.solo : "")}>
        <button type="button" aria-label="打开管理导航" onClick={onMenu} className={css.mobile}>
          <PgcBrandMark size={25} />
          <span>{section?.pages ? "菜单" : section?.label}</span>
        </button>
        {section?.pages && (
          <nav aria-label={section.label} className={css.pages}>
            {section.pages.map((p) => (
              <Link aria-current={p.href === path ? "page" : undefined} key={p.href} href={p.href}>
                {p.label}
              </Link>
            ))}
          </nav>
        )}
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
