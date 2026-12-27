import { redirect } from "next/navigation";
import { buildLegacyRedirectUrl, type PageQuery } from "@/lib/legacyRoute";

export default async function AtlasRedirectPage({ searchParams }: { searchParams: Promise<PageQuery> }) {
  redirect(buildLegacyRedirectUrl("atlas", await searchParams));
}
