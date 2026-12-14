import { OpsPanel } from "@/components/admin/OpsPanel";
import { OpsAgentConfigCard } from "@/components/admin/OpsAgentConfigCard";

export default function Page() {
  return (
    <div className="space-y-4">
      <OpsPanel section="model" />
      <OpsAgentConfigCard />
    </div>
  );
}
