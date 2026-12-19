import { client, info, state, stock, user, view } from "./advisorFixtures";
import { expect, it, vi } from "vitest";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { Reply } from "@/components/workstation/CopilotReply";
import { readDiagnosis } from "@/components/workstation/copilotStream";
import { tradingAgentApi } from "@/lib/tradingAgentApi";
import { AdvisorControlStrip } from "../AdvisorControlStrip";
import { AdvisorThinkingBlock } from "../AdvisorThinkingBlock";
import { AdvisorDebateCards } from "../AdvisorDebateCards";
import { AdvisorDegradedBanner } from "../AdvisorDegradedBanner";
import { AdvisorActionCards } from "../AdvisorActionCards";
import { lenses, readable, type AdvisorThoughtState } from "../advisorTypes";
import { ApiError } from "@/lib/httpClient";
import * as changes from "@/lib/memberChanges";
import * as writes from "../advisorWrites";

it("切换四个视角与并行会诊，仅向非遮挡会员展示已加载的个人资料", () => {
  const onLens = vi.fn(),
    onDeep = vi.fn();
  const render = (member: boolean) =>
    view(
      <AdvisorControlStrip
        lens="balanced"
        onLens={onLens}
        deepConsult={false}
        onDeep={onDeep}
        authenticated={member}
        badges={["actual", "plan"]}
      />
    );
  const { html, click } = render(true);
  expect(html).toContain("已接入持仓 · 今日预案");
  for (const [lens, [label]] of Object.entries(lenses)) {
    click(label);
    expect(onLens).toHaveBeenLastCalledWith(lens);
  }
  click("深度多空会诊");
  expect(onDeep).toHaveBeenCalledWith(true);
  expect(render(false).html).not.toContain("已接入");
  for (const key of ["hideResearch", "hideSymbols", "privacyMode"]) {
    useTerminalStore.setState({ ...useTerminalStore.getInitialState(), [key]: true });
    expect(render(true).html).not.toContain("已接入");
  }
});
it("折叠区保留核验步骤、思考、缺数状态和来源时间", () => {
  const { html } = view(<AdvisorThinkingBlock state={state} busy />);
  expect(html).toMatch(
    /<details.*<summary.*正在核对资金.*已核验.*日线.*资料不足.*公告.*核对承接与量能.*2026-12-11 08:11.*公告.*新订单/
  );
});
it("降级展示客观快照并直接重试", () => {
  const retry = vi.fn();
  const { html, click } = view(<AdvisorDegradedBanner info={info} retry={retry} />);
  expect(html).toMatch(/响应超时.*<details.*基础数据速览.*2026-12-11.*10.8.*25%/);
  click("重试");
  expect(retry).toHaveBeenCalledOnce();
});
it("主裁判定独立展示，会诊另需双方真实论据", () => {
  const show = (s: AdvisorThoughtState) => view(<AdvisorDebateCards state={s} />).html;
  expect(show(state)).toMatch(/临界观察.*跌破前低.*多头主攻视角.*承接充足.*空头风控反证.*动能下降/);
  for (const html of [
    show({ ...state, deepConsult: false }),
    show({ ...state, debateViews: state.debateViews?.slice(1) }),
  ]) {
    expect(html).toMatch(/立场判定.*临界观察.*触发价位.*放量.*失效证伪.*跌破前低.*反方风险.*业绩预亏/);
    expect(html).not.toMatch(/多头主攻视角|空头风控反证/);
  }
  expect(show({ ...state, deepConsult: false, verdict: undefined })).toBe("");
  expect(show({ ...state, verdict: undefined })).toMatch(/多头主攻视角.*空头风控反证/);
  expect(show({ ...state, degraded: info })).toBe("");
});
it.each(["该股已有正式预案，请先核对价位", "本月额度已用完（8/8）"])(
  "行动卡展示业务原因 %s，隐藏异常细节",
  async (title) => {
    const fail = vi.spyOn(writes, "applyAdvisorCard").mockRejectedValueOnce(new ApiError(title, 409));
    const click = () => view(<AdvisorActionCards state={state} turnId="warn" here />).click("+ 加入今日预案");
    click();
    const toast = useTerminalStore.getState().pushToast;
    await vi.waitFor(() => expect(toast).toHaveBeenCalledWith({ title, tone: "warn" }));
    fail.mockRejectedValueOnce(new Error("请求失败 https://unit.invalid/path"));
    click();
    await vi.waitFor(() =>
      expect(toast).toHaveBeenLastCalledWith({ title: "预案未完整同步，请到今日预案核对", tone: "warn" })
    );
  }
);
it("所有卡片只经点击确认，忽略不请求，习惯保存和删除调用本人接口", async () => {
  const save = vi.spyOn(writes, "applyAdvisorCard").mockResolvedValue();
  const fetcher = vi.fn(async () => Response.json({ memory_id: "m", deleted: true }));
  vi.stubGlobal("fetch", fetcher);
  const render = (id = "one") => view(<AdvisorActionCards state={state} turnId={id} here />);
  render("ignored").click("忽略");
  expect(render("ignored").html).not.toContain("确认记住");
  expect(fetcher).not.toHaveBeenCalled();
  expect(save).not.toHaveBeenCalled();
  ["+ 加入今日预案", "落图战术带", "设盯盘提醒", "存为研究论点"].forEach((label, i) => {
    render("action" + i).click(label);
    expect(save).toHaveBeenNthCalledWith(i + 1, client, state.actionCards?.[i], true);
  });
  render().click("确认记住");
  await vi.waitFor(() => expect(fetcher).toHaveBeenCalledOnce());
  expect(fetcher).toHaveBeenCalledWith(
    expect.stringMatching(/trading-agent\/memories$/),
    expect.objectContaining({
      method: "POST",
      body: JSON.stringify({ ...state.memoryPrompts?.[0], client_request_id: "one" }),
    })
  );
  await tradingAgentApi.deleteMemory("m", "local");
  expect(fetcher).toHaveBeenLastCalledWith(
    expect.stringMatching(/memories\/m$/),
    expect.objectContaining({ method: "DELETE" })
  );
  useTerminalStore.setState({ privacyMode: true });
  expect(render().html).toContain("已暂停保存");
  expect(render().html).not.toContain("<button");
  useTerminalStore.setState({ privacyMode: false });
  useAuthStore.getState().clearAuth();
  expect(render().html).toContain("登录后确认建议");
});
it("落图只填草稿，价格失序与遮挡状态阻断操作", async () => {
  const seed = vi.fn();
  useTerminalStore.setState({ openTacticalSeed: seed });
  const band = { ...stock, type: "tactical_band" as const, low: 9, high: 10, stop: 8, target: 12 };
  await expect(writes.applyAdvisorCard(client, { ...band, stop: 10 }, true)).rejects.toThrow();
  expect(seed).not.toHaveBeenCalled();
  await writes.applyAdvisorCard(client, band, true);
  expect(seed).toHaveBeenCalledWith(expect.objectContaining({ symbol: stock.symbol, navigate: false }));
  useTerminalStore.setState({ hideResearch: true });
  await expect(writes.applyAdvisorCard(client, band, true)).rejects.toThrow();
  expect(seed).toHaveBeenCalledOnce();
});
it("确认后按版本补齐价位，单价与双价走对应提醒入口，研究只刷新本人笔记", async () => {
  const replies = [
    {},
    { items: [{ ...stock, tier: "watch", watch_version: "v1" }] },
    { has_formal_plan: false },
    { rule_id: "single" },
    { rules: [{ rule_id: "pair" }] },
    { rules: [{ rule_id: "below" }] },
    { notes: [{ title: "新论点" }] },
  ];
  const fetcher = vi.fn(async (_url: string, _init: RequestInit) => Response.json(replies.shift()));
  vi.stubGlobal("fetch", fetcher);
  const cards = state.actionCards!;
  await writes.applyAdvisorCard(client, cards[0], true);
  await writes.applyAdvisorCard(client, cards[2], true);
  expect(useTerminalStore.getState().monitorRules[0].rule_id).toBe("single");
  await writes.applyAdvisorCard(
    client,
    { ...stock, type: "monitor_rule", rule_type: "PRICE_ABOVE", threshold: 10, stop_price: 9 },
    true
  );
  expect(useTerminalStore.getState().monitorRules[0].rule_id).toBe("pair");
  await writes.applyAdvisorCard(
    client,
    { ...stock, type: "monitor_rule", rule_type: "PRICE_BELOW", threshold: 10, stop_price: 9 },
    true
  );
  for (const [i, direction] of ["PRICE_ABOVE", "PRICE_BELOW"].entries()) {
    expect(JSON.parse(String(fetcher.mock.calls[4 + i][1].body))).toMatchObject({
      entry: 10,
      stop: 9,
      entry_rule_type: direction,
    });
  }
  const publish = vi.spyOn(changes, "publishMemberChange");
  const keys = [
    ["research-events", "a", stock.symbol],
    ["user", "a", "tracking-updates"],
  ];
  for (const key of keys) client.setQueryData(key, []);
  const other = ["research-events", "b", stock.symbol];
  client.setQueryData(other, []);
  await writes.applyAdvisorCard(client, cards[3], true);
  expect(publish).toHaveBeenCalledWith("a", "research");
  for (const key of keys) expect(client.getQueryState(key)?.isInvalidated).toBe(true);
  expect(client.getQueryState(other)?.isInvalidated).toBe(false);
  expect(client.getQueryData(["user", "a", "notebook"])).toEqual({ notes: [{ title: "新论点" }] });
  const calls = fetcher.mock.calls;
  expect(calls.map(([url]) => url.split("/api/v1")[1])).toEqual([
    "/plans/today-desk/quick-add",
    "/plans/today-desk",
    "/plans/today-desk/600410.SH/levels",
    "/monitor/rules",
    "/monitor/price-pair",
    "/monitor/price-pair",
    "/user/research-notes?include_shared=false",
  ]);
  expect(JSON.parse(String(calls[2][1].body))).toMatchObject({
    expected_version: "v1",
    stop: 8,
    low: 9,
    high: 10,
    target: 12,
  });
});

