import { PasswordChangeGate } from "@/components/auth/PrivateWorkspaceGate";
import { WorkspaceInstall } from "@/components/layout/WorkspaceInstall";
import type { Metadata, Viewport } from "next";
import localFont from "next/font/local";
import { QueryProvider } from "@/components/providers/QueryProvider";
import { MotionRootProvider } from "@/components/motion/MotionRootProvider";
import "./tokens.css";
import "./globals.css";
import "./motionOverlays.css";
import "./workspace.css";
import "./skins.css";

const plusJakarta = localFont({
  src: "../../node_modules/@fontsource-variable/plus-jakarta-sans/files/plus-jakarta-sans-latin-wght-normal.woff2",
  weight: "200 800",
  variable: "--font-sans",
  display: "swap",
});

const jetbrainsMono = localFont({
  src: "../../node_modules/@fontsource-variable/jetbrains-mono/files/jetbrains-mono-latin-wght-normal.woff2",
  weight: "100 800",
  variable: "--font-mono",
  display: "swap",
});

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
  themeColor: "#111722",
};
export const metadata: Metadata = {
  icons: { apple: "/workspace-icon/180", icon: "/workspace-icon/192" },
  appleWebApp: { capable: true, title: "PGC-AI", statusBarStyle: "default" },
  title: "PGC-AI · 私人投研工作台",
  description: "看盘、市场主线、个股研究、交易计划与个人复盘",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html
      lang="zh-CN"
      data-optic="midnight"
      data-tone="dark"
      data-style="precision"
      data-mood="start"
      data-color-scheme="red-up"
      className={`${plusJakarta.variable} ${jetbrainsMono.variable}`}
      suppressHydrationWarning
    >
      <body className="min-h-screen bg-app text-ink1 antialiased selection:bg-optic/25">
        <MotionRootProvider>
          <QueryProvider>
            <WorkspaceInstall />
            <PasswordChangeGate>{children}</PasswordChangeGate>
          </QueryProvider>
        </MotionRootProvider>
      </body>
    </html>
  );
}
