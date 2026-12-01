import { Suspense } from "react";
import { AuthSplitScreen } from "@/components/auth/AuthSplitScreen";

export default function LoginPage() {
  return (
    <Suspense
      fallback={
        <div className="flex min-h-screen items-center justify-center bg-app text-xs text-ink2">
          正在载入登录界面...
        </div>
      }
    >
      <AuthSplitScreen defaultTab="login" />
    </Suspense>
  );
}
