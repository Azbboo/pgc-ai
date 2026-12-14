// All calculations below are confined to the nine bundled historical series or a manual exercise.
function quoteWindow(symbol) {
  const history = sample[symbol].rows.slice(-windowSize);
  const red = history.filter(d => d[5] > 0).length;
  const mean = history.reduce((a, r) => a + r[6], 0) / history.length;
  return { red, mean, history };
}

function compareTable(body, symbols) {
  const table = document.createElement("table");
  table.className = "comparison";
  const header = table.createTHead().insertRow();
  for (const text of ["股票","收盘","当日",windowSize + "日","上涨天数","日均成交额"]) {
    const th = document.createElement("th");
    th.scope = "col";
    th.textContent = text;
    header.append(th);
  }
  const tbody = table.createTBody();
  for (const s of symbols) {
    const { red, mean } = quoteWindow(s);
    const row = tbody.insertRow();
    if (s === selected) row.className = "current";
    const code = row.insertCell();
    code.append(button(name(s), () => { selected = s; go(3); }));
    const items = [last(s)[4].toFixed(2), pct(last(s)[5]), pct(perf(s)), red + " / " + windowSize, mean.toFixed(2) + " 亿"];
    items.forEach((v, i) => {
      const cell = row.insertCell();
      cell.textContent = v;
      if (i === 1 || i === 2) cell.className = color(i === 1 ? last(s)[5] : perf(s));
    });
  }
  const wrap = document.createElement("div");
  wrap.className = "compare-scroll";
  wrap.append(table);
  body.append(wrap);
}

function checkThesis(body, symbols) {
  const { red, mean, history } = quoteWindow(selected);
  const share = Math.round(red / windowSize * 100);
  const bottom = Math.min(...history.map(d => d[5]));
  const result = symbols.slice().sort((a,b) => perf(a)-perf(b));
  const gap = perf(selected) - perf(result[Math.floor(result.length / 2)]);
  const proof = name(selected) + " · " + last(selected)[0] + " · " + windowSize + " 日涨跌 " + pct(perf(selected)) +
    "，上涨 " + red + " 天，最低单日涨跌 " + pct(bottom) + "。";
  const panel = line(body, "副驾驶 · 本地规则核验", "仅引用离线日线样本，不连接模型。点击问题查看计算依据。");
  const answer = line(body, "判断依据", proof);
  function ask(title, text) {
    return button(title, () => {
      answer.querySelector("b").textContent = title;
      answer.querySelector("p").textContent = proof + " " + text;
      answer.scrollIntoView({ block: "nearest" });
    });
  }
  panel.append(ask("上涨有多连续？", "上涨天数占 " + share + "%。区间累计涨幅不能说明每一天都上涨。"),
    ask("成交能否印证？", "末日成交额 " + last(selected)[6].toFixed(2) + " 亿，同期日均 " + mean.toFixed(2) + " 亿。成交额无法单独证明资金流入。"),
    ask("挑战判断", "相对这 9 只股票的区间涨跌幅中位数，相差 " + gap.toFixed(2) + " 个百分点。样本经过筛选，无法据此判断全市场排名。"));
  answer.append(button("引用到笔记", () => {
    const text = answer.querySelector("p").textContent;
    if (!(notes[selected] || "").includes(text)) notes[selected] = [notes[selected], text].filter(Boolean).join("\n");
    go(3,1);
  }));
}

function auctionCheck(body) {
  const block = line(body, "开盘前核验 · 缺少竞价快照", "仅有日线，无法从收盘金额还原 09:25 的成交额或封单。");
  for (const label of ["09:15–09:20 委托变化", "09:20–09:25 未匹配量", "09:25 竞价成交确认"]) {
    const detail = document.createElement("details");
    const title = document.createElement("summary");
    title.textContent = label;
    const reason = document.createElement("p");
    reason.textContent = "缺少对应时点的记录。本项不参与排序，也不会产生提醒。";
    detail.append(title, reason);
    block.append(detail);
  }
  block.append(button("返回候选列表", () => go(2)), button("查看日线", () => go(0)));
}

function optionsTrial(body) {
  if (!tab) {
    const panel = line(body, "暂无合约快照", "离线样本没有期权报价，暂时不能核对到期日、成交或持仓量。");
    panel.append(button("手动推演", () => go(6,1)));
    return;
  }
  const panel = line(body, "到期盈亏演练 · 仅假设", "单腿买方，金额为美元。仅计算到期内在价值，按每张 100 股换算，未计费用。");
  const form = document.createElement("div");
  form.className = "hypothesis";
  const side = document.createElement("select");
  side.setAttribute("aria-label", "合约类型");
  side.append(new Option("看涨 Call","1"),new Option("看跌 Put","-1"));
  form.append(side);
  const fields = ["行权价", "每股权利金", "到期标的价"].map(text => {
    const label = document.createElement("label");
    label.textContent = text;
    const field = document.createElement("input");
    field.type = "number"; field.min = "0"; field.step = "any"; field.placeholder = "手动输入";
    label.append(field); form.append(label);
    return field;
  });
  const output = document.createElement("output");
  panel.append(form, output);
  form.oninput = () => {
    const [strike,cost,spot] = fields.map(f => f.valueAsNumber);
    const value = (Math.max(0,(spot-strike)*Number(side.value))-cost)*100;
    if (!(strike > 0 && cost > 0 && spot >= 0 && Number.isFinite(value))) {
      output.textContent = "请输入正数行权价及权利金，到期标的价不能为负。";
      output.className = "";
      return;
    }
    output.textContent = "每张到期盈亏 $" + value.toFixed(2);
    output.className = color(value);
  };
  form.oninput();
}

function drawOverlays(chart, series, legend, all) {
  const days = all.slice(-windowSize);
  const css = getComputedStyle(document.body);
  const colors = [css.getPropertyValue("--blue"), document.body.classList.contains("light") ? "#976111" : "#f59e0b"];
  series.priceScale().applyOptions({ scaleMargins: { top: .08, bottom: .27 } });
  const values = [5,10].map((n,i) => {
    const curve = chart.addLineSeries({ color: colors[i], lineWidth: 1, lastValueVisible: false, priceLineVisible: false });
    const points = all.map(([time], j) => {
      if (j + 1 < n) return { time };
      return { time, value: all.slice(j-n+1,j+1).reduce((total,r) => total + r[4],0) / n };
    }).slice(-windowSize);
    curve.setData(points);
    return points;
  });
  const amount = chart.addHistogramSeries({priceScaleId:"amount",lastValueVisible:false,priceLineVisible:false});
  amount.priceScale().applyOptions({scaleMargins:{top:.81,bottom:.02}});
  amount.setData(days.map(d => ({
    time:d[0], value:d[6], color:css.getPropertyValue(d[4] >= d[1] ? "--red" : "--green").trim() + "99",
  })));
  const current = idx => {
    const d = days[idx];
    legend.replaceChildren();
    for (const [i, n] of [5,10].entries()) {
      const item = document.createElement("span");
      item.textContent = n + "日均线 " + (values[i][idx].value?.toFixed(2) ?? "—");
      item.style.color=colors[i];
      legend.append(item);
    }
    const stamp = document.createElement("span");
    stamp.textContent = d[0].slice(5) + " · 成交额 " + d[6].toFixed(2) + " 亿";
    legend.append(stamp);
  };
  current(days.length-1);
  chart.subscribeCrosshairMove(event => {
    const idx = days.findIndex(d => d[0] === event.time);
    current(idx < 0 ? days.length - 1 : idx);
  });
}
