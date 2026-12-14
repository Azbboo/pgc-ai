import { TerminalBootScreen } from "@/components/shared/WorkspaceBootLoader";
import { Suspense } from "react";
import { AccountShell } from "@/components/account/AccountShell";

export default function AccountPage() {
  return (
    <Suspense fallback={<TerminalBootScreen label="正在载入个人中心" />}>
      <AccountShell />
    </Suspense>
  );
}
