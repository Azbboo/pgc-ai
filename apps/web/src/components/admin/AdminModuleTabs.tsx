"use client";

import { Suspense, type ReactNode } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { UnderlineTabs } from "@/components/shared/UnderlineTabs";

export interface AdminModuleTab<T extends string = string> {
  key: T;
  label: string;
  icon?: ReactNode;
  render: () => ReactNode;
}

export function resolveAdminTab<T extends string>(
  raw: string | null | undefined,
  validKeys: readonly T[],
  defaultKey: T
): T {
  const normalized = (raw ?? "").trim();
  if (normalized && (validKeys as readonly string[]).includes(normalized)) {
    return normalized as T;
  }
  return defaultKey;
}

interface AdminModuleTabsProps<T extends string> {
  ariaLabel: string;
  defaultTab: T;
  tabs: readonly AdminModuleTab<T>[];
}

function AdminModuleTabsView<T extends string>({
  ariaLabel,
  activeKey,
  tabs,
  onSelect,
}: {
  ariaLabel: string;
  activeKey: T;
  tabs: readonly AdminModuleTab<T>[];
  onSelect: (key: T) => void;
}) {
  const activeTab = tabs.find((item) => item.key === activeKey) ?? tabs[0];
  return (
    <div className="min-w-0 space-y-4">
      <div className="border-b border-hairline">
        <UnderlineTabs
          ariaLabel={ariaLabel}
          activeKey={activeTab.key}
          onChange={onSelect}
          items={tabs.map(({ key, label, icon }) => ({ key, label, icon }))}
        />
      </div>
      <div role="tabpanel" aria-label={activeTab.label} className="min-w-0">
        {activeTab.render()}
      </div>
    </div>
  );
}

function AdminModuleTabsClient<T extends string>({
  ariaLabel,
  defaultTab,
  tabs,
}: AdminModuleTabsProps<T>) {
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const validKeys = tabs.map((item) => item.key);
  const activeKey = resolveAdminTab(searchParams.get("tab"), validKeys, defaultTab);

  const handleSelect = (nextKey: T) => {
    if (nextKey === activeKey) return;
    const params = new URLSearchParams();
    params.set("tab", nextKey);
    router.replace(`${pathname}?${params.toString()}`, { scroll: false });
  };

  return (
    <AdminModuleTabsView
      ariaLabel={ariaLabel}
      activeKey={activeKey}
      tabs={tabs}
      onSelect={handleSelect}
    />
  );
}

export function AdminModuleTabs<T extends string>(props: AdminModuleTabsProps<T>) {
  return (
    <Suspense
      fallback={
        <AdminModuleTabsView
          ariaLabel={props.ariaLabel}
          activeKey={props.defaultTab}
          tabs={props.tabs}
          onSelect={() => {}}
        />
      }
    >
      <AdminModuleTabsClient {...props} />
    </Suspense>
  );
}
