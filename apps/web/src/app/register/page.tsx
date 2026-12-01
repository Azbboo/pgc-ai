import { Suspense } from "react";
import { AuthSplitScreen } from "@/components/auth/AuthSplitScreen";

export default function RegisterPage() {
  return (
    <Suspense
      fallback={
        <div className="flex min-h-screen items-center justify-center bg-app text-xs text-ink2">
          正在载入注册界面...
        </div>
      }
    >
      <AuthSplitScreen defaultTab="register" />
    </Suspense>
  );
}
