"use strict";
const $ = (id) => document.getElementById(id);
const node = (tag, text, css) => {
  const el = document.createElement(tag);
  if (text != null) el.textContent = text;
  if (css) el.className = css;
  return el;
};
const action = (label, fn, css) => {
  const btn = node("button", label, css);
  btn.type = "button";
  btn.onclick = fn;
  return btn;
};
let current,
  busy = false,
  timer,
  lastSearch = 0;
const names = {
  market: "收盘行情",
  financial: "财务摘要",
  announcements: "公司公告",
  premium: "A/H 溢价",
  sales: "月度销量",
};
const hints = {
  local: "按关键词选择工具，联网查询公开数据，不调用模型。",
  offline: "不发出外部请求。支持比亚迪本地档案和已查询数据。",
  model: "问题和证据摘要将发送至配置的模型服务，可能产生费用。",
};
const modeName = { local: "规则分析", offline: "离线研究", model: "模型研究" };
async function api(url, options) {
  const res = await fetch(url, options);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const msg = Array.isArray(data.detail) ? data.detail[0]?.msg : data.detail;
    throw Error(msg?.replace(/^Value error, /, "") || "请求没有成功，请检查本地服务。");
  }
  return data;
}
function error(message = "") {
  $("error").hidden = !message;
  $("error").textContent = message;
}
function hideSearch() {
  clearTimeout(timer);
  lastSearch++;
  $("matches").hidden = true;
}
function updateIdeas() {
  const ideas = ["综合研究", "近20日行情", "最新财报", "最近公告"];
  if (/002594|比亚迪/.test($("ticker").value)) ideas.push("A/H 溢价", "月度销量");
  $("ideas").replaceChildren(
    ...ideas.map((text) =>
      action(text, () => {
        $("question").value = text;
      }),
    ),
  );
}
function modeChanged() {
  hideSearch();
  $("hint").textContent = hints[$("mode").value];
  $("ticker").placeholder =
    $("mode").value === "offline" ? "输入六位股票代码" : "例如 600519 或 贵州茅台";
}
$("mode").onchange = modeChanged;
function pick(row) {
  hideSearch();
  $("ticker").value = row.code + "  " + row.name;
  updateIdeas();
}
async function suggest(q) {
  const index = ++lastSearch;
  try {
    const rows = await api("/api/search?q=" + encodeURIComponent(q));
    if (index !== lastSearch) return;
    $("matches").replaceChildren(...rows.map((r) => action(r.code + "　" + r.name, () => pick(r))));
    if (!rows.length) $("matches").append(node("p", "未找到匹配的 A 股。"));
    $("matches").hidden = false;
  } catch (e) {
    if (index === lastSearch) error(e.message);
  }
}
$("ticker").oninput = () => {
  hideSearch();
  updateIdeas();
  error();
  const q = $("ticker").value.trim();
  if ($("mode").value !== "offline" && q.length >= 2 && !/^\d+$/.test(q)) {
    timer = setTimeout(() => suggest(q), 300);
  }
};
$("ticker").onfocus = () => $("ticker").select();
document.addEventListener("click", (e) => {
  if (!$("selector").contains(e.target)) hideSearch();
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") hideSearch();
});
async function resolveCode() {
  const q = $("ticker").value.trim();
  const code = q.match(/^(\d{6})(?:\s|$)/);
  if (code) return code[1];
  if (q === "比亚迪") return "002594";
  if ($("mode").value === "offline") throw Error("离线模式请直接输入六位股票代码。");
  const rows = await api("/api/search?q=" + encodeURIComponent(q));
  const match = rows.find((r) => r.name === q) || (rows.length === 1 && rows[0]);
  if (match) {
    pick(match);
    return match.code;
  }
  if (rows.length) await suggest(q);
  throw Error(rows.length ? "存在多个结果，请选定股票。" : "未找到对应的 A 股，请核对代码。");
}
function showCard(card, scroll = false) {
  const host = $("evidence");
  host.replaceChildren();
  for (const b of $("tabs").children)
    b.setAttribute("aria-pressed", String(b.dataset.id === card.id));
  const top = node("div", null, "row");
  top.append(node("h3", card.title), node("small", card.origin + " · " + card.as_of));
  host.append(top);
  if (card.metrics.length) {
    const group = node("div", null, "metrics");
    for (const m of card.metrics) {
      const part = node("div", null, "metric"),
        val = node("strong", m.value);
      if (m.value.length >= 10) val.classList.add("long");
      if (/^[+-].*%$/.test(m.value))
        val.classList.add(m.value.startsWith("+") ? "positive" : "negative");
      part.append(node("div", m.label), val);
      group.append(part);
    }
    host.append(group);
  }
  if (card.series.length) {
    const area = node("div", null, "plot");
    host.append(
      node(
        "div",
        card.series_label + "　" + card.series[0].date + " — " + card.series.at(-1).date,
        "dim",
      ),
      area,
    );
    window.stockChart(area, card.series, card.unit);
  }
  const detail = node("details");
  const headlines = card.tool === "announcements";
  detail.append(node("summary", "数据口径与来源 · " + card.id));
  for (const text of card.notes) detail.append(node("p", text));
  if (card.fetched_at) detail.append(node("p", "获取于 " + card.fetched_at.replace("T", " ")));
  for (const item of card.sources) {
    const local = /^byd_tracker\/data\/(market\.csv|sales\.csv|company\.json)$/.test(item.url);
    const link = node("a", item.label + (local ? " ↓" : " ↗"), "source");
    if (local || /^https:\/\//i.test(item.url)) {
      link.href = local ? "/" + item.url : item.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      (headlines ? host : detail).append(link);
    }
  }
  host.append(detail);
  if (scroll) $("facts").scrollIntoView({ block: "nearest" });
}
function show(r) {
  current = r;
  $("report").hidden = false;
  $("status").hidden = true;
  $("code").textContent = r.code + ({ 6: ".SH", 0: ".SZ", 3: ".SZ", 9: ".BJ" }[r.code[0]] || "");
  $("stock").textContent = r.name;
  $("caption").textContent = [
    modeName[r.offline ? "offline" : r.mode],
    r.as_of ? "截至 " + r.as_of : "生成于 " + r.created_at.slice(0, 16).replace("T", " "),
    r.question,
  ].join("　/　");
  $("caption").style.overflowWrap = "anywhere";
  $("download").href = "/api/history/" + r.id + "/report.md";
  $("warnings").replaceChildren(...r.warnings.map((s) => node("p", s, "warning")));
  $("analysis").replaceChildren();
  if (r.analysis) {
    const el = node("section", null, "panel section");
    el.append(
      node("h2", "模型解读 · " + (r.model_name || "请核对证据")),
      node("p", r.analysis.text),
    );
    const refs = node("div", null, "flex");
    for (const id of r.analysis.refs) {
      const c = r.cards.find((card) => card.id === id);
      if (c) refs.append(action(id + " " + names[c.tool], () => showCard(c, true), "tag"));
    }
    el.append(refs);
    $("analysis").append(el);
  }
  $("facts").hidden = !r.cards.length;
  $("tabs").replaceChildren();
  $("summaries").replaceChildren();
  for (const c of r.cards) {
    const btn = action(names[c.tool], () => showCard(c));
    btn.dataset.id = c.id;
    $("tabs").append(btn);
    const row = action("", () => showCard(c, true));
    row.append(node("span", c.id, "tag"), node("span", c.summary));
    $("summaries").append(row);
  }
  if (r.cards.length) showCard(r.cards[0]);
  else
    $("summaries").append(
      node("p", "没有取得可用证据。请检查代码、日期和数据源，或暂时切换至规则分析。"),
    );
  $("trace").open = r.status !== "ok";
  $("trace").querySelector("summary").textContent = "工具调用记录 · " + r.trace.length + " 步";
  const ol = $("trace").querySelector("ol");
  ol.replaceChildren();
  for (const entry of r.trace) {
    const args = Object.keys(entry.args).length ? " " + JSON.stringify(entry.args) : "";
    ol.append(
      node(
        "li",
        entry.label + args + "　" + entry.detail + "　" + entry.ms + " ms",
        entry.status === "error" ? "positive" : "",
      ),
    );
  }
}
function sync(r) {
  $("ticker").value = r.code + "  " + r.name;
  $("date").value = r.as_of || "";
  $("question").value = r.question;
  $("mode").value =
    r.mode === "model" && $("mode").options[2].disabled ? "local" : r.offline ? "offline" : r.mode;
  modeChanged();
  updateIdeas();
}
async function historyRows(items) {
  const list = items || (await api("/api/history"));
  $("rows").replaceChildren(
    ...list.map((item) => {
      const b = action(
        "",
        () => openReport(item.id),
        "history-item" + (current?.id === item.id ? " active" : ""),
      );
      const title = node("div", null, "row");
      title.append(
        node("span", item.name + " · " + item.code),
        node("small", item.created_at.slice(5, 10)),
      );
      b.append(title, node("p", item.question));
      return b;
    }),
  );
}
function working(flag) {
  busy = flag;
  for (const el of $("form").elements) el.disabled = flag;
  $("submit").textContent = flag ? "正在提取证据…" : "开始研究　↗";
  $("status").hidden = !flag;
  $("status").textContent = "正在研究… 完成后将更新下方报告。";
}
async function openReport(id) {
  if (busy) return;
  working(true);
  error();
  try {
    const r = await api("/api/history/" + id);
    sync(r);
    show(r);
    await historyRows();
  } catch (e) {
    error(e.message);
  } finally {
    working(false);
  }
}
async function submit(example = false) {
  if (busy) return;
  hideSearch();
  error();
  working(true);
  try {
    const payload = example
      ? { code: "002594", offline: true, question: "综合研究" }
      : {
          code: await resolveCode(),
          mode: $("mode").value === "model" ? "model" : "local",
          offline: $("mode").value === "offline",
          question: $("question").value.trim(),
          as_of: $("date").value || null,
        };
    const r = await api("/api/research", {
      method: "POST",
      body: JSON.stringify(payload),
      headers: { "Content-Type": "application/json" },
    });
    show(r);
    if (example) sync(r);
    await historyRows();
    if (!example && window.innerWidth < 760) $("report").scrollIntoView();
  } catch (e) {
    error(e.message);
  } finally {
    working(false);
  }
}
$("sample").onclick = () => submit(true);
$("form").onsubmit = (e) => {
  e.preventDefault();
  submit();
};
async function start() {
  modeChanged();
  updateIdeas();
  const info = await api("/api/info");
  $("date").max = info.today;
  if (info.model) {
    $("connection").textContent = "已配置模型";
    $("mode").options[2].disabled = false;
    $("mode").options[2].textContent = "智能体 · " + info.model;
  }
  const history = await api("/api/history");
  if (history.length) await openReport(history[0].id);
  else await submit(true);
  // 只展示本地示例，不自动发起联网查询。新建研究默认走无需密钥的规则模式。
  $("mode").value = "local";
  modeChanged();
}
start().catch((e) => {
  error(e.message);
  $("status").hidden = true;
});
