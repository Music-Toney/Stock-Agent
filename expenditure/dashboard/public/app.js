import { addDays, money, buildTrend, createTrendChart } from './charts.js';

const byId = id => document.getElementById(id);
const setText = (id, text) => { byId(id).textContent = text; };
const number = new Intl.NumberFormat('zh-CN');
const percent = new Intl.NumberFormat('zh-CN', { style: 'percent', maximumFractionDigits: 1 });
const colors = ['#337457', '#72a17a', '#a5c392', '#ce965b', '#c4d2bd'];
const pageSize = 10;
const dashboard = byId('dashboard');
const notice = byId('notice');
const dateFilter = document.querySelector('.date-filter');
const dateButtons = [...document.querySelectorAll('[data-preset]')];
const groupButtons = [...document.querySelectorAll('[data-group]')];
const categoryFilter = byId('category-filter');
const directionFilter = byId('direction-filter');
const search = byId('search');
const sourceStatus = byId('source-status');
const refresh = byId('refresh');
const startInput = byId('start-date');
const endInput = byId('end-date');
const paintTrend = createTrendChart(byId('trend'), byId('trend-tooltip'));

let bill;
let lastError;
let loading = false;
let currentPage = 1;
let preset = 'all';
let grouping = 'week';
let custom = {};
let selectedRows = [];

const earlier = (a, b) => a < b ? a : b;
const later = (a, b) => a > b ? a : b;
const labelRange = (start, end) => start === end ? start : `${start} ～ ${end}`;

function selectedRange() {
  const { start, end } = bill;
  if (!start || !end) return { start, end };
  if (preset === 'month') return { start: later(start, `${end.slice(0, 7)}-01`), end };
  if (preset === 'days') return { start: later(start, addDays(end, -29)), end };
  if (preset === 'custom') return { start: later(start, custom.start), end: earlier(end, custom.end) };
  return { start, end };
}

function summarize(rows) {
  const totals = { out: 0, in: 0, outCount: 0, inCount: 0, categories: new Map() };
  for (const row of rows) {
    if (!row.included) continue;
    if (row.direction === '收入') {
      totals.in += row.cents;
      totals.inCount++;
    } else {
      totals.out += row.cents;
      totals.outCount++;
      totals.categories.set(row.category, (totals.categories.get(row.category) || 0) + row.cents);
    }
  }
  return totals;
}

function renderMetrics(totals) {
  setText('total-out', money(totals.out));
  setText('total-in', money(totals.in));
  setText('balance', money(totals.in - totals.out));
  setText('total-count', number.format(selectedRows.length));
  setText('out-note', `${number.format(totals.outCount)} 笔有效支出`);
  setText('in-note', `${number.format(totals.inCount)} 笔有效收入`);
  setText('count-note', `${number.format(totals.inCount + totals.outCount)} 笔计入收支`);
}

function renderCategories(categories, total) {
  const sorted = [...categories].filter(([, cents]) => cents > 0).sort((a, b) => b[1] - a[1]);
  const slices = sorted.slice(0, sorted.length > 5 ? 4 : 5);
  if (slices.length < sorted.length) {
    const remaining = sorted.slice(slices.length).reduce((sum, [, cents]) => sum + cents, 0);
    slices.push(['其余分类', remaining, true]);
  }
  setText('category-note', sorted.length ? `${sorted.length} 个分类 · 按支出金额` : '所选日期暂无支出');
  setText('donut-total', money(total));
  const legend = byId('category-legend');
  const donut = byId('donut');
  legend.replaceChildren();
  let angle = 0;
  const segments = [];

  for (const [index, [name, cents, combined]] of slices.entries()) {
    const color = colors[index];
    const nextAngle = index === slices.length - 1 ? 360 : angle + 360 * cents / total;
    segments.push(`${color} ${angle}deg ${nextAngle}deg`);
    angle = nextAngle;

    const item = document.createElement('li');
    const entry = document.createElement(combined ? 'span' : 'button');
    if (combined) {
      entry.className = 'category-summary';
    } else {
      entry.type = 'button';
      entry.addEventListener('click', () => {
        directionFilter.value = '支出';
        categoryFilter.value = name;
        search.value = '';
        currentPage = 1;
        renderTable();
        location.hash = 'transactions';
      });
    }
    const label = document.createElement('span');
    label.className = 'legend-label';
    const dot = document.createElement('i');
    dot.style.backgroundColor = color;
    const title = document.createElement('span');
    title.textContent = name;
    label.append(dot, title);
    const value = document.createElement('span');
    value.className = 'legend-value';
    const amount = document.createElement('strong');
    amount.textContent = money(cents);
    const share = document.createElement('span');
    share.className = 'legend-share';
    share.textContent = percent.format(cents / total);
    entry.title = `${name} ${amount.textContent} · ${share.textContent}`;
    value.append(amount, share);
    entry.append(label, value);
    item.append(entry);
    legend.append(item);
  }
  if (!slices.length) {
    const empty = document.createElement('li');
    empty.textContent = '暂无分类数据';
    legend.append(empty);
  }
  donut.style.background = segments.length ? `conic-gradient(${segments.join(', ')})` : '';
}

