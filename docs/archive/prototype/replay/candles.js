/* Price, turnover and annotations share a single time scale. No future rows are read. */
(() => {
  const px = n => Math.round(n) + "px";
  const price = n => Number.isFinite(n) ? n.toFixed(2) : "—";
  const amount = n => Number.isFinite(n) && n >= 0 ? price(n) + " 亿" : "—";
  const shortDate = d => d.slice(5).replace("-", "/");
  const clamp = (n, lo, hi) => Math.max(lo, Math.min(hi, n));

  function observations(rows) {
    const points = [];
    rows.forEach((row, sourceIndex) => {
      if (!Array.isArray(row)) return;
      const [time, open, high, low, close, , turnover] = row;
      if (typeof time !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(time) ||
          !Number.isFinite(Date.parse(time)) || time <= points.at(-1)?.time ||
          ![open, high, low, close].every(v => Number.isFinite(v) && v > 0) ||
          low > Math.min(open, close) || high < Math.max(open, close)) return;
      const avg = n => {
        if (sourceIndex + 1 < n) return null;
        const sample = rows.slice(sourceIndex - n + 1, sourceIndex + 1);
        if (!sample.every(r => Number.isFinite(r?.[4]) && r[4] > 0)) return null;
        return sample.reduce((sum, r) => sum + r[4], 0) / n;
      };
      points.push({ time, open, high, low, close, turnover, sourceIndex, avg5: avg(5), avg10: avg(10) });
    });
    return points;
  }

  function add(parent, tag, css, text = "") {
    const node = document.createElement(tag);
    node.style.cssText = css;
    node.textContent = text;
    parent.append(node);
    return node;
  }

  function pair(parent, name, color) {
    const group = add(parent, "span", "display:flex;align-items:baseline;gap:0.45em;white-space:nowrap");
    add(group, "span", "font-size:.92em;color:" + (color || "var(--muted)"), name);
    return add(group, "b", "font:550 1em var(--mono);font-variant-numeric:tabular-nums;color:var(--text)");
  }

  window.drawReplayCandles = function drawReplayCandles(el, ctx) {
    const rows = observations(ctx.rows || []);
    const root = add(el, "div", "width:100%;height:100%;min-height:0;display:flex;flex-direction:column;overflow:hidden");
    const LC = window.LightweightCharts;
    if (!LC || !rows.length) {
      add(root, "div", "margin:auto;color:var(--muted);font-size:13px", LC ? "所选日期暂无日线" : "图表暂时不可用");
      return () => root.remove();
    }

    const light = ctx.theme === "light";
    const tokens = getComputedStyle(el);
    const token = (key, fallback) => tokens.getPropertyValue("--" + key).trim() || fallback;
    const rise = token("up", "#F23645");
    const fall = token("down", "#089981");
    const accent = token("accent", "#85CCFF");
    const muted = token("muted", light ? "#536681" : "#92A6BD");
    const blue = light ? "#007BB6" : "#38BDF8";
    const amber = light ? "#A46000" : "#F59E0B";
    const mono = token("mono", '"JetBrains Mono",monospace');
    const dateIndex = new Map(rows.map((r, i) => [r.time, i]));
    const last = rows.length - 1;
    const header = add(root, "div", "display:flex;align-items:center;justify-content:space-between;gap:3px;padding:0 10px;flex:none");
    const date = add(header, "time", "color:var(--text);font:550 1em var(--mono);white-space:nowrap");
    const fields = ["开", "高", "低", "收"].map(label => pair(header, label));
    const host = add(root, "div", "position:relative;min-height:0;flex:1 1 0;outline-offset:-2px;outline-color:var(--accent)");
    host.tabIndex = 0;
    host.setAttribute("role", "group");
    host.setAttribute("aria-label", ctx.name + "历史日线。方向键选择日期，回车回到这一天。");
    const mount = add(host, "div", "position:absolute;inset:0");
    const overlay = add(host, "div", "position:absolute;inset:0;pointer-events:none;z-index:2;overflow:hidden");
    const strip = add(overlay, "div", "position:absolute;left:0;right:0;height:26px;display:flex;align-items:center;gap:1.3em;padding:0 10px;border-top:1px solid var(--line);background:var(--panel)");
    // The main scale extends below the candles. Its price ticks have no
    // meaning in the turnover band, which has an independent hidden scale.
    const axisCover = add(overlay, "div", "position:absolute;right:0;background:var(--panel)");
    const money = pair(strip, "成交额");
    const avg5 = ctx.averages && pair(strip, "5日线", blue);
    const avg10 = ctx.averages && pair(strip, "10日线", amber);
    money.parentElement.style.marginRight = "auto";
    let hover = last;
    let compact = false;
    function show(i) {
      hover = i;
      const r = rows[i];
      date.dateTime = r.time;
      date.textContent = compact ? shortDate(r.time) : r.time.replaceAll("-", "/");
      fields.forEach((f, n) => {
        const value = [r.open, r.high, r.low, r.close][n];
        f.textContent = price(value);
        f.style.color = n !== 3 || r.close === r.open ? "var(--text)" : r.close > r.open ? rise : fall;
      });
      money.textContent = amount(r.turnover);
      if (ctx.averages) {
        avg5.textContent = price(r.avg5);
        avg10.textContent = price(r.avg10);
      }
    }

    const guide = { color: muted, width: 1, style: LC.LineStyle.Dashed, labelBackgroundColor: light ? "#455871" : "#364D68" };
    const chart = LC.createChart(mount, {
      width: Math.max(host.clientWidth, 1), height: Math.max(host.clientHeight, 1),
      layout: { background: { color: "transparent" }, fontFamily: mono, textColor: muted, fontSize: 11 },
      grid: {
        vertLines: { color: light ? "#2639590A" : "#ABCDFF0C" },
        horzLines: { color: light ? "#26395912" : "#ABCDFF13" },
      },
      localization: { locale: "zh-CN", dateFormat: "yyyy/MM/dd" },
      rightPriceScale: { borderVisible: false, scaleMargins: { top: 0.12, bottom: 0.35 } },
      timeScale: {
        borderVisible: false, timeVisible: false, fixLeftEdge: true, fixRightEdge: true,
        minBarSpacing: 2, tickMarkFormatter: d => typeof d === "string" ? shortDate(d) :
          String(d.month).padStart(2, "0") + "/" + String(d.day).padStart(2, "0"),
      },
      crosshair: { mode: LC.CrosshairMode.Normal, horzLine: guide, vertLine: guide },
      handleScale: false, handleScroll: false,
    });
    const candles = chart.addCandlestickSeries({
      upColor: rise, downColor: fall, wickUpColor: rise, wickDownColor: fall,
      borderVisible: false, priceLineWidth: 1, priceLineStyle: LC.LineStyle.Dotted,
    });
    candles.setData(rows.map(({ time, open, high, low, close }) => ({ time, open, high, low, close })));
    const volume = chart.addHistogramSeries({
      priceScaleId: "amount", lastValueVisible: false, priceLineVisible: false,
    });
    const hasAmount = r => Number.isFinite(r.turnover) && r.turnover >= 0;
    volume.setData(rows.map(r => hasAmount(r) ? {
      time: r.time, value: r.turnover, color: r.close >= r.open ? rise : fall,
    } : { time: r.time }));
    if (ctx.averages) {
      for (const [field, color] of [["avg5", blue], ["avg10", amber]]) {
        const line = chart.addLineSeries({
          color, lineWidth: 1, lastValueVisible: false, priceLineVisible: false, crosshairMarkerRadius: 2,
        });
        line.setData(rows.map(r => r[field] == null ? { time: r.time } : { time: r.time, value: r[field] }));
      }
    }
    const axis = chart.timeScale();
    const labels = [];
    function marker(row, field, series, color, title) {
      const text = add(overlay, "div", "position:absolute;display:none;align-items:center;gap:5px;white-space:nowrap;font-size:11px;color:" + color);
      const stem = add(text, "i", "display:block;position:relative;width:13px;height:1px;background:currentColor");
      const dot = add(stem, "i", "position:absolute;width:5px;height:5px;top:-2px;border-radius:50%;background:currentColor");
      add(text, "span", "", title);
      add(text, "b", "font:550 11px var(--mono)", field === "turnover" ? amount(row[field]) : price(row[field]));
      labels.push({ row, field, series, text, dot });
    }
    if (ctx.marks) {
      marker(rows.reduce((a, b) => a.high > b.high ? a : b), "high", candles, muted, "最高");
      marker(rows.reduce((a, b) => a.low < b.low ? a : b), "low", candles, muted, "最低");
      const amounts = rows.filter(hasAmount);
      if (amounts.some(r => r.turnover > 0)) {
        marker(amounts.reduce((a, b) => a.turnover > b.turnover ? a : b), "turnover", volume, amber, "成交峰值");
      }
    }

    let frame = 0;
    let disposed = false;
    let priceHeight = 0;
    let stripTop = 0;
    function placeMarkers() {
      const width = axis.width();
      axisCover.style.width = px(host.clientWidth - width);
      axisCover.style.top = px(stripTop + 25);
      axisCover.style.bottom = px(axis.height());
      for (const { row, field, series, text, dot } of labels) {
        const x = axis.timeToCoordinate(row.time);
        const y = series.priceToCoordinate(row[field]);
        if (x == null || y == null || priceHeight < (field === "turnover" ? 190 : 148)) {
          text.style.display = "none";
          continue;
        }
        text.style.display = "flex";
        const reverse = x > width / 2;
        text.style.flexDirection = reverse ? "row-reverse" : "row";
        dot.style.left = reverse ? "10px" : "-2px";
        text.style.left = px(clamp(reverse ? x - text.offsetWidth : x, 3, width - text.offsetWidth - 3));
        const yLabel = field === "low" ? Math.min(y + 6, stripTop - 18) : Math.max(y - 22, field === "high" ? 0 : stripTop + 26);
        text.style.top = px(yLabel);
      }
    }

    function resize() {
      if (disposed || !root.clientWidth || !root.clientHeight) return;
      compact = root.clientWidth < 510;
      const tight = root.clientWidth < 370;
      header.style.height = compact ? "28px" : "33px";
      header.style.paddingInline = strip.style.paddingInline = compact ? "4px" : "10px";
      header.style.fontSize = strip.style.fontSize = tight ? "10px" : compact ? "11px" : "12px";
      strip.style.gap = compact ? "0.65em" : "1.3em";
      show(hover);
      const w = host.clientWidth, h = host.clientHeight;
      if (!w || !h) return;
      chart.resize(w, h, true);
      const pane = Math.max(100, h - (axis.height() || 26));
      const vol = Math.round(pane * .175);
      const labelSpace = ctx.marks && pane >= 262 ? 24 : 0;
      stripTop = pane - vol - labelSpace - 30;
      strip.style.top = px(stripTop);
      const top = labelSpace + Math.round(pane * .04);
      const bottom = pane - stripTop + labelSpace + 5;
      priceHeight = pane - top - bottom;
      candles.priceScale().applyOptions({ scaleMargins: { top: top / pane, bottom: bottom / pane } });
      volume.priceScale().applyOptions({ scaleMargins: { top: 1 - vol / pane, bottom: .006 } });
      axis.setVisibleLogicalRange({ from: -.55, to: last + .55 });
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        if (!disposed) placeMarkers();
      });
    }
    function move(event) {
      const i = dateIndex.get(event.time);
      show(i ?? last);
    }
    function pick(event) {
      const i = dateIndex.get(event.time);
      if (i != null && !disposed) ctx.onPick(rows[i].sourceIndex);
    }
    function keys(event) {
      if (event.key === "Escape") {
        chart.clearCrosshairPosition();
        show(last);
      } else if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
        event.preventDefault();
        event.stopPropagation();
        const i = clamp(hover + (event.key === "ArrowRight" ? 1 : -1), 0, last);
        chart.setCrosshairPosition(rows[i].close, rows[i].time, candles);
        show(i);
      } else if (event.key === "Enter") {
        event.preventDefault();
        event.stopPropagation();
        ctx.onPick(rows[hover].sourceIndex);
      }
    }
    chart.subscribeCrosshairMove(move);
    chart.subscribeClick(pick);
    host.addEventListener("keydown", keys);
    const observer = new ResizeObserver(resize);
    observer.observe(el);
    resize();
    return () => {
      if (disposed) return;
      disposed = true;
      cancelAnimationFrame(frame);
      observer.disconnect();
      host.removeEventListener("keydown", keys);
      chart.unsubscribeCrosshairMove(move);
      chart.unsubscribeClick(pick);
      chart.remove();
      root.remove();
    };
  };
})();
