"use client";

import Link from "next/link";
import { useLayoutEffect } from "react";
import { ArrowLeft, ArrowRight } from "lucide-react";
import { PgcBrandMark } from "@/components/shared/PgcBrandMark";
import { syncAppearance } from "@/lib/syncAppearance";
import { useTerminalStore } from "@/stores/useTerminalStore";

type DocumentProps = {
  title: string;
  sections: [string, string][];
  related: "terms" | "privacy";
};

export function BetaDocument({ title, sections, related }: DocumentProps) {
  const theme = useTerminalStore((s) => s.opticTheme);
  const style = useTerminalStore((s) => s.visualStyle);
  const scheme = useTerminalStore((s) => s.colorScheme);
  useLayoutEffect(() => syncAppearance(theme, style, scheme), [theme, style, scheme]);

  return (
    <main className="min-h-dvh bg-app px-5 py-6 text-ink1 sm:py-12">
      <div className="mx-auto max-w-2xl">
        <nav className="mb-6 flex items-center justify-between text-sm" aria-label="内测说明导航">
          <Link href="/register" className="inline-flex items-center gap-2 py-2 text-ink2 hover:text-ink1">
            <ArrowLeft size={16} aria-hidden />返回注册
          </Link>
          <Link href={`/${related}`} className="inline-flex items-center gap-2 py-2 text-optic hover:underline">
            {related === "privacy" ? "隐私说明" : "服务条款与免责声明"}<ArrowRight size={15} aria-hidden />
          </Link>
        </nav>
        <article className="panel-card px-5 py-7 sm:px-10 sm:py-9">
          <PgcBrandMark size={36} />
          <h1 className="mt-4 text-xl font-bold leading-relaxed [text-wrap:balance] sm:text-2xl">{title}</h1>
          <ol className="mt-6 space-y-6 border-t border-hairline pt-6">
            {sections.map(([heading, copy], i) => (
              <li className="flex gap-3 sm:gap-5" key={heading}>
                <span aria-hidden className="font-mono-num pt-0.5 text-sm text-optic">{String(i + 1).padStart(2, "0")}</span>
                <section>
                  <h2 className="font-semibold">{heading}</h2>
                  <p className="mt-1.5 text-sm leading-6 text-ink2">{copy}</p>
                </section>
              </li>
            ))}
          </ol>
        </article>
      </div>
    </main>
  );
}