it("关闭重开同一轮仍记住进行中、成功与忽略状态，切号或退出清空", async () => {
  const waiting = Promise.withResolvers<void>();
  const apply = vi.spyOn(writes, "applyAdvisorCard").mockReturnValue(waiting.promise);
  const create = vi
    .spyOn(tradingAgentApi, "createMemory")
    .mockResolvedValue({ ...state.memoryPrompts![0], memory_id: "saved" });
  const mount = (id = "same") => view(<AdvisorActionCards state={state} turnId={id} />);
  const old = mount();
  const duplicate = mount();
  old.click("设盯盘提醒");
  duplicate.click("设盯盘提醒");
  expect(mount().html).toContain("处理中");
  expect(apply).toHaveBeenCalledOnce();
  waiting.resolve();
  await vi.waitFor(() => expect(mount().html).toContain("已设盯盘提醒"));
  mount().click("确认记住");
  await vi.waitFor(() => expect(mount().html).toContain("已记住"));
  expect(mount().html).not.toContain("确认记住");
  expect(create).toHaveBeenCalledOnce();
  expect(create.mock.calls[0][0]).toMatchObject({ client_request_id: "same" });
  mount("ignore").click("忽略");
  expect(mount("ignore").html).not.toContain("确认记住");
  expect(mount("different").html).toContain("确认记住");
  useAuthStore.getState().setAuth({ ...user, user_id: "b" }, "other");
  expect(mount().html).toContain("确认记住");
  expect(mount().html).not.toContain("已设盯盘提醒");
  useAuthStore.getState().clearAuth();
  useAuthStore.getState().setAuth(user, "new");
  expect(mount().html).toContain("确认记住");
  expect(mount("ignore").html).toContain("确认记住");
});

