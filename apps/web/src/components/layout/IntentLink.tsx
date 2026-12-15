"use client";

import Link from "next/link";
import type { ComponentProps } from "react";
import { useRoutePrefetch } from "@/hooks/useRoutePrefetch";

export function IntentLink({ href, ...props }: ComponentProps<typeof Link> & { href: string }) {
  const intent = useRoutePrefetch(href);
  return <Link {...props} href={href} prefetch={false} {...intent} />;
}
