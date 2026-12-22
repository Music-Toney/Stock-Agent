const currency = new Intl.NumberFormat('zh-CN', {
  style: 'currency', currency: 'CNY', currencyDisplay: 'narrowSymbol',
});
const dayMs = 86_400_000;
const series = [['支出', '#348158'], ['收入', '#bd824f']];

export const money = cents => currency.format(cents / 100);
const asDay = date => date.toISOString().slice(0, 10);
const dateAt = day => new Date(`${day}T00:00:00Z`);
export const addDays = (day, days) => asDay(new Date(+dateAt(day) + days * dayMs));
const axisDate = day => `${Number(day.slice(5, 7))}/${Number(day.slice(8, 10))}`;

function bucketStart(day, grouping) {
  if (grouping === 'month') return `${day.slice(0, 7)}-01`;
  if (grouping === 'week') return addDays(day, -((dateAt(day).getUTCDay() + 6) % 7));
  return day;
}

function nextBucket(day, grouping) {
  if (grouping !== 'month') return addDays(day, grouping === 'week' ? 7 : 1);
  const date = dateAt(day);
  date.setUTCMonth(date.getUTCMonth() + 1);
  return asDay(date);
}

export function buildTrend(transactions, start, end, grouping) {
  const buckets = new Map();
  if (!start || !end || start > end) return [];

  let day = bucketStart(start, grouping);
  while (day <= end) {
    const next = nextBucket(day, grouping);
    const bucketEnd = addDays(next, -1);
    buckets.set(day, { start: day < start ? start : day, end: bucketEnd > end ? end : bucketEnd, 支出: 0, 收入: 0 });
    day = next;
  }
  for (const row of transactions) {
    const bucket = buckets.get(bucketStart(row.time.slice(0, 10), grouping));
    if (row.included && bucket) bucket[row.direction] += row.cents;
  }
  return [...buckets.values()];
}

function axisMaximum(data) {
  const highest = data.reduce((max, point) => Math.max(max, point.收入, point.支出), 0) / 100;
  if (!highest) return 100;
  const scale = 10 ** Math.floor(Math.log10(highest / 4));
  const interval = [1, 2, 2.5, 5, 10].find(value => value * scale >= highest / 4);
  return interval * scale * 4;
}

function axisAmount(yuan) {
  if (yuan >= 10000) return `¥${Number((yuan / 10000).toFixed(2))}万`;
  return `¥${Number(yuan.toFixed(2)).toLocaleString('zh-CN')}`;
}

