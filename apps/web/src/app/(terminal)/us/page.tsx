import { redirect } from "next/navigation";
import { aliasTarget, type PageQuery } from "@/lib/legacyRoute";

export default async function UsRedirectPage({ searchParams }: { searchParams: Promise<PageQuery> }) {
  redirect(aliasTarget("us", await searchParams));
}
