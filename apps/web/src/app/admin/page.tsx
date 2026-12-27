"use client";

import { Activity, BookOpenCheck } from "lucide-react";
import { AdminModuleTabs, type AdminModuleTab } from "@/components/admin/AdminModuleTabs";
import { CycleOverview } from "@/components/admin/CycleOverview";
import { OverviewPanel } from "@/components/admin/OverviewPanel";

type OverviewTab = "activity" | "weekly";

const TABS: readonly AdminModuleTab<OverviewTab>[] = [
  {
    key: "activity",
    label: "账号与活跃",
    icon: <Activity size={14} />,
    render: () => <OverviewPanel />,
  },
  {
    key: "weekly",
    label: "研究周报",
    icon: <BookOpenCheck size={14} />,
    render: () => <CycleOverview />,
  },
];

export default function AdminOverviewPage() {
  return <AdminModuleTabs ariaLabel="运营与活跃总览栏目" defaultTab="activity" tabs={TABS} />;
}
