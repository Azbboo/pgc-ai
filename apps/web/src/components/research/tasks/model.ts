import type { ResearchEvent,ResearchPreferences } from "@/lib/researchNotesApi";
import type { Scope as Carry } from "@/stores/researchBridge";
import type { Ref } from "../library/client";
import { exact,get,post } from "../library/client";

export const styles = {general:"综合",fast:"超短",leader:"龙头",trend:"趋势",industry:"产业",quant:"量化",risk:"风险",custom:"自定义"};
export const depths = {auto:"自动",quick:"快速",standard:"标准",deep:"深度"};
export const engines = {rules:"规则核验",platform:"平台模型",personal:"个人模型"};
export const frequency = {once:"单次",close:"收盘后",hourly:"每小时",daily:"每天",weekly:"每周"};
export const endings = {limit:"达到次数上限",new_event:"出现新披露",matched:"入选个人方法名单",data_gap:"发现资料缺口"};
export const roles = {market:"市场",industry:"产业",company:"公司",capital:"资金",quant:"量价",events:"情报",risk:"风险"};
export const status = {queued:"排队中",running:"核查中",paused:"已暂停",completed:"已完成",blocked:"需处理",failed:"未交付",cancelled:"已取消",expired:"已截止"};
export const actions = {create:"确认创建",edit:"调整任务",pause:"暂停",resume:"恢复",start:"开始核验",deliver:"交付报告",defer:"延期",
  cancel:"终止任务",expired:"截止",failed:"未交付",blocked:"等待处理",retry:"重试"};
export const issues = {
  calendar:"下一交易日待确认，收盘任务已暂停安排。可待日历更新后重试。",
  window:"截止前没有可用的收盘时段，请延长结束时间。",
  owner_paused:"个人服务授权有变化，请修改并重新确认任务。",
  evidence:"资料核对未完成。",prepare:"未能准备本次核验。",quote:"本次计价不可用。",
  no_service:"研究服务尚未配置或暂不可用，可选择规则核验。",source_changed:"引用的资料或授权已变化，请重新选择。",budget:"已达到任务费用上限。",
  platform_limit:"平台本期额度不足，稍后再试或切换规则核验。",hour:"当前小时剩余额度不足。",day:"本日剩余额度不足。",
  price_changed:"服务或计价已调整，请重新确认。",unavailable:"计量或研究服务暂不可用。",lease:"本轮执行超时，原记录已保留。",inference:"未取得可核对的模型回答。",
  delivery:"报告未成功保存，请重试。",inactive:"账户已暂停。",deadline:"到达截止时间。",waiting_close:"等待当天有效收盘。",
  new_event:"出现新披露。",matched:"符合个人方法。",limit:"本期已完成。",data_gap:"发现资料缺口。",released:"已释放预留。",
};
export type Depth=keyof typeof depths;
export type Provider=keyof typeof engines;
type State=keyof typeof status;
export type Control="pause"|"resume"|"cancel"|"retry";
export type Scope={
  symbols:string[];question:string;excerpt:string;source:string;period:string;adjustment:string;from_day:string|null;to_day:string|null;
  depth:Depth;style:keyof typeof styles;framework:string;provider:Provider;challenge:boolean;output:"summary"|"detailed";
  materials:Ref[];memories:Ref[];method:Ref|null;follow:Ref|null;basis:"current"|"frozen";
};
export type Proposal={scope:Scope;frequency:keyof typeof frequency;starts:string|null;expires:string;limit:number;budget:number;notify:"inbox"|"silent";stop:keyof typeof endings};
export type Estimate={
  first_at?:string|null;ticket:string;depth:Depth;roles:(keyof typeof roles)[];cost:number;maximum:number;remaining:number|null;issue:keyof typeof issues|null;
  symbols:{symbol:string;name:string;covered:boolean}[];
  materials:{title:string;revision:number;truncated:boolean;excerpt:string}[];memories:string[];method:string|null;issues:string[];
  hour_reset:string|null;day_reset:string|null;from_day:string|null;day:string|null;cutoff:string;events:number;covered:number;reuse:(Ref&{at:string})|null;
};
export type Job=Ref&{proposal:Proposal;status:State;issue:keyof typeof issues|null;finished:number;spent:number;cost:number;
  scheduled_at:string;expires_at:string;created_at:string;updated_at:string};
