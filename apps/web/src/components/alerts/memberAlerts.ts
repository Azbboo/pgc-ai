"use client";

import { useEffect } from "react";
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ApiAlertAction, ApiAlertSettings, ApiPreferenceChange } from "@pgc-ai/api-contract";
import { publishMemberChange } from "@/lib/memberChanges";
import type { CheckInterval } from "./checkWindows";
import type { MonitorRule } from "@/types/terminal";
import { request } from "@/lib/httpClient";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";

export type Market = ApiAlertAction["market"];
export type Settings = Required<ApiAlertSettings>;
export type Policy = {
  revision:number; settings:Settings; market:Market; quiet_until:string|null;
  away_from:string|null; away_until:string|null;
};
export type View = "all" | "away" | "unread" | "later" | "priority";
export type InboxItem = {
  underlying_symbol?:string;triggered_at?:string;market_time?:string;is_delayed?:boolean;delay_minutes?:number;
  id:string; priority:1|2|3|4; subject?:string; sector?:string; level?:string; day?:string; symbol:string; name:string; rule_id?:string;
  job_id?:string;report_revision?:number|null;
  message:string; rule_type:string; threshold?:number; source:string;
  live_price?:number; live_pct?:number; live_vol?:number;
  plan_id?:string; plan_version?:string; field?:string; scenario?:string;
  first_at:string; last_at:string; hits:number; feedback?:string|null;
  read:boolean; snoozed:boolean; snooze_until?:string|null;
};
type Summary = {policy:Policy; unread:number; as_of:string};
export type Coverage = {
  intervals?:CheckInterval[]; scope?:string; expected:number; limited:boolean; minutes:number; days:number; unconfirmed_calendar:boolean;
  additional:number;legacy:boolean;
  rules:Array<Pick<MonitorRule,"symbol"|"name"|"rule_type"|"threshold"> & {
    checks?:string; plan:boolean; seen:number; latest:string|null; first_gap:string|null;changed:boolean;
  }>;
};
type Page = Summary & {items:InboxItem[]; cursor?:string|null; away_total:number;
  coverage?:Coverage;away_counts?:Partial<Record<1|2|3|4,number>>};
export type Configuration = Omit<ApiPreferenceChange,"revision"|"market">;
export type Action = Omit<ApiAlertAction,"market">;

export function useMember() {
  const user = useAuthStore(s=>s.authUser?.user_id);
  const token = useAuthStore(s=>s.accessToken);
  const hidden = useTerminalStore(s=>s.privacyMode || s.hideSymbols || s.hideResearch);
  return { user, token, enabled: !!token && !!user && !hidden && user !== "user-demo-trader" };
}

export function useAlertSummary(market:Market) {
  const {user,token,enabled} = useMember();
  return useQuery({
    queryKey:["member-inbox",user,market,"summary"],
    queryFn:({signal})=>request<Summary>("/monitor/inbox?count_only=true&market="+market,{token,signal}),
    staleTime:15_000, gcTime:0, enabled, retry:false, refetchOnWindowFocus:true,
    refetchInterval:enabled ? 60_000 : false,
  });
}

export function useInbox(market:Market, view:View) {
  const {user,token,enabled} = useMember();
  const cache = useQueryClient();
  const key = ["member-inbox",user,market];
  const inbox = useInfiniteQuery({
    queryKey:[...key,"items",view],
    initialPageParam:"",
    queryFn:({pageParam,signal})=>request<Page>("/monitor/inbox?market="+market+"&view="+view+
      (pageParam ? "&cursor="+pageParam : ""),{token,signal}),
    getNextPageParam:page=>page.cursor ?? undefined, staleTime:10_000, gcTime:0, enabled, retry:false,
    refetchInterval:enabled ? 60_000 : false,
  });
  const main = inbox.data?.pages[0];
  const policy = main?.policy;
  const received = inbox.dataUpdatedAt;
  useEffect(()=>{
    if(!enabled||!main||!received)return;
    const summaryKey=["member-inbox",user,market,"summary"];
    const {policy,as_of,unread}=main;
    if((cache.getQueryState(summaryKey)?.dataUpdatedAt??0)<=received){
      cache.setQueryData<Summary>(summaryKey,{policy,as_of,unread},{updatedAt:received});
    }
  },[cache,enabled,received,user,market,main]);
  const change = useMutation({
    mutationFn:(input:Configuration|Action) => {
      if (!enabled || !policy || useAuthStore.getState().authUser?.user_id !== user) throw Error("登录已失效");
      const event = "event_ids" in input;
      const body = event ? {...input,market} : {...input,market,revision:policy.revision};
      return request(event ? "/monitor/inbox/actions" : "/monitor/preferences",{
        method:"POST",token,body:JSON.stringify(body),
      });
    },
    retry:false,
    onSuccess:()=>publishMemberChange(user,"alerts"),
    onSettled:()=>Promise.all([
      cache.invalidateQueries({queryKey:key}),
      market==="US" && cache.invalidateQueries({queryKey:["us-night",user]}),
    ]),
  });
  const items = Array.from(new Map((inbox.data?.pages.flatMap(p=>p.items) ?? []).map(r=>[r.id,r])).values());
  return {inbox,main,items,policy,change,user};
}

export function localTime(raw?:string|null) {
  if (!raw || !Number.isFinite(Date.parse(raw))) return "时间待核";
  return new Intl.DateTimeFormat("zh-CN",{timeZone:"Asia/Shanghai",hour12:false,month:"2-digit",day:"2-digit",
    hour:"2-digit",minute:"2-digit",second:"2-digit"}).format(new Date(raw));
}

export function allowsInterruption(frame:{priority?:number;interrupt?:boolean;market?:string;is_delayed?:boolean},hidden:boolean,market:Market) {
  return !hidden && !frame.is_delayed && (frame.market??"CN_A") === market && frame.interrupt === true &&
    (frame.priority === 1 || frame.priority === 2);
}
