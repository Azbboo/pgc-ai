import { positivePrice, roundedTacticalDraft, type TacticalDraft } from "./tacticalModel";

const entryLabels = "观察区间|低吸区间|入场区间|介入区间|关注区间|低吸位|观察位|入场位|触发位|买点|低吸价|观察价|入场价|触发价|介入价|承接位";
const stopLabels = "防守位|止损位|防守价|止损价|破位止损|防守线|止损线|失效位|止损|防守";
const targetLabels = "第一目标|目标位|目标价|止盈位|止盈价|压力目标|上看|目标|止盈";

// A unit or a malformed second bound invalidates the entire match, including numeric prefixes.
const price = String.raw`(\d{1,6}(?:\.\d+)?)(?![\d.]|,\d{3}|\s*[%％亿万股手天日周月年板倍家分点])`;
const separator = String.raw`\s*(?:元\s*)?[-~～至到—–]\s*`;
function labeled(labels: string, range = false) {
  const prefix = String.raw`\s*(?:[：:=]\s*)?(?:为|在|约|看至)?(?:\s*[【（\[(￥¥])?\s*`;
  const bounds = range ? "(?:" + separator + price + ")?" : "";
  return new RegExp("(?:" + labels + ")" + prefix + price + bounds + "(?!" + separator + "\\d)");
}

const entryPattern = labeled(entryLabels, true);
const stopPattern = labeled(stopLabels);
const targetPattern = labeled(targetLabels);

export function extractTacticalFromText(text: string, refPrice?: number | null): TacticalDraft | null {
  const plain = text.replace(/[*\x60_]/g, "").replace(/\s+/g, " ");
  const entry = entryPattern.exec(plain);
  const defense = stopPattern.exec(plain);
  const goal = targetPattern.exec(plain);
  if (!entry || !defense || !goal) return null;
  const low = Number(entry[1]), high = Number(entry[2] ?? entry[1]);
  const stop = Number(defense[1]), target = Number(goal[1]);
  if (positivePrice(refPrice) && (
    high < refPrice * 0.55 || low > refPrice * 1.65 || stop < low * 0.65 || target > high * 2.5
  )) return null;
  return roundedTacticalDraft({ low, high, stop, target });
}
