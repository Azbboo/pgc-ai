import { redirect } from "next/navigation";
import { buildLegacyRedirectUrl, type PageQuery } from "@/lib/legacyRoute";

export default async function IntelRedirectPage({ searchParams }: { searchParams: Promise<PageQuery> }) {
  redirect(buildLegacyRedirectUrl("intel", await searchParams));
}
