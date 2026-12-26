import { isSubthemeCode, marketLabel, subthemeStageMeta } from "@/lib/crossMarketApi";
import { dayIsValid } from "@/components/theme/discoveryRoute";

type Row = Record<string, unknown>;

function object(value: unknown): Row {
  return typeof value === "object" && value && !Array.isArray(value) ? value as Row : {};
}

const rows = (value: unknown) => Array.isArray(value) ? value.map(object) : [];
const date = (value: unknown) => typeof value === "string" && dayIsValid(value) ? value : "";
const finite = (value: unknown) => typeof value === "number" && Number.isFinite(value) ? value : null;
const count = (value: unknown) => typeof value === "number" && Number.isSafeInteger(value) && value > 0 ? value : null;
const code = (value: unknown) => typeof value === "string" && value.trim().length <= 64 ? value.trim() : "";
const subtheme = (value: unknown) => isSubthemeCode(code(value)) ? code(value) : "";

export function readBriefMarkets(structured: unknown) {
  const us = object(object(structured).cross_market_us);
  const early = object(object(structured).early_ignition);
  const overseas = (["strong", "weak"] as const).flatMap((side) => rows(us[side]).flatMap((row) => {
    const name = marketLabel(row.subtheme_name);
    const one = finite(row.ret_1d);
    const five = finite(row.ret_5d);
    if (!name || (one == null && five == null)) return [];
    return [{ side, name, one, five, code: subtheme(row.subtheme_code), date: date(row.us_trade_date) }];
  }));
  const latent = rows(early.latent_directions).flatMap((row) => {
    const name = marketLabel(row.name);
    if (!name || (row.wave_label !== "一浪初动" && row.wave_label !== "二波重启")) return [];
    const stocks = rows(row.picks).map((p) => marketLabel(p.name)).filter(Boolean);
    return [{ name, stage: row.wave_label, stocks, code: code(row.code) }];
  });
  const themes = rows(early.subthemes).flatMap((row) => {
    const name = marketLabel(row.subtheme_name);
    const stage = row.stage === "EARLY_IGNITION" || row.stage === "FERMENTING"
      ? subthemeStageMeta(row.stage).label : marketLabel(row.stage_label);
    if (!name || !stage) return [];
    return [{ name, stage, code: subtheme(row.subtheme_code), hits: count(row.strategy_cluster_cnt) }];
  });
  const clusters = rows(early.strategy_clusters).flatMap((row) => {
    const name = marketLabel(row.cluster_name);
    const stocks = count(row.stock_count);
    if (!name || !stocks) return [];
    return [{ name, stocks, strategies: count(row.strategy_count), code: code(row.cluster_code) }];
  });
  return { overseas, latent, themes, clusters, day: date(early.trade_date), domestic: !!(latent.length || themes.length || clusters.length) };
}

export type BriefMarkets = ReturnType<typeof readBriefMarkets>;

export function stripMarketSections(markdown: string, summary: BriefMarkets) {
  if (!summary.overseas.length && !summary.domestic) return markdown;
  let skip = false;
  return markdown.split(/(?<=\n)/).filter((line) => {
    const title = line.trim();
    if (/^#{1,3}\s/.test(title)) {
      skip = (!!summary.overseas.length && title === "### 【隔夜美股板块风向】") ||
        (summary.domestic && title === "### 【细分初动与策略集群】");
    }
    return !skip;
  }).join("");
}