function updateCategoryOptions() {
  const current = categoryFilter.value;
  const categories = [...new Set(selectedRows.map(row => row.category))].sort((a, b) => a.localeCompare(b, 'zh-CN'));
  categoryFilter.replaceChildren(new Option('全部分类', ''), ...categories.map(name => new Option(name, name)));
  if (categories.includes(current)) categoryFilter.value = current;
}

function cell(text, className) {
  const td = document.createElement('td');
  td.textContent = text;
  if (className) td.className = className;
  return td;
}

function transactionRow(row) {
  const tr = document.createElement('tr');
  const merchant = cell('');
  const title = document.createElement('span');
  title.className = 'merchant';
  title.textContent = row.merchant || row.description || '—';
  title.title = title.textContent;
  merchant.append(title);
  if (row.merchant && row.description && row.description !== row.merchant) {
    const description = document.createElement('span');
    description.className = 'description';
    description.textContent = row.description;
    description.title = row.description;
    merchant.append(description);
  }
  const direction = cell('');
  const badge = document.createElement('span');
  const type = row.included ? (row.direction === '收入' ? 'in' : 'out') : '';
  badge.className = `badge ${type}`;
  badge.textContent = row.direction;
  direction.append(badge);
  const sign = type === 'in' ? '+' : type === 'out' ? '−' : '';
  tr.append(
    cell(row.time.replace('T', ' ')), merchant, cell(row.category), direction,
    cell(row.status), cell(`${sign}${money(row.cents)}`, `amount ${type}`),
  );
  return tr;
}

function renderTable() {
  const query = search.value.trim().toLocaleLowerCase();
  const rows = selectedRows.filter(row => (
    (!directionFilter.value || row.direction === directionFilter.value) &&
    (!categoryFilter.value || row.category === categoryFilter.value) &&
    (!query || [row.merchant, row.description, row.method].some(value => value.toLocaleLowerCase().includes(query)))
  ));
  const pages = Math.max(1, Math.ceil(rows.length / pageSize));
  currentPage = Math.min(pages, currentPage);
  const offset = (currentPage - 1) * pageSize;
  const body = byId('transaction-rows');
  body.replaceChildren(...rows.slice(offset, offset + pageSize).map(transactionRow));
  if (!rows.length) {
    const tr = document.createElement('tr');
    const empty = cell(selectedRows.length ? '没有符合筛选条件的交易' : '所选日期没有交易', 'empty-cell');
    empty.colSpan = 6;
    tr.append(empty);
    body.append(tr);
  }
  setText('results-count', `共 ${number.format(rows.length)} 笔交易`);
  setText('page-range', rows.length ? `显示第 ${number.format(offset + 1)}–${number.format(Math.min(offset + pageSize, rows.length))} 笔` : '没有可显示的记录');
  setText('page-number', `${currentPage} / ${pages}`);
  byId('previous-page').disabled = currentPage === 1;
  byId('next-page').disabled = currentPage === pages;
}

function renderTrend() {
  const { start, end } = selectedRange();
  paintTrend(buildTrend(selectedRows, start, end, grouping), grouping);
}

