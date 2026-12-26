import type { QueryClient } from "@tanstack/react-query";
import { isReadOnlySession } from "@/lib/authSession";
import { api } from "@/lib/api";
import { requestOwner, requireRequestOwner } from "@/lib/httpClient";
import { publishMemberChange } from "@/lib/memberChanges";
import { researchNotesApi } from "@/lib/researchNotesApi";
import { tradingAgentApi } from "@/lib/tradingAgentApi";
import { changeTodayPlan, todayPlanQuery } from "@/lib/todayPlan";
import { validTicker } from "@/lib/routes";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { roundedTacticalDraft } from "@/components/workstation/tacticalModel";
import type { AdvisorActionCard, AdvisorMemoryPrompt } from "./advisorTypes";

export function activeMember() {
  const state = useTerminalStore.getState();
  const owner = requestOwner();
  const token = useAuthStore.getState().accessToken;
  if (
    isReadOnlySession(owner.user, token) ||
    !token ||
    !owner.user ||
    state.privacyMode ||
    state.hideResearch ||
    state.hideSymbols ||
    state.marketMode !== "CN_A"
  )
    throw Error("请核对账户和隐私设置");
  return { owner, token, user: owner.user };
}

export async function editHabit(client: QueryClient, input: AdvisorMemoryPrompt | string, turnId?: string) {
  const { owner, user, token } = activeMember();
  if (typeof input === "string") await tradingAgentApi.deleteMemory(input, token);
  else await tradingAgentApi.createMemory({ ...input, client_request_id: turnId }, token);
  requireRequestOwner(owner);
  publishMemberChange(user, "advisor");
  await client.invalidateQueries({ queryKey: ["advisor", user, "memories"] });
  requireRequestOwner(owner);
}

export async function applyAdvisorCard(client: QueryClient, card: AdvisorActionCard, here: boolean) {
  const { owner, user, token } = activeMember();
  const { name, symbol } = card;
  if (!validTicker(symbol, "CN_A")) throw Error("股票代码待核对");
  const check = () => {
    requireRequestOwner(owner);
    activeMember();
  };
  if (card.type === "add_plan" || card.type === "tactical_band") {
    const levels = roundedTacticalDraft(
      card.type === "add_plan"
        ? { low: card.strike_low, high: card.strike_high, stop: card.stop_price, target: card.target_price }
        : card
    );
    if (!levels) throw Error("请检查观察区间与止损目标");
    if (card.type === "tactical_band") {
      useTerminalStore
        .getState()
        .openTacticalSeed({ symbol, ...levels, sourceLabel: here ? "副驾驶点位" : "参谋点位", navigate: !here });
      return;
    }
    await changeTodayPlan(client, user, { kind: "add", body: { symbols: [symbol], origin_tag: "参谋建议" } });
    check();
    const latest = await client.fetchQuery({ ...todayPlanQuery(user, activeMember().token), staleTime: 0 });
    check();
    const row = latest.items.find((item) => item.symbol === symbol);
    if (!row?.watch_version || row.tier !== "watch" || row.needs_rejoin) throw Error("请前往预案核对");
    const receipt = await changeTodayPlan(client, user, {
      kind: "levels",
      symbol,
      body: { ...levels, expected_version: row.watch_version, ...(card.note ? { note: card.note } : {}) },
    });
    if (receipt.has_formal_plan) throw Error("请核对正式预案");
  } else if (card.type === "monitor_rule") {
    if (!Number.isFinite(card.threshold) || card.threshold <= 0) throw Error("提醒值待核对");
    if (card.stop_price != null) {
      if (card.rule_type !== "PRICE_ABOVE" && card.rule_type !== "PRICE_BELOW") throw Error("请核对提醒方向");
      if (!(card.stop_price > 0 && card.stop_price < card.threshold)) throw Error("防守价待核对");
      const { rules } = await api.savePricePair(token, {
        symbol,
        name,
        source: "sandbox",
        entry: card.threshold,
        entry_rule_type: card.rule_type,
        stop: card.stop_price,
      });
      check();
      useTerminalStore.getState().setMonitorRules(rules);
    } else {
      const rule = await api.createMonitorRule(token, {
        symbol,
        name,
        rule_type: card.rule_type,
        threshold: card.threshold,
        note: card.note || "参谋提醒",
      });
      check();
      const store = useTerminalStore.getState();
      store.setMonitorRules([rule, ...store.monitorRules.filter((item) => item.rule_id !== rule.rule_id)]);
    }
  } else if (card.type === "research_thesis") {
    const { title, thesis, counter, evidence } = card;
    const key = ["user", user, "notebook"];
    const book = await researchNotesApi.create(token, {
      symbol,
      title,
      thesis,
      counter,
      evidence,
      deadline: null,
    });
    check();
    await client.cancelQueries({ queryKey: key });
    check();
    client.setQueryData(key, book);
    void client.invalidateQueries({ queryKey: key });
    void client.invalidateQueries({ queryKey: ["research-events", user] });
    void client.invalidateQueries({ queryKey: ["user", user, "tracking-updates"] });
    publishMemberChange(user, "research");
  }
  requireRequestOwner(owner);
}