export type Detail=Job&{
  actions:{revision:number;at:string;action:keyof typeof actions;status:State;proposal?:Proposal;cost:number;finished:number;issue:keyof typeof issues|null}[];
  bills:{created_at:string;updated_at:string;status:"held"|"pending"|"refund"|"released"|"delivered";reserved:number;settled:number;provider:Provider}[];
};
export type PairedObservation={
  symbol:string;name:string;topic:string;opposed:boolean;first:string;second:string;
};
export type Report=Ref&{
  scope:Scope;captured_at:string;recorded_at:string;cost:number;provider:Provider;depth:Depth;
  analysis:{comparisons?:PairedObservation[];summary:string;coverage:number;frame:string;counter:string[];gaps:string[];questions:string[];
    roles:{role:keyof typeof roles;title:string;facts:string[];checks:string[];gaps:string[]}[]};
  evidence:{
    day:string|null;start:string|null;until:string;from_news:string;events:ResearchEvent[];event_count:number;hits:string[];issues:string[];
    quotes:{symbol:string;name:string;close?:number;pct?:number|null;change5?:number;change20?:number;flow?:number;observed:number;sessions:number}[];
    materials:(Ref&{title:string;source:string;excerpt:string;truncated:boolean})[];
    memories:(Ref&{content:string;confirmed_at:string})[];method:(Ref&{title:string})|null;
  };
  model:null|{conclusion:string;reasons:string[];counter:string[];missing:string[];sources:{index:number;source:string;text:string;when:string|null}[]};
};

export const jobs={
  list:(offset:number,signal:AbortSignal)=>get<Job[]>("/jobs?offset="+offset,signal),
  detail:(key:string,signal:AbortSignal,before?:number)=>get<Detail>("/jobs/"+key+(before?"?before="+before:""),signal),
  report:(ref:Ref,signal:AbortSignal)=>get<Report>("/jobs/"+ref.key+"/reports?revision="+ref.revision,signal),
  estimate:(p:Proposal)=>post<Estimate>("/jobs/estimate",p),
  submit:(ref:Ref,proposal:Proposal,ticket:string)=>post<Job>("/jobs",{...exact(ref),proposal,ticket,confirmed:true}),
  control:(ref:Ref,action:Control)=>post<Job>("/jobs/control",{...exact(ref),action,confirmed:true}),
};

export function seed(carry:Carry|null,current:string,prefs?:ResearchPreferences):Proposal {
  return {
    scope:{symbols:carry?.symbols??(current?[current]:[]),question:carry?.question??"",source:carry?.source??"",
      period:carry?.period??"",adjustment:carry?.adjustment??"",excerpt:carry?.excerpt??"",
      from_day:carry?.fromDay??null,to_day:carry?.toDay??null,depth:carry?.intent??prefs?.depth??"auto",
      style:prefs?.style??"general",framework:prefs?.framework??"",provider:"rules",challenge:!!carry?.challenge,
      output:"summary",materials:[],memories:[],method:null,follow:carry?.follow??null,basis:"current"},
    frequency:"once",starts:null,expires:new Date(Date.now()+86400_000).toISOString(),
    limit:1,budget:0,notify:"inbox",stop:"limit",
  };
}

export function local(iso:string|null) {
  if(!iso||!Number.isFinite(Date.parse(iso)))return "";
  return new Date(Date.parse(iso)+8*3600_000).toISOString().slice(0,16);
}
export const asISO=(value:string)=>value?value+":00+08:00":"";
export function invalid(p:Proposal){
  const q=p.scope;
  if(!q.symbols.length||q.symbols.length>12||new Set(q.symbols).size!==q.symbols.length)return "请选择 1 到 12 只股票。";
  if(!q.question.trim()||q.question.length>2000||q.excerpt.length>2000)return "请输入问题，问题与引用分别最多 2,000 字。";
  if(q.style==="custom"&&!q.framework.trim())return "请补充自定义研究框架。";
  if(q.from_day&&(!q.to_day||q.to_day<q.from_day))return "请核对选区起点和截止日。";
  if(q.from_day&&q.to_day&&Date.parse(q.to_day)-Date.parse(q.from_day)>365*86400_000)return "选区最长为 365 天。";
  if((q.to_day||q.basis==="frozen")&&p.frequency!=="once")return "固定的历史资料仅支持单次研究。";
  if(!p.expires||!Number.isFinite(Date.parse(p.expires))||(p.starts&&!Number.isFinite(Date.parse(p.starts)))||Date.parse(p.expires)<=Math.max(Date.now(),p.starts?Date.parse(p.starts):0))return "截止时间应晚于开始和当前时间。";
  if(!Number.isInteger(p.limit)||p.limit<1||p.limit>365)return "总次数应为 1 到 365 次。";
  if(!Number.isInteger(p.budget)||p.budget<0||p.budget>100000)return "总费用上限应为 0 到 100,000 点的整数。";
  if(!q.method&&p.stop==="matched")return "请先选择本人已启用的方法。";
  return "";
}
