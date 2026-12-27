"use client";

import { Bot, Coins, FlaskConical, ListChecks } from "lucide-react";
import { AdminLlmHubCard } from "@/components/admin/AdminLlmHubCard";
import { AdminModuleTabs, type AdminModuleTab } from "@/components/admin/AdminModuleTabs";
import { AiUsagePanel } from "@/components/admin/AiUsagePanel";
import { OpsAgentConfigCard } from "@/components/admin/OpsAgentConfigCard";
import { Evaluations } from "@/components/admin/evaluations/Evaluations";
import { QueueView } from "@/components/admin/evaluations/QueueView";

type AiTab = "models" | "usage" | "queue" | "quality";

const TABS: readonly AdminModuleTab<AiTab>[] = [
  {
    key: "models",
    label: "模型服务",
    icon: <Bot size={14} />,
    render: () => (
      <div className="space-y-4">
        <AdminLlmHubCard />
        <OpsAgentConfigCard hideLegacyModels />
      </div>
    ),
  },
  {
    key: "usage",
    label: "用量预算",
    icon: <Coins size={14} />,
    render: () => <AiUsagePanel />,
  },
  {
    key: "queue",
    label: "任务队列",
    icon: <ListChecks size={14} />,
    render: () => <QueueView />,
  },
  {
    key: "quality",
    label: "质量评测",
    icon: <FlaskConical size={14} />,
    render: () => <Evaluations />,
  },
];

export default function AdminAiPage() {
  return <AdminModuleTabs ariaLabel="AI 模型与计量中心栏目" defaultTab="models" tabs={TABS} />;
}
