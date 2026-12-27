"use client";

import { Crown, History, Ticket, Users } from "lucide-react";
import { AdminModuleTabs, type AdminModuleTab } from "@/components/admin/AdminModuleTabs";
import { MembershipCodesTab } from "@/components/admin/MembershipCodesTab";
import { MembershipLedgerTab } from "@/components/admin/MembershipLedgerTab";
import { MembershipPlansTab } from "@/components/admin/MembershipPlansTab";
import { TrialControl } from "@/components/admin/TrialControl";
import { UsersPanel } from "@/components/admin/UsersPanel";

type UsersTab = "users" | "plans" | "codes" | "ledger";

const TABS: readonly AdminModuleTab<UsersTab>[] = [
  {
    key: "users",
    label: "用户账号",
    icon: <Users size={14} />,
    render: () => <UsersPanel />,
  },
  {
    key: "plans",
    label: "套餐权益",
    icon: <Crown size={14} />,
    render: () => <MembershipPlansTab />,
  },
  {
    key: "codes",
    label: "兑换码",
    icon: <Ticket size={14} />,
    render: () => (
      <div className="space-y-4">
        <TrialControl />
        <MembershipCodesTab />
      </div>
    ),
  },
  {
    key: "ledger",
    label: "会员台账",
    icon: <History size={14} />,
    render: () => <MembershipLedgerTab />,
  },
];

export default function AdminUsersPage() {
  return <AdminModuleTabs ariaLabel="用户与商业会员栏目" defaultTab="users" tabs={TABS} />;
}
