"use client";

import { useState } from "react";
import { Crown, History, Ticket } from "lucide-react";
import { TrialControl } from "./TrialControl";
import { MembershipCodesTab } from "@/components/admin/MembershipCodesTab";
import { MembershipLedgerTab } from "@/components/admin/MembershipLedgerTab";
import { MembershipPlansTab } from "@/components/admin/MembershipPlansTab";

type MembershipTabKey = "plans" | "codes" | "ledger";

export function MembershipPanel() {
  const [activeTab, setActiveTab] = useState<MembershipTabKey>("plans");

  const tabs: Array<{ key: MembershipTabKey; label: string; icon: typeof Crown }> = [
    { key: "plans", label: "套餐权益矩阵", icon: Crown },
    { key: "codes", label: "兑换码与邀请码", icon: Ticket },
    { key: "ledger", label: "会员变动台账", icon: History },
  ];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-1 rounded-xl bg-subtle p-1 text-xs">
          {tabs.map((tab) => {
            const Icon = tab.icon;
            const active = activeTab === tab.key;
            return (
              <button
                aria-pressed={active}
                key={tab.key}
                type="button"
                onClick={() => setActiveTab(tab.key)}
                className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 font-medium transition-colors ${
                  active ? "bg-optic text-[var(--control-ink)] font-semibold" : "text-ink2 hover:text-ink1"
                }`}
              >
                <Icon className="h-3.5 w-3.5" />
                {tab.label}
              </button>
            );
          })}
        </div>
      </div>

      {activeTab === "plans" && <MembershipPlansTab />}
      {activeTab === "codes" && <><TrialControl /><MembershipCodesTab /></>}
      {activeTab === "ledger" && <MembershipLedgerTab />}
    </div>
  );
}
