import { redirect } from "next/navigation";
import { buildLegacyRedirectUrl, type PageQuery } from "@/lib/legacyRoute";

export default async function PlanRedirectPage({ searchParams }: { searchParams: Promise<PageQuery> }) {
  redirect(buildLegacyRedirectUrl("plan", await searchParams));
}
