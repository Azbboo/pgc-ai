export interface OptionTermEntry {
  term: string;
  cnTitle: string;
  summary: string;
}

export const US_OPTION_GLOSSARY: Record<string, OptionTermEntry> = {
  Call: {
    term: "Call",
    cnTitle: "看涨期权",
    summary: "赋予买方在到期日前以行权价买入标的资产的权利，标的上涨时价值上升。",
  },
  Put: {
    term: "Put",
    cnTitle: "看跌期权",
    summary: "赋予买方在到期日前以行权价卖出标的资产的权利，标的下跌或波动放大时常走强。",
  },
  IV: {
    term: "IV",
    cnTitle: "隐含波动率",
    summary: "由当前期权价格反推的市场预期年化波动率，IV 越高表示期权权利金越贵。",
  },
  IVR: {
    term: "IVR",
    cnTitle: "隐含波动率分位",
    summary: "当前 IV 在过去一年高低区间中所处百分位（0–100%），高于 50% 常意味着期权偏贵。",
  },
  Delta: {
    term: "Delta",
    cnTitle: "方向敏感度",
    summary: "标的价格每变动 1 美元时，期权理论价格的变动幅度；也可近似衡量到期实值概率。",
  },
  Gamma: {
    term: "Gamma",
    cnTitle: "加速度敏感度",
    summary: "标的价格每变动 1 美元时 Delta 的变化速度，平值临近到期合约的 Gamma 最大。",
  },
  Theta: {
    term: "Theta",
    cnTitle: "时间价值损耗",
    summary: "其他条件不变时每经过一天期权理论价格的衰减额，买方通常为负、卖方通常为正。",
  },
  Vega: {
    term: "Vega",
    cnTitle: "波动率敏感度",
    summary: "隐含波动率每上升或下降 1 个百分点时，期权理论价格对应的变化金额。",
  },
  OI: {
    term: "OI",
    cnTitle: "未平仓合约数",
    summary: "截至上一交易日尚未平仓了结的存量合约张数，反映资金沉淀与关键行权价博弈厚度。",
  },
  GEX: {
    term: "GEX",
    cnTitle: "伽马敞口分布",
    summary: "按持仓和敏感度估算的对冲敞口，正负号取决于模型对持仓方向的假设。",
  },
  "0DTE": {
    term: "0DTE",
    cnTitle: "末日期权（当日到期）",
    summary: "剩余到期时间为 0 天的超短期期权，时间损耗极快且日内杠杆弹性极高。",
  },
  "Max Pain": {
    term: "Max Pain",
    cnTitle: "最大痛点价位",
    summary: "按返回的未平仓量估算，到期内在价值之和最小的行权价。",
  },
  ITM: {
    term: "ITM",
    cnTitle: "实值期权",
    summary: "具有内在价值的合约（看涨行权价低于现价，或看跌行权价高于现价）。",
  },
  ATM: {
    term: "ATM",
    cnTitle: "平值期权",
    summary: "行权价最接近当前标的现货价的合约，时间价值与 Gamma 敏感度通常最高。",
  },
  OTM: {
    term: "OTM",
    cnTitle: "虚值期权",
    summary: "仅包含时间价值、内在价值为零的合约，权利金更便宜但需要更大方向波动才能获利。",
  },
  DTE: {
    term: "DTE",
    cnTitle: "剩余到期天数",
    summary: "距离该期权合约正式到期结算日剩余的自然日天数。",
  },
  Last: {
    term: "Last",
    cnTitle: "最近成交价",
    summary: "最近一笔已知成交的价格，成交时间可能早于当前盘口。",
  },
  Spread: {
    term: "Spread",
    cnTitle: "买卖价差",
    summary: "有效卖一价减买一价。缺少一侧或盘口倒挂时不计算。",
  },
  Bid: {
    term: "Bid",
    cnTitle: "买一价",
    summary: "当前盘口买方愿意出价买入该期权合约的最高挂单价。",
  },
  Ask: {
    term: "Ask",
    cnTitle: "卖一价",
    summary: "当前盘口卖方愿意挂单卖出该期权合约的最低要价。",
  },
  Mid: {
    term: "Mid",
    cnTitle: "买卖中间价",
    summary: "买一价与卖一价的算术中值，常用于衡量流动合约的公允成交参考价。",
  },
  Vol: {
    term: "Vol",
    cnTitle: "当日成交量",
    summary: "当前交易日累计成交张数。成交量超过未平仓量也不能单独判断开仓方向。",
  },
  Sweep: {
    term: "Sweep",
    cnTitle: "跨市场扫单",
    summary: "买方或卖方为追求极速成交同时吃掉多个交易所盘口挂单的主动激进成交标记。",
  },
  Block: {
    term: "Block",
    cnTitle: "大宗成交",
    summary: "单笔成交张数或名义权利金显著高于普通散单的机构级协议大单。",
  },
};

export const REQUIRED_US_OPTION_TERMS = [
  "Call",
  "Put",
  "IV",
  "IVR",
  "Delta",
  "Gamma",
  "Theta",
  "Vega",
  "OI",
  "GEX",
  "0DTE",
  "Max Pain",
  "ITM",
  "ATM",
  "OTM",
] as const;

export function getOptionTermEntry(term: string): OptionTermEntry | null {
  return US_OPTION_GLOSSARY[term] ?? null;
}
