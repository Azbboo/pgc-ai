import { Suspense } from "react";
import { redirect } from "next/navigation";
import { DeductionWorkspace } from "@/components/deduction/DeductionWorkspace";
import { WorkspaceRouteSkeleton } from "@/components/shared/WorkspaceBootLoader";
import { legacyReviewRedirectUrl, type PageQuery } from "@/lib/legacyRoute";

export default async function ReviewRoutePage({ searchParams }: { searchParams: Promise<PageQuery> }) {
  const target = legacyReviewRedirectUrl(await searchParams);
  if (target) redirect(target);
  return (
    <Suspense fallback={<WorkspaceRouteSkeleton variant="ledger" label="正在载入盘后复盘" />}>
      <DeductionWorkspace />
    </Suspense>
  );
}
