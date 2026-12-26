import { redirect } from "next/navigation";
import { buildLegacyRedirectUrl, type PageQuery } from "@/lib/legacyRoute";

export default async function ResearchRedirectPage({ searchParams }: { searchParams: Promise<PageQuery> }) {
  redirect(buildLegacyRedirectUrl("research", await searchParams));
}
