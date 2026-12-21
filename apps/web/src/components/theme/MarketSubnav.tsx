"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { UsMarketAccessContext } from "@/hooks/usePublicConfig";
import { Children, useContext, type ReactNode } from "react";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { ChevronDown, Globe2, Layers3, Network, Radar } from "lucide-react";

const PAGES = [
  { href: "/theme", label: "主线雷达", Icon: Radar },
  { href: "/echelon", label: "涨停梯队", Icon: Layers3 },
  { href: "/atlas", label: "产业全景", Icon: Network },
  { href: "/us/stocks?zone=world", label: "跨市场", Icon: Globe2 },
];

/** These pages stay directly addressable, including the legacy URLs. */
export function MarketSubnav({ children }: { children?: ReactNode }) {
  const pathname = usePathname();
  const canAccessUsMarket = useContext(UsMarketAccessContext);
  const pages = PAGES.filter((page) => canAccessUsMarket || !page.href.startsWith("/us/"));
  const navMode = useTerminalStore((s) => s.navMode);
  if (navMode === "flight") {
    if (!Children.toArray(children).some((child) => child !== "")) return null;
    return (
      <div className="pgc-market-nav flex h-9 min-w-0 shrink-0 items-center gap-1 border-b border-hairline bg-panel px-2.5">
        {children}
      </div>
    );
  }
  return (
    <nav
      aria-label="市场研究"
      className="pgc-market-nav flex h-9 min-w-0 shrink-0 items-center gap-2 border-b border-hairline bg-panel px-2.5"
    >
      <details
        className="relative shrink-0 lg:hidden"
        onKeyDown={(event) => {
          if (event.key === "Escape") {
            event.currentTarget.open = false;
            event.currentTarget.querySelector("summary")?.focus();
          }
        }}
        onBlur={(event) => {
          if (!event.currentTarget.contains(event.relatedTarget)) event.currentTarget.open = false;
        }}
      >
        <summary
          aria-label="切换市场研究视图"
          className="flex h-8 cursor-pointer list-none items-center gap-1 border-b-2 border-optic px-1 text-xs font-semibold text-ink1 [&::-webkit-details-marker]:hidden"
        >
          <span className="max-[479px]:hidden">
            {pages.find((p) => p.href === pathname)?.label || "市场"}
          </span>
          <Layers3 size={13} className="min-[480px]:hidden" />
          <ChevronDown size={12} />
        </summary>
        <div className="absolute left-0 top-full z-50 mt-1 grid w-36 rounded-subtle border border-line-strong bg-panel p-1 shadow-lg">
          {pages.map(({ href, label, Icon }) => (
            <Link
              key={href}
              href={href}
              aria-current={pathname === href ? "page" : undefined}
              onClick={(e) => {
                e.currentTarget.closest("details")?.removeAttribute("open");
              }}
              className="inline-flex h-10 items-center gap-2 rounded-subtle px-3 text-xs text-ink2 hover:bg-subtle hover:text-ink1 aria-[current=page]:font-semibold aria-[current=page]:text-optic"
            >
              <Icon size={13} />
              {label}
            </Link>
          ))}
        </div>
      </details>
      <div className="hidden h-full shrink-0 items-center lg:flex">
        {pages.map(({ href, label, Icon }) => (
          <Link
            key={href}
            href={href}
            aria-current={pathname === href ? "page" : undefined}
            className={`inline-flex h-full items-center gap-1.5 whitespace-nowrap border-b-2 px-2 text-xs transition-colors xl:px-2.5 ${
              pathname === href
                ? "border-optic font-semibold text-ink1"
                : "border-transparent text-ink2 hover:text-ink1"
            }`}
          >
            <Icon size={13} />
            {label}
          </Link>
        ))}
      </div>
      {children && (
        <>
          <span aria-hidden className="h-4 w-px shrink-0 bg-[var(--line)]" />
          <div className="flex h-full min-w-0 flex-1 items-center justify-end gap-1">{children}</div>
        </>
      )}
    </nav>
  );
}
