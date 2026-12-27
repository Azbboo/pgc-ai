"use client";

import { DatabaseZap, ShieldCheck } from "lucide-react";
import { AdminModuleTabs, type AdminModuleTab } from "@/components/admin/AdminModuleTabs";
import { OpsPanel } from "@/components/admin/OpsPanel";
import { QualityPanel } from "@/components/admin/quality/QualityPanel";

type DataTab = "quality" | "sync";

const TABS: readonly AdminModuleTab<DataTab>[] = [
  {
    key: "quality",
    label: "质量检查",
    icon: <ShieldCheck size={14} />,
    render: () => <QualityPanel />,
  },
  {
    key: "sync",
    label: "行情同步",
    icon: <DatabaseZap size={14} />,
    render: () => <OpsPanel section="sync" />,
  },
];

export default function AdminDataPage() {
  return <AdminModuleTabs ariaLabel="数据质检与行情同步栏目" defaultTab="quality" tabs={TABS} />;
}
