import { roleLabel } from "./themeDiscovery";

function roleColor(role: string) {
  if (role === "前排领涨") return "bg-up";
  if (role === "容量中军") return "bg-optic";
  if (role === "强势助攻") return "bg-gold";
  if (role === "炸板警示" || role === "午后跟风") return "bg-purpleWarn";
  return "bg-ink2";
}

export function ConstituentRole({ role }: { role?: string }) {
  const label = roleLabel(role);
  return (
    <span className="inline-flex items-center gap-1 whitespace-nowrap rounded border border-hairline px-1.5 py-0.5 text-[10px] font-medium text-ink1">
      <span aria-hidden className={`size-[5px] shrink-0 rounded-full ${roleColor(label)}`} />
      {label}
    </span>
  );
}
