import { redirect } from "next/navigation";
import { buildLegacyRedirectUrl, type PageQuery } from "@/lib/legacyRoute";

export default async function ReplayRedirectPage({ searchParams }: { searchParams: Promise<PageQuery> }) {
  redirect(buildLegacyRedirectUrl("replay", await searchParams));
}
