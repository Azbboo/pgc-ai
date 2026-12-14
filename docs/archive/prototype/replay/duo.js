(() => {
  "use strict";

  const styles = `
    .duo-stage { height:100%; min-height:0; display:grid; grid-template-rows:auto minmax(0,1fr) auto;
      container-type:inline-size; color:var(--text); text-align:left; isolation:isolate }
    .duo-stage .duo-head { display:flex; align-items:baseline; justify-content:space-between; flex-wrap:wrap;
      gap:6px 12px; padding:8px 14px 14px; font-size:13px }
    .duo-stage .duo-dates { color:var(--muted); white-space:nowrap; font-size:12px }
    .duo-stage .duo-lead { min-height:28px; display:flex; align-items:baseline; gap:5px; color:var(--muted); white-space:nowrap }
    .duo-stage .duo-lead strong { font-size:14px; font-weight:600 }
    .duo-stage .duo-number { font-family:var(--mono); font-variant-numeric:tabular-nums }
    .duo-stage .duo-lead b { color:var(--text); font-size:21px; font-weight:600 }
    .duo-stage .duo-plot { position:relative; min-width:0; min-height:0 }
    .duo-stage .duo-host, .duo-stage .duo-gap { position:absolute; inset:0; overflow:hidden }
    .duo-stage .duo-gap { pointer-events:none }
    .duo-stage .duo-grid { display:grid; padding:14px 14px 10px; row-gap:12px; align-items:center;
      grid-template-columns:minmax(0,1.35fr) repeat(3,minmax(0,1fr)); text-align:right; white-space:nowrap;
      font-size:13px; line-height:1.4 }
    .duo-stage .duo-label { font-size:12px; color:var(--muted) }
    .duo-stage .duo-stock { display:flex; align-items:center; gap:8px; text-align:left }
    .duo-stage .duo-key { width:16px; height:3px; border-radius:2px; flex:none }
    .duo-stage .duo-stock strong { font-size:13px; letter-spacing:0; font-weight:600; color:var(--text);
      overflow:hidden; text-overflow:ellipsis }
    .duo-stage .duo-code { font:11px var(--mono); color:var(--muted) }
    .duo-stage .duo-first { text-align:left }
    @container (max-width:570px) {
      .duo-stage .duo-code { display:none }
      .duo-stage .duo-head { padding:4px 7px 10px; flex-direction:column; gap:3px }
      .duo-stage .duo-grid { padding:10px 7px 6px; font-size:12px; row-gap:8px }
      .duo-stage .duo-key { width:10px }
      .duo-stage .duo-stock { gap:5px }
      .duo-stage .duo-stock strong { font-size:12px }
    }
    @container (max-width:350px) {
      .duo-stage .duo-grid { font-size:11px }
      .duo-stage .duo-label { font-size:11px }
    }
  `;

  function node(root, tag, cls, text) {
    const child = document.createElement(tag);
    child.className = cls;
    if (text != null) child.textContent = text;
    root.appendChild(child);
    return child;
  }

  const number = (v) => (Math.abs(v) < 0.005 ? 0 : v).toFixed(2);
  const pct = (v) => (v >= .005 ? "+" : "") + number(v) + "%";
  const mmdd = (v) => typeof v === "object"
    ? [v.month, v.day].map(n => String(n).padStart(2, "0")).join("/")
    : String(v).slice(5, 10).replace("-", "/");

  function relative(rows) {
    let high = rows[0][4], worst = 0;
    return rows.map(([time, , , , close]) => {
      high = Math.max(high, close);
      worst = Math.min(worst, (close / high - 1) * 100);
      return { time, close, worst, value: (close / rows[0][4] - 1) * 100 };
    });
  }

  // Fill the space between observations only. The split within a crossing
  // segment is geometric, never an additional price or trading date.
  function gapOverlay(canvas, chart, pairs) {
    const times = chart.timeScale();
    const w = times.width(), h = canvas.parentElement.clientHeight - times.height();
    if (!w || !h) return;
    const density = window.devicePixelRatio || 1;
    canvas.style.width = w + "px";
    canvas.style.height = h + "px";
    canvas.width = Math.round(w * density);
    canvas.height = Math.round(h * density);
    const ctx = canvas.getContext("2d");
    ctx.scale(density, density);
    const points = pairs[0].data.map(({ time, value }, i) => ({
      x: times.timeToCoordinate(time),
      a: pairs[0].line.priceToCoordinate(value),
      b: pairs[1].line.priceToCoordinate(pairs[1].data[i].value),
    }));
    const fill = (p, q) => {
      const tone = pairs[p.a + q.a <= p.b + q.b ? 0 : 1].color;
      const edge = ctx.createLinearGradient(0, 0, 0, h);
      edge.addColorStop(0, tone + "42");
      edge.addColorStop(1, tone + "0b");
      ctx.fillStyle = edge;
      ctx.beginPath();
      ctx.moveTo(p.x, p.a); ctx.lineTo(q.x, q.a);
      ctx.lineTo(q.x, q.b); ctx.lineTo(p.x, p.b);
      ctx.closePath(); ctx.fill();
    };
    for (let i = 1; i < points.length; i++) {
      const p = points[i-1], q = points[i];
      if (![p.x, p.a, p.b, q.x, q.a, q.b].every(Number.isFinite)) continue;
      const start = p.a - p.b, end = q.a - q.b;
      if (start * end < 0) {
        const ratio = start / (start - end);
        const y = p.a + (q.a - p.a) * ratio;
        const mid = {x: p.x + (q.x - p.x) * ratio, a:y, b:y};
        fill(p, mid); fill(mid, q);
      } else fill(p, q);
    }
    const end = points[points.length - 1];
    if (![end.x, end.a, end.b].every(Number.isFinite)) return;
    for (const [idx, y] of [end.a,end.b].entries()) {
      ctx.beginPath();
      ctx.arc(end.x, y, 7, 0, Math.PI*2);
      ctx.fillStyle = pairs[idx].color + "42";
      ctx.fill();
    }
  }

  window.drawReplayDuo = function drawReplayDuo(el, ctx) {
    const { rows, otherRows, theme, onPick } = ctx;
    const span = [5,10,20].includes(ctx.span) ? ctx.span : 10;
    const start = Math.max(0, rows.length - 1 - span);
    const a = rows.slice(start), b = otherRows.slice(start);
    if (a.length < 2 || a.length !== b.length || a.some((row, i) =>
        row[0] !== b[i][0] || ![row[4], b[i][4]].every(n => Number.isFinite(n) && n > 0))) {
      const text = node(el, "p", "duo-empty", "这段时间缺少可比收盘价，请换一组股票或缩短区间。");
      return () => text.remove();
    }

    const light = theme === "light";
    const pairs = [
      { name:ctx.name, code:ctx.symbol, data:relative(a), color:light ? "#7252cf" : "#beafff" },
      { name:ctx.otherName, code:ctx.otherSymbol, data:relative(b), color:light ? "#0076a8" : "#58cafd" },
    ];
    const stage = node(el, "div", "duo-stage");
    node(stage, "style", "", styles);
    const head = node(stage, "div", "duo-head");
    const lead = node(head, "div", "duo-lead");
    const leader = node(lead, "strong", "");
    const description = node(lead, "span", "");
    const spread = node(lead, "b", "duo-number");
    const unit = node(lead, "span", "");
    const dates = node(head, "span", "duo-dates duo-number");
    const plot = node(stage, "div", "duo-plot");
    const tint = node(plot, "canvas", "duo-gap");
    tint.setAttribute("aria-hidden", "true");
    const host = node(plot, "div", "duo-host");
    const grid = node(stage, "div", "duo-grid");
    const period = node(grid, "span", "duo-label duo-first");
    for (const label of ["区间涨跌", "最大回撤", "收盘价"]) node(grid, "span", "duo-label", label);
    for (const p of pairs) {
      const legend = node(grid, "div", "duo-stock");
      node(legend, "span", "duo-key").style.background = p.color;
      node(legend, "strong", "", p.name);
      node(legend, "span", "duo-code", p.code.split(".")[0]);
      p.gain = node(grid, "span", "duo-number");
      p.drawdown = node(grid, "span", "duo-number");
      p.price = node(grid, "span", "duo-number");
    }
    const last = a.length - 1;
    let current = -1;
    function update(i) {
      if (i === current) return;
      current = i;
      const delta = pairs[0].data[i].value - pairs[1].data[i].value;
      const winner = pairs[delta >= 0 ? 0 : 1];
      const equal = Math.abs(delta) < .005;
      leader.textContent = equal ? (i ? "两股涨跌相当" : "共同起点") : winner.name;
      leader.style.color = equal ? "var(--text)" : winner.color;
      description.textContent = equal ? "" : "领先";
      spread.textContent = equal ? "" : number(Math.abs(delta));
      unit.textContent = equal ? "" : "个百分点";
      dates.textContent = mmdd(a[0][0]) + " — " + mmdd(a[i][0]) + "  ·  收盘";
      period.textContent = i === 0 ? "基准日" : i + " 个交易日";
      for (const p of pairs) {
        const {value, close, worst} = p.data[i];
        p.gain.textContent = pct(value);
        p.gain.style.color = Math.abs(value) < .005 ? "var(--text)" : value > 0 ? "var(--up)" : "var(--down)";
        p.drawdown.textContent = pct(worst);
        p.price.textContent = number(close);
      }
    }
    update(last);
    const css = getComputedStyle(stage);
    const api = window.LightweightCharts;
    const chart = api.createChart(host, {
      width:host.clientWidth, height:host.clientHeight,
      layout:{ background:{type:api.ColorType.Solid,color:"transparent"}, textColor:css.getPropertyValue("--muted").trim(),
        fontFamily:css.getPropertyValue("--mono").trim(), fontSize:11 },
      grid:{ vertLines:{visible:false}, horzLines:{color:light ? "#dce3ee" : "#ffffff0e"} },
      crosshair:{mode:api.CrosshairMode.Normal, horzLine:{visible:false,labelVisible:false},
        vertLine:{color:light ? "#62718d80" : "#e0eaff77", width:1, labelVisible:false}},
      handleScroll:false, handleScale:false,
      localization:{locale:"zh-CN", timeFormatter:mmdd},
      rightPriceScale:{ borderVisible:false, scaleMargins:{top:.11,bottom:.13}},
      timeScale:{ borderVisible:false, tickMarkFormatter:mmdd, rightOffset:0, minBarSpacing:1 },
    });
    for (const p of pairs) {
      p.line = chart.addLineSeries({
        color:p.color, lineWidth:2, priceLineVisible:false, lastValueVisible:false,
        pointMarkersVisible:true, pointMarkersRadius:2.4, crosshairMarkerRadius:5,
        priceFormat:{ type:"custom", minMove:.01, formatter:v => Number(v.toFixed(2)) + "%" },
      });
      p.line.setData(p.data.map(({time,value}) => ({time,value})));
    }
    pairs[0].line.createPriceLine({price:0, color:light ? "#65729470" : "#a9b9ce66",
      lineWidth:1, lineStyle:api.LineStyle.Dashed, axisLabelVisible:false});
    const index = e => e.time == null ? -1 : Math.round(Number(e.logical));
    const follow = e => {
      const i = index(e);
      update(i >= 0 && i <= last ? i : last);
    };
    const pick = e => {
      const i = index(e);
      if (i >= 0 && i <= last) onPick(start + i);
    };
    chart.subscribeCrosshairMove(follow);
    chart.subscribeClick(pick);
    let frame;
    const paint = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => gapOverlay(tint, chart, pairs));
    };
    const resize = () => {
      if (!host.clientWidth || !host.clientHeight) return;
      chart.resize(host.clientWidth, host.clientHeight, true);
      chart.timeScale().setVisibleLogicalRange({from:-.24,to:last+.24});
      paint();
    };
    const watcher = new ResizeObserver(resize);
    watcher.observe(host);
    chart.timeScale().subscribeSizeChange(paint);
    resize();
    return () => {
      watcher.disconnect();
      chart.timeScale().unsubscribeSizeChange(paint);
      cancelAnimationFrame(frame);
      chart.unsubscribeCrosshairMove(follow);
      chart.unsubscribeClick(pick);
      chart.remove();
      stage.remove();
    };
  };
})();
