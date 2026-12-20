import { AdminLlmHubCard } from "@/components/admin/AdminLlmHubCard";
import { OpsAgentConfigCard } from "@/components/admin/OpsAgentConfigCard";

export default function Page() {
  return (
    <div className="space-y-4">
      <AdminLlmHubCard />
      <OpsAgentConfigCard hideLegacyModels />
    </div>
  );
}
