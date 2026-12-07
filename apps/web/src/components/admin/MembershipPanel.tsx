"use client";

import { useState } from "react";
import { Crown, History, Ticket } from "lucide-react";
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
        <div>
          <h1 className="text-lg font-bold text-ink1">会员套餐与卡密中心</h1>
          <p className="text-xs text-ink2">管理三档会员权益配额、批量发行与作废卡密、追踪不可变变动台账</p>
        </div>
        <div className="flex items-center gap-1 rounded-lg border border-hairline bg-panel p-1 text-xs">
          {tabs.map((tab) => {
            const Icon = tab.icon;
            const active = activeTab === tab.key;
            return (
              <button
                key={tab.key}
                type="button"
                onClick={() => setActiveTab(tab.key)}
                className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 font-medium transition-colors ${
                  active ? "bg-optic text-slate-950 font-semibold" : "text-ink2 hover:text-ink1"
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
      {activeTab === "codes" && <MembershipCodesTab />}
      {activeTab === "ledger" && <MembershipLedgerTab />}
    </div>
  );
}
