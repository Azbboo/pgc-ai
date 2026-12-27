"use client";

import { MessageSquareText, ScrollText, Shield } from "lucide-react";
import { AdminModuleTabs, type AdminModuleTab } from "@/components/admin/AdminModuleTabs";
import { AuditLogsPanel } from "@/components/admin/AuditLogsPanel";
import { OpsBarrageCard } from "@/components/admin/OpsBarrageCard";
import { OpsPanel } from "@/components/admin/OpsPanel";

type OpsTab = "access" | "barrage" | "logs";

const TABS: readonly AdminModuleTab<OpsTab>[] = [
  {
    key: "access",
    label: "访问与健康",
    icon: <Shield size={14} />,
    render: () => <OpsPanel section="access" />,
  },
  {
    key: "barrage",
    label: "弹幕治理",
    icon: <MessageSquareText size={14} />,
    render: () => <OpsBarrageCard />,
  },
  {
    key: "logs",
    label: "审计日志",
    icon: <ScrollText size={14} />,
    render: () => <AuditLogsPanel />,
  },
];

export default function AdminOpsPage() {
  return <AdminModuleTabs ariaLabel="系统与安全审计栏目" defaultTab="access" tabs={TABS} />;
}