export function createTrendChart(canvas, tooltip) {
  const context = canvas.getContext('2d');
  let data = [];
  let grouping = 'week';
  let plot = null;
  let selected = -1;

  function draw() {
    const { width, height } = canvas.getBoundingClientRect();
    if (!width || !height) return;
    const ratio = window.devicePixelRatio || 1;
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
    context.scale(ratio, ratio);
    context.font = '11px -apple-system, BlinkMacSystemFont, sans-serif';
    context.fillStyle = '#67796d';

    if (!data.length) {
      context.textAlign = 'center';
      context.fillText('所选日期没有可绘制的收支', width / 2, height / 2);
      plot = null;
      return;
    }

    const ceiling = axisMaximum(data);
    const left = Math.ceil(context.measureText(axisAmount(ceiling)).width) + 12;
    const right = width - 14;
    const top = 9;
    const bottom = height - 27;
    const x = index => data.length === 1 ? (right + left) / 2 : left + (right - left) * index / (data.length - 1);
    const y = cents => bottom - (bottom - top) * cents / (ceiling * 100);
    plot = { left, right, x };

    context.textAlign = 'right';
    context.textBaseline = 'middle';
    for (let grid = 0; grid <= 4; grid++) {
      const yuan = ceiling * grid / 4;
      const line = y(yuan * 100);
      context.strokeStyle = grid === 0 ? '#dbe5db' : '#eaf0e9';
      context.beginPath();
      context.moveTo(left, line);
      context.lineTo(right, line);
      context.stroke();
      context.fillText(axisAmount(yuan), left - 8, line);
    }
    context.textAlign = 'center';
    const labelCount = Math.min(data.length, width < 400 ? 4 : 6);
    for (let index = 0; index < labelCount; index++) {
      const position = labelCount === 1 ? 0 : Math.round(index * (data.length - 1) / (labelCount - 1));
      const day = data[position].start;
      const text = grouping === 'month' ? `${day.slice(2, 4)}/${day.slice(5, 7)}` : axisDate(day);
      context.fillText(text, Math.min(x(position), width - context.measureText(text).width / 2), bottom + 15);
    }

    function trace(key) {
      context.beginPath();
      data.forEach((point, index) => {
        if (index) context.lineTo(x(index), y(point[key]));
        else context.moveTo(x(index), y(point[key]));
      });
    }

    const fill = context.createLinearGradient(0, top, 0, bottom);
    fill.addColorStop(0, '#5aa27345');
    fill.addColorStop(1, '#5aa27308');
    trace('支出');
    context.lineTo(x(data.length - 1), bottom);
    context.lineTo(x(0), bottom);
    context.closePath();
    context.fillStyle = fill;
    context.fill();

    for (const [key, color] of series) {
      trace(key);
      context.strokeStyle = color;
      context.lineWidth = 2;
      context.lineJoin = 'round';
      context.setLineDash(key === '收入' ? [4, 3] : []);
      context.stroke();
      context.setLineDash([]);
      if (data.length <= 16) {
        context.fillStyle = color;
        data.forEach((point, index) => {
          if (!point[key] && data.length > 1) return;
          context.beginPath();
          context.arc(x(index), y(point[key]), 2.6, 0, Math.PI * 2);
          context.fill();
        });
      }
    }

    if (selected >= 0) {
      const anchor = x(selected);
      context.beginPath();
      context.moveTo(anchor, top);
      context.lineTo(anchor, bottom);
      context.strokeStyle = '#869b8b';
      context.lineWidth = 1;
      context.stroke();
      for (const [key, color] of series) {
        context.beginPath();
        context.arc(anchor, y(data[selected][key]), 4, 0, Math.PI * 2);
        context.fillStyle = color;
        context.fill();
      }
    }
  }

  function showPoint(index) {
    if (selected === index) return;
    selected = index;
    const point = data[index];
    const date = point.start === point.end ? point.start : `${point.start} 至 ${point.end}`;
    tooltip.textContent = `${date}\n支出 ${money(point.支出)}\n收入 ${money(point.收入)}`;
    tooltip.hidden = false;
    const room = canvas.clientWidth - tooltip.offsetWidth;
    const anchor = plot.x(index);
    tooltip.style.left = `${Math.max(0, anchor + 10 < room ? anchor + 10 : anchor - tooltip.offsetWidth - 10)}px`;
    draw();
  }

  canvas.addEventListener('pointermove', event => {
    if (!plot) return;
    const { left, right } = plot;
    const cursor = event.clientX - canvas.getBoundingClientRect().left;
    const fraction = Math.min(1, Math.max(0, (cursor - left) / (right - left)));
    showPoint(Math.round(fraction * (data.length - 1)));
  });
  canvas.addEventListener('keydown', event => {
    if (!plot || !['ArrowLeft', 'ArrowRight'].includes(event.key)) return;
    event.preventDefault();
    const step = event.key === 'ArrowLeft' ? -1 : 1;
    const index = selected < 0 ? 0 : Math.max(0, Math.min(data.length - 1, selected + step));
    showPoint(index);
  });
  function hidePoint() {
    selected = -1;
    tooltip.hidden = true;
    draw();
  }
  canvas.addEventListener('pointerleave', hidePoint);
  canvas.addEventListener('blur', hidePoint);
  new ResizeObserver(draw).observe(canvas);

  return (nextData, nextGrouping) => {
    data = nextData;
    grouping = nextGrouping;
    selected = -1;
    tooltip.hidden = true;
    const totals = data.reduce((sum, point) => [sum[0] + point.支出, sum[1] + point.收入], [0, 0]);
    canvas.setAttribute('aria-label', `收支趋势图，支出 ${money(totals[0])}，收入 ${money(totals[1])}`);
    draw();
  };
}
