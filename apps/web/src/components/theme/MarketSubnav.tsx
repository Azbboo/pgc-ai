"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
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
  return (
    <nav
      aria-label="市场研究"
      className="flex h-10 shrink-0 items-center justify-between gap-1 rounded-[var(--desk-round)] bg-panel px-2"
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
          className="flex h-8 cursor-pointer list-none items-center gap-1 rounded-xl bg-optic/10 px-2 text-xs font-semibold text-optic [&::-webkit-details-marker]:hidden"
        >
          <span className="max-[359px]:hidden">
            {PAGES.find((p) => p.href === pathname)?.label || "市场"}
          </span>
          <Layers3 size={15} className="min-[360px]:hidden" />
          <ChevronDown size={12} />
        </summary>
        <div className="absolute left-0 top-full z-50 mt-1 grid w-36 rounded-2xl bg-panel p-1.5 shadow-2xl ring-1 ring-hairline">
          {PAGES.map(({ href, label, Icon }) => (
            <Link
              key={href}
              href={href}
              aria-current={pathname === href ? "page" : undefined}
              onClick={(e) => {
                e.currentTarget.closest("details")?.removeAttribute("open");
              }}
              className="inline-flex h-10 items-center gap-2 rounded-xl px-3 text-xs hover:bg-subtle aria-[current=page]:text-optic"
            >
              <Icon size={15} />
              {label}
            </Link>
          ))}
        </div>
      </details>
      <div className="hidden h-full min-w-0 items-center gap-0.5 overflow-x-auto lg:flex">
        {PAGES.map(({ href, label, Icon }) => (
          <Link
            key={href}
            href={href}
            aria-current={pathname === href ? "page" : undefined}
            className="inline-flex h-8 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-xl px-1.5 text-xs font-medium text-ink2 transition-colors hover:text-ink1 aria-[current=page]:bg-optic/10 aria-[current=page]:text-optic sm:px-3 sm:text-[13px]"
          >
            <Icon className="hidden sm:block" size={15} />
            {label}
          </Link>
        ))}
      </div>
      {children}
    </nav>
  );
}
