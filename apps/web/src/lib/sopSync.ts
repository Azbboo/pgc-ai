import { api } from "@/lib/api";
import { useTerminalStore } from "@/stores/useTerminalStore";

/** Update `sopPicks` in Zustand and immediately persist to the user's backend risk book. */
export async function persistSopPicks(accessToken: string, nextPicks: string[]): Promise<boolean> {
  const st = useTerminalStore.getState();
  st.setSopFields({ sopPicks: nextPicks });
  try {
    const updated = await api.saveRiskBook(accessToken, {
      sop_regime: st.sopRegime,
      sop_theme: st.sopTheme,
      sop_picks: nextPicks,
      slots: st.slots,
      trade_logs: st.tradeLogs,
    });
    st.applyRiskBook(updated);
    return true;
  } catch {
    return false;
  }
}