function renderDashboard() {
  let { start, end } = selectedRange();
  if (!start || !end || start > end) {
    preset = 'all';
    ({ start, end } = selectedRange());
  }
  setText('date-label', preset === 'all' ? '全部日期' : labelRange(start, end));
  for (const button of dateButtons) button.setAttribute('aria-pressed', String(button.dataset.preset === preset));
  for (const input of [startInput, endInput]) {
    input.min = bill.start || '';
    input.max = bill.end || '';
    input.setCustomValidity('');
  }
  startInput.value = start || '';
  endInput.value = end || '';

  selectedRows = bill.transactions.filter(row => {
    const day = row.time.slice(0, 10);
    return day >= start && day <= end;
  });
  const totals = summarize(selectedRows);
  renderMetrics(totals);
  renderCategories(totals.categories, totals.out);
  renderTrend();
  updateCategoryOptions();
  renderTable();
}

function renderSource(source, ready) {
  setText('source-name', source?.name || '未找到 CSV');
  byId('source-name').title = source?.name || 'expenditure / CSV';
  setText('source-updated', source ? `文件更新 ${new Date(source.modified).toLocaleDateString('zh-CN')}` : 'expenditure / CSV');
  sourceStatus.dataset.ready = String(ready);
  sourceStatus.lastElementChild.textContent = ready ? '本地账单已连接' : '账单未就绪';
  sourceStatus.title = source?.name || '';
}

function showError(message, source) {
  if (message === lastError && source?.name === byId('source-name').title) return;
  lastError = message;
  renderSource(source, false);
  setText('period-label', '等待可读取的支付宝账单');
  notice.textContent = message;
  notice.hidden = false;
  dashboard.hidden = true;
  dateFilter.hidden = true;
}

async function loadBill() {
  if (loading) return;
  loading = true;
  try {
    const response = await fetch('/api/bill', { cache: 'no-store', signal: AbortSignal.timeout(8000) });
    const data = await response.json();
    if (data.error) {
      showError(data.error, data.source);
      return;
    }
    if (!response.ok) throw new Error('账单服务暂时不可用。');
    if (!lastError && bill?.version === data.version) return;
    const previous = bill;
    bill = data;
    lastError = undefined;
    renderSource(data.source, true);
    const period = data.start && data.end ? labelRange(data.start, data.end) : '账单没有交易记录';
    setText('period-label', `账单周期  ${period}`);
    notice.hidden = true;
    dateFilter.hidden = !data.start || !data.end;
    dashboard.hidden = false;
    if (!previous || previous.source.name !== data.source.name) currentPage = 1;
    renderDashboard();
  } catch {
    showError('连接本地账本失败。请确认本地服务仍在运行。');
  } finally {
    loading = false;
  }
}

for (const button of dateButtons) {
  button.addEventListener('click', () => {
    preset = button.dataset.preset;
    currentPage = 1;
    dateFilter.open = false;
    renderDashboard();
  });
}
byId('date-form').addEventListener('submit', event => {
  event.preventDefault();
  if (startInput.value > endInput.value) {
    endInput.setCustomValidity('结束日期须等于或晚于开始日期');
    endInput.reportValidity();
    return;
  }
  preset = 'custom';
  custom = { start: startInput.value, end: endInput.value };
  currentPage = 1;
  dateFilter.open = false;
  renderDashboard();
});
for (const input of [startInput, endInput]) {
  input.addEventListener('input', () => endInput.setCustomValidity(''));
}
document.addEventListener('click', event => {
  if (dateFilter.open && !dateFilter.contains(event.target)) dateFilter.open = false;
});
for (const button of groupButtons) {
  button.addEventListener('click', () => {
    grouping = button.dataset.group;
    for (const option of groupButtons) option.setAttribute('aria-pressed', String(option === button));
    renderTrend();
  });
}
for (const control of [search, directionFilter, categoryFilter]) {
  control.addEventListener(control === search ? 'input' : 'change', () => {
    currentPage = 1;
    renderTable();
  });
}
byId('previous-page').addEventListener('click', () => { currentPage--; renderTable(); });
byId('next-page').addEventListener('click', () => { currentPage++; renderTable(); });
refresh.addEventListener('click', async () => {
  refresh.disabled = true;
  await loadBill();
  refresh.disabled = false;
});

function markNavigation() {
  const active = location.hash === '#transactions' ? '#transactions' : '#overview';
  for (const link of document.querySelectorAll('.navigation a')) {
    if (link.hash === active) link.setAttribute('aria-current', 'location');
    else link.removeAttribute('aria-current');
  }
}
window.addEventListener('hashchange', markNavigation);
markNavigation();
loadBill();
window.setInterval(loadBill, 5000);
