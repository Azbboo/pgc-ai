"use client";

import { Megaphone, UsersRound } from "lucide-react";
import { AdminKolWorkspace } from "@/components/admin/AdminKolWorkspace";
import { AdminModuleTabs, type AdminModuleTab } from "@/components/admin/AdminModuleTabs";
import { AnnouncementsPanel } from "@/components/admin/AnnouncementsPanel";

type ContentTab = "announcements" | "kol";

const TABS: readonly AdminModuleTab<ContentTab>[] = [
  {
    key: "announcements",
    label: "站内公告",
    icon: <Megaphone size={14} />,
    render: () => <AnnouncementsPanel />,
  },
  {
    key: "kol",
    label: "选手维护",
    icon: <UsersRound size={14} />,
    render: () => <AdminKolWorkspace />,
  },
];

export default function AdminContentPage() {
  return <AdminModuleTabs ariaLabel="内容与选手运营栏目" defaultTab="announcements" tabs={TABS} />;
}
