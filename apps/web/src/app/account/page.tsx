import { Suspense } from "react";
import { AccountShell } from "@/components/account/AccountShell";

export default function AccountPage() {
  return (
    <Suspense
      fallback={
        <div className="flex min-h-screen items-center justify-center bg-app text-xs text-ink2">
          正在载入个人中心...
        </div>
      }
    >
      <AccountShell />
    </Suspense>
  );
}
