(() => {
  const top = 14,
    left = 6;

  function layout(data, width, unit = "") {
    const series = data
      .filter((p) => Number.isFinite(p.value))
      .sort((a, b) => a.date.localeCompare(b.date));
    if (!series.length) return null;
    const height = Math.max(206, Math.min(252, Math.round(width * 0.42)));
    const bottom = height - 30;
    const values = series.map((p) => p.value);
    const lo = Math.min(...values),
      hi = Math.max(...values);
    const peak = Math.max(Math.abs(lo), Math.abs(hi));
    const [factor, suffix] = peak >= 1e8 ? [1e8, "亿"] : peak >= 1e4 ? [1e4, "万"] : [1, ""];
    const pad = (hi - lo) * 0.08 || peak * 0.02 || 1;
    const rough = (hi - lo + 2 * pad) / 4;
    const base = 10 ** Math.floor(Math.log10(rough));
    const step = base * [1, 2, 2.5, 5, 10].find((n) => n * base >= rough);
    const first = Math.floor((lo - pad) / step),
      last = Math.ceil((hi + pad) / step);
    const y = (value) => top + ((last - value / step) / (last - first)) * (bottom - top);
    const grid = Array.from({ length: last - first + 1 }, (_, i) => {
      const value = (first + i) * step;
      return { y: y(value), label: Number((value / factor).toPrecision(12)) + suffix + unit };
    });
    const right =
      width - 14 - Math.max(...grid.map((g) => g.label.replace(/[^\x00-\x7f]/g, "xx").length)) * 7;
    const end = series.length - 1;
    const points = series.map((p, i) => ({
      ...p,
      x: left + (right - left) * (end ? i / end : 0.5),
      y: y(p.value),
    }));
    const count = Math.min(points.length, width < 430 ? 3 : width < 560 ? 4 : 5);
    const ticks = Array.from(
      { length: count },
      (_, i) => points[count === 1 ? 0 : Math.round((i * end) / (count - 1))],
    );
    const byYear =
      points.length > 1 && points.every((p) => p.date.slice(4) === points[0].date.slice(4));
    const crossesYear = points[0].date.slice(0, 4) !== points.at(-1).date.slice(0, 4);
    for (const tick of ticks) {
      tick.label = byYear
        ? tick.date.slice(0, 4)
        : tick.date.length < 10 || crossesYear
          ? tick.date
          : tick.date.slice(5);
    }
    function nearest(x) {
      const index = Math.round(((x - left) / (right - left)) * end);
      return Math.max(0, Math.min(end, index));
    }
    return { height, bottom, right, points, ticks, grid, nearest };
  }

  const green = "#087c65",
    muted = "#677671";
  let chartId = 0;

  function add(parent, name, attrs, text) {
    const node = document.createElementNS("http://www.w3.org/2000/svg", name);
    for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
    if (text !== undefined) node.textContent = text;
    parent.append(node);
    return node;
  }

  function stockChart(host, series, unit = "") {
    host.replaceChildren();
    const svg = add(host, "svg", {
      width: "100%",
      tabindex: 0,
      "font-size": 11,
      fill: muted,
      "aria-label": "走势，使用左右方向键查看数据",
    });
    Object.assign(svg.style, { display: "block", touchAction: "pan-y", cursor: "crosshair" });
    const id = "stock-area-" + ++chartId;
    let width = 0;
    function draw() {
      const size = Math.round(svg.getBoundingClientRect().width);
      if (!size || size === width) return;
      width = size;
      const chart = layout(series, width, unit);
      svg.replaceChildren();
      if (!chart) {
        svg.setAttribute("height", 48);
        add(svg, "text", { x: left, y: 28 }, "暂无数据");
        return;
      }
      const { height, bottom, right, points, ticks, grid } = chart;
      svg.setAttribute("height", height);
      svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
      for (const { y, label } of grid) {
        add(svg, "line", { x1: left, x2: right, y1: y, y2: y, stroke: "#e6eeeb" });
        add(svg, "text", { x: width - 3, y: y + 4, "text-anchor": "end" }, label);
      }
      for (const { x, label } of ticks) {
        const anchor = x === left ? "start" : x === right ? "end" : "middle";
        add(svg, "text", { x, y: height - 7, "text-anchor": anchor }, label);
      }

      const last = points.at(-1);
      if (points.length > 1) {
        const gradient = add(add(svg, "defs", {}), "linearGradient", { id, x2: 0, y2: 1 });
        for (const [offset, alpha] of [
          [0, 0.19],
          [1, 0.01],
        ]) {
          add(gradient, "stop", { offset, "stop-color": "#1ea57b", "stop-opacity": alpha });
        }
        const path = "M" + points.map((p) => p.x.toFixed(2) + "," + p.y.toFixed(2)).join(" L");
        add(svg, "path", { d: `${path} V${bottom} H${left} Z`, fill: `url(#${id})` });
        add(svg, "path", {
          d: path,
          stroke: green,
          "stroke-width": 2,
          "stroke-linejoin": "round",
          fill: "none",
        });
      }
      add(svg, "circle", { cx: last.x, cy: last.y, r: 4, fill: green, stroke: "white" });
      bindCursor(svg, chart, width, unit);
    }
    draw();
    new ResizeObserver(draw).observe(svg);
  }

  function bindCursor(svg, { points, bottom, nearest }, width, unit) {
    let index = points.length - 1;
    const cursor = add(svg, "g", { visibility: "hidden", "pointer-events": "none" });
    const line = add(cursor, "line", {
      y1: top,
      y2: bottom,
      stroke: "#84bcb0",
      "stroke-dasharray": "3 3",
    });
    const dot = add(cursor, "circle", { r: 5, fill: green, stroke: "white", "stroke-width": 2 });
    const box = add(cursor, "g", {});
    const rect = add(box, "rect", { height: 49, rx: 7, fill: "#123d34" });
    const date = add(box, "text", { x: 10, y: 17, fill: "#c8e6de" });
    const value = add(box, "text", {
      x: 10,
      y: 36,
      fill: "white",
      "font-size": 13,
      "font-weight": 600,
    });

    function show(i) {
      index = Math.min(points.length - 1, Math.max(0, i));
      const p = points[index];
      date.textContent = p.date;
      value.textContent = p.value.toLocaleString("zh-CN", { maximumFractionDigits: 10 }) + unit;
      const w = Math.max(108, value.textContent.length * 9 + 24);
      const x = p.x + 12 + w < width ? p.x + 12 : Math.max(0, p.x - w - 12);
      rect.setAttribute("width", w);
      box.setAttribute(
        "transform",
        `translate(${x},${Math.min(bottom - 50, Math.max(2, p.y - 24))})`,
      );
      line.setAttribute("x1", p.x);
      line.setAttribute("x2", p.x);
      dot.setAttribute("cx", p.x);
      dot.setAttribute("cy", p.y);
      cursor.setAttribute("visibility", "visible");
      svg.setAttribute("aria-label", p.date + " " + value.textContent);
    }
    svg.onpointerdown = svg.onpointermove = (event) => {
      show(nearest(event.clientX - svg.getBoundingClientRect().left));
    };
    svg.onfocus = () => show(index);
    svg.onblur = () => cursor.setAttribute("visibility", "hidden");
    svg.onpointerleave = (event) => {
      if (event.pointerType !== "touch") svg.onblur();
    };
    svg.onkeydown = (event) => {
      if (event.key === "Escape") svg.onblur();
      if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") return;
      event.preventDefault();
      show(index + (event.key === "ArrowRight" ? 1 : -1));
    };
  }

  if (typeof window !== "undefined") window.stockChart = stockChart;
  if (typeof module !== "undefined") module.exports = { layout };
})();
