import { useTerminalStore } from "@/stores/useTerminalStore";
import { editBook } from "@/lib/bookEdits";

/** Change only the symbols the user just selected, even when another window is open. */
export async function persistSopPicks(
  accessToken: string,
  add: string[],
  remove: string[] = []
): Promise<boolean> {
  try {
    if (!(await editBook(accessToken, { kind: "picks", add, remove }))) return false;
    const st = useTerminalStore.getState();
    if (remove.some((symbol) => st.sopPicks.includes(symbol))) {
      st.setSopFields({ sopPicks: st.sopPicks.filter((symbol) => !remove.includes(symbol)) });
    }
    return true;
  } catch {
    return false;
  }
}
