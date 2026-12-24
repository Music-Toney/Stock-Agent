import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";
import chart from "../../web/static/chart.js";

const { layout } = chart;

const series = Array.from({ length: 20 }, (_, i) => ({
  date: "2026-01-" + String(i + 1).padStart(2, "0"),
  value: i - 10,
}));

test("fits a phone, a panel and a desktop without losing the endpoints", () => {
  for (const width of [280, 480, 950]) {
    const { points, ticks, grid, height, bottom, right } = layout(series, width, "%");
    assert.ok(height >= 200 && height <= 260);
    assert.ok(right < width && bottom < height);
    assert.ok(ticks.length >= 3 && ticks.length <= 5);
    assert.equal(ticks[0].date, series[0].date);
    assert.equal(ticks.at(-1).date, series.at(-1).date);
    assert.ok(points.every((p) => p.x >= 0 && p.x <= right && p.y > 0 && p.y < bottom));
    assert.ok(points[0].y > points.at(-1).y);
    assert.ok(grid.length >= 3 && grid.length <= 7);
    assert.ok(grid.every((mark) => mark.label.endsWith("%")));
  }
});

test("one monthly observation stays centered, including at zero", () => {
  for (const value of [0, 0.005, -2, 50000]) {
    const { points, ticks, right, bottom, grid } = layout([{ date: "2025-11", value }], 280, "元");
    assert.equal(ticks[0].date, "2025-11");
    assert.ok(Math.abs(points[0].x - right / 2) < 5);
    assert.ok(points[0].y > 0 && points[0].y < bottom);
    assert.ok(grid.length >= 3);
  }
});

test("sorts real observations without mutating input or treating null as zero", () => {
  const input = [series[1], { date: "2026-01-03", value: null }, series[0]];
  const { points } = layout(input, 300, "元");
  assert.deepEqual(
    points.map((p) => p.date),
    [series[0].date, series[1].date],
  );
  assert.equal(input[0], series[1]);
  assert.equal(layout([], 300, "元"), null);
});

test("large counts use distinct, compact tick labels", () => {
  const counts = series.map((p, i) => ({ ...p, value: 1000000 + i * 20000 }));
  const { grid } = layout(counts, 280, "辆");
  assert.ok(grid.every((g) => g.label.endsWith("万辆")));
  assert.equal(new Set(grid.map((g) => g.label)).size, grid.length);
});

test("cursor snaps to the nearest observation and clamps at either edge", () => {
  const { points, nearest } = layout(series, 280, "%");
  assert.equal(nearest(-100), 0);
  assert.equal(nearest(points[3].x + 1), 3);
  assert.equal(nearest(999), points.length - 1);
  assert.equal(layout([series[0]], 280, "%").nearest(0), 0);
});

test("browser entry point draws a line and gradient, touch and keys expose the exact point", () => {
  class Element {
    constructor(name) {
      this.name = name;
    }
    attrs = {};
    children = [];
    style = {};
    setAttribute(key, val) {
      this.attrs[key] = String(val);
    }
    append(child) {
      this.children.push(child);
    }
    replaceChildren(...nodes) {
      this.children = nodes;
    }
    getBoundingClientRect() {
      return { left: 20, width: 280 };
    }
    get text() {
      return this.textContent ?? this.children.map((c) => c.text).join(" ");
    }
    set innerHTML(_) {
      assert.fail("data must not be injected as HTML");
    }
  }
  const window = {};
  const document = { createElementNS: (_, name) => new Element(name) };
  const code = readFileSync(new URL("../../web/static/chart.js", import.meta.url), "utf8");
  runInNewContext(code, {
    window,
    document,
    ResizeObserver: class {
      observe() {}
    },
  });
  const host = new Element("div");
  window.stockChart(host, series, "元");
  const [svg] = host.children;
  assert.equal(svg.name, "svg");
  assert.ok(svg.children.some((el) => el.name === "path" && el.attrs.fill?.startsWith("url(")));
  assert.ok(svg.children.some((el) => el.name === "path" && el.attrs.stroke === "#087c65"));
  svg.onpointerdown({ clientX: 22, pointerType: "touch" });
  assert.ok(svg.text.includes(series[0].date));
  assert.ok(svg.text.includes("-10元"));
  svg.onkeydown({ key: "ArrowRight", preventDefault() {} });
  assert.ok(svg.text.includes(series[1].date));
});

test("multi-year earnings lines label the years rather than repeating month and day", () => {
  const rows = [2023, 2024, 2025].map((year) => ({ date: year + "-09-30", value: year }));
  assert.deepEqual(
    layout(rows, 300, "亿元").ticks.map((t) => t.label),
    ["2023", "2024", "2025"],
  );
});
