import { redirect } from "next/navigation";
import { aliasTarget, type PageQuery } from "@/lib/legacyRoute";

export default async function IntelRedirectPage({ searchParams }: { searchParams: Promise<PageQuery> }) {
  redirect(aliasTarget("intel", await searchParams));
}
