import type { Metadata } from "next";
import { JetBrains_Mono, Plus_Jakarta_Sans } from "next/font/google";
import { QueryProvider } from "@/components/providers/QueryProvider";
import "./tokens.css";
import "./globals.css";

const plusJakarta = Plus_Jakarta_Sans({
  subsets: ["latin"],
  variable: "--font-sans",
  display: "swap",
});

const jetbrainsMono = JetBrains_Mono({
  subsets: ["latin"],
  variable: "--font-mono",
  display: "swap",
});

export const metadata: Metadata = {
  title: "PGC-AI · 强者恒强全景看盘、复盘与推演终端",
  description: "机构级 A 股主线情绪周期、板块题材异动雷达、回踩四维核验与五格条件单跟踪终端",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html
      lang="zh-CN"
      data-optic="midnight"
      data-style="precision"
      data-mood="start"
      data-color-scheme="red-up"
      className={`${plusJakarta.variable} ${jetbrainsMono.variable}`}
      suppressHydrationWarning
    >
      <body className="min-h-screen bg-app text-ink1 antialiased selection:bg-optic/25">
        <QueryProvider>{children}</QueryProvider>
      </body>
    </html>
  );
}
