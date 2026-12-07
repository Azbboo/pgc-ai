"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity,
  Bot,
  Crown,
  FileText,
  LayoutDashboard,
  Megaphone,
  ServerCog,
  ShieldCheck,
  Users,
} from "lucide-react";

export interface AdminNavItem {
  href: string;
  label: string;
  subtitle: string;
  iconKey: "overview" | "users" | "membership" | "logs" | "ai" | "announcements" | "ops";
}

export const ADMIN_NAV_ITEMS: AdminNavItem[] = [
  { href: "/admin", label: "运营总览", subtitle: "活跃与健康态", iconKey: "overview" },
  { href: "/admin/users", label: "用户与会话", subtitle: "管控与设备踢出", iconKey: "users" },
  { href: "/admin/membership", label: "会员与卡密", subtitle: "套餐/兑换码/台账", iconKey: "membership" },
  { href: "/admin/logs", label: "操作与审计", subtitle: "变更对比与导出", iconKey: "logs" },
  { href: "/admin/ai-usage", label: "智能用量", subtitle: "调用统计与限流", iconKey: "ai" },
  { href: "/admin/announcements", label: "系统公告", subtitle: "横幅与站内通知", iconKey: "announcements" },
  { href: "/admin/ops", label: "平台与运维", subtitle: "同步/模型/准入/策略", iconKey: "ops" },
];

function NavIcon({ iconKey, className }: { iconKey: AdminNavItem["iconKey"]; className?: string }) {
  switch (iconKey) {
    case "overview":
      return <LayoutDashboard className={className} />;
    case "users":
      return <Users className={className} />;
    case "membership":
      return <Crown className={className} />;
    case "logs":
      return <FileText className={className} />;
    case "ai":
      return <Bot className={className} />;
    case "announcements":
      return <Megaphone className={className} />;
    case "ops":
      return <ServerCog className={className} />;
  }
}

export function isAdminNavActive(pathname: string, href: string): boolean {
  if (href === "/admin") return pathname === "/admin";
  return pathname === href || pathname.startsWith(`${href}/`);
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

  return (
    <aside
      className={`${
        mobileOpen ? "fixed inset-y-0 left-0 z-40 flex" : "hidden lg:flex"
      } w-60 shrink-0 flex-col border-r border-hairline bg-rail`}
    >
      <div className="flex h-12 items-center gap-2 border-b border-hairline px-4">
        <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-optic/15 text-optic">
          <ShieldCheck className="h-4 w-4" />
        </span>
        <div className="min-w-0">
          <div className="truncate text-xs font-bold tracking-tight text-ink1">PGC-AI 管理控制台</div>
          <div className="flex items-center gap-1 text-[10px] text-ink2">
            <Activity className="h-2.5 w-2.5 text-down" />
            <span>平台治理与运营中枢</span>
          </div>
        </div>
      </div>

      <nav aria-label="管理后台模块导航" className="flex-1 space-y-1 overflow-y-auto px-2.5 py-3">
        {ADMIN_NAV_ITEMS.map((item) => {
          const active = isAdminNavActive(pathname, item.href);
          return (
            <Link
              key={item.href}
              href={item.href}
              onClick={onNavigate}
              className={`group flex items-center gap-2.5 rounded-lg border px-2.5 py-2 text-left transition-colors ${
                active
                  ? "border-optic/50 bg-optic/12 text-ink1"
                  : "border-transparent text-ink2 hover:border-hairline hover:bg-subtle/60 hover:text-ink1"
              }`}
            >
              <span
                className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-md ${
                  active ? "bg-optic text-slate-950" : "bg-subtle text-ink2 group-hover:text-ink1"
                }`}
              >
                <NavIcon iconKey={item.iconKey} className="h-3.5 w-3.5" />
              </span>
              <span className="min-w-0 flex-1">
                <span className="block truncate text-xs font-semibold">{item.label}</span>
                <span className="block truncate text-[10px] text-ink2">{item.subtitle}</span>
              </span>
            </Link>
          );
        })}
      </nav>

      <div className="border-t border-hairline px-3 py-2.5 text-[11px]">
        <div className="subtle-card flex items-center justify-between px-2.5 py-2">
          <div className="min-w-0">
            <div className="truncate font-semibold text-ink1">{adminDisplayName || "管理员"}</div>
            <div className="font-mono-num truncate text-[10px] text-ink2">
              {adminUsername ? `@${adminUsername}` : "系统管理员"}
            </div>
          </div>
          <span className="rounded border border-gold/40 bg-gold/15 px-1.5 py-0.5 text-[10px] font-semibold text-gold">
            管理员
          </span>
        </div>
      </div>
    </aside>
  );
}