it("习惯保存和删除成功才通知本人其他页签，失败与切号不通知", async () => {
  const publish = vi.spyOn(changes, "publishMemberChange");
  const draft = state.memoryPrompts![0];
  const create = vi.spyOn(tradingAgentApi, "createMemory").mockResolvedValue({ ...draft, memory_id: "m" });
  const remove = vi.spyOn(tradingAgentApi, "deleteMemory").mockResolvedValue({ deleted: true });
  await writes.editHabit(client, draft);
  await writes.editHabit(client, "m");
  expect(publish.mock.calls).toEqual([
    ["a", "advisor"],
    ["a", "advisor"],
  ]);
  remove.mockRejectedValueOnce(new Error("保存失败"));
  await expect(writes.editHabit(client, "m")).rejects.toThrow();
  create.mockImplementationOnce(async () => {
    useAuthStore.getState().setAuth({ ...user, user_id: "b" }, "next");
    return { ...draft, memory_id: "new" };
  });
  await expect(writes.editHabit(client, draft)).rejects.toThrow();
  expect(publish).toHaveBeenCalledTimes(2);
});

it("增量、最终正文、复盘、判定和建议统一使用中文，保留证券行业名", async () => {
  const jargon = "日内 LIVE 跟踪，Rolling 20D 区间，Stage 3，SLOT，D3，Treemap，JWT，工程，IGNITE/BLEED/LAGGARD";
  const natural = "建筑工程 机械工程 工程机械 水利工程 装饰工程 化学工程 园林工程 中铁工程 土木工程";
  const banned = /\b(?:LIVE|Rolling 20D|Stage 3|SLOT|D3|Treemap|JWT|IGNITE|BLEED|LAGGARD)\b|工程/i;
  expect(readable(natural)).toBe(natural);
  const stream = new Response(
    [{ delta: "日内 LI" }, { delta: jargon.slice(5) }, { done: { reply: jargon } }]
      .map((v) => "data: " + JSON.stringify(v) + "\n\n")
      .join("") + "data: [DONE]\n\n"
  );
  const updates: string[] = [];
  await readDiagnosis(stream.body!, (text) => updates.push(text));
  expect(updates.slice(-2)).toEqual([readable(jargon), readable(jargon)]);
  const msg = {
    id: "review",
    role: "assistant" as const,
    agent: "参谋",
    ts: "15:30",
    content: jargon,
    verdict: { ...state.verdict!, trigger: jargon },
  };
  const reply = view(<Reply msg={msg} source="大模型" inProgress={false} latest name="复盘" />);
  const card = view(
    <AdvisorActionCards
      turnId="terms"
      state={{
        actionCards: [
          { ...stock, type: "research_thesis", title: jargon, thesis: jargon, counter: jargon, evidence: jargon },
        ],
      }}
    />
  );
  for (const html of [reply.html, card.html, ...updates.slice(-2)]) {
    expect(html).not.toMatch(banned);
    expect(html).toMatch(/盘中实时.*近20日滚动.*第三阶段.*席位.*图表.*热力图.*登录凭证.*点火.*回落.*补涨/);
  }
});
