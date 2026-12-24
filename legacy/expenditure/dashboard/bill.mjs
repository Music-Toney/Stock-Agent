const fields = {
  time: ['交易时间'],
  direction: ['收/支', '收支'],
  amount: ['金额', '金额(元)', '金额（元）'],
  category: ['交易分类', '分类'],
  merchant: ['交易对方', '对方'],
  description: ['商品说明', '商品名称', '商品'],
  method: ['收/付款方式', '收付款方式', '付款方式'],
  status: ['交易状态'],
};

const completedStatuses = new Set([
  '交易成功', '交易完成', '支付成功', '收款成功', '转账成功', '退款成功',
  '还款成功', '充值成功', '提现成功', '扣款成功', '已完成', '已退款',
  '部分退款', '已部分退款', '全额退款', '已全额退款',
]);

function decodeBill(bytes) {
  try {
    return new TextDecoder('utf-8', { fatal: true }).decode(bytes);
  } catch {
    return new TextDecoder('gb18030', { fatal: true }).decode(bytes);
  }
}

function readCsv(source) {
  const rows = [];
  let row = [];
  let cell = '';
  let quoted = false;

  for (let i = 0; i < source.length; i++) {
    const char = source[i];
    if (quoted) {
      if (char !== '"') {
        cell += char;
      } else if (source[i + 1] === '"') {
        cell += '"';
        i++;
      } else {
        quoted = false;
      }
    } else if (char === '"' && !cell) {
      quoted = true;
    } else if (char === ',') {
      row.push(cell.trim());
      cell = '';
    } else if (char === '\r' || char === '\n') {
      row.push(cell.trim());
      rows.push(row);
      row = [];
      cell = '';
      if (char === '\r' && source[i + 1] === '\n') i++;
    } else {
      cell += char;
    }
  }

  if (quoted) throw new Error('CSV 有未闭合的引号，请重新导出账单。');
  if (row.length || cell) rows.push([...row, cell.trim()]);
  return rows;
}

function amountInCents(amount) {
  const match = /^(\d+)(?:\.(\d{1,2}))?$/.exec(amount.replace(/[¥￥,\s]/g, '').replace(/元$/, ''));
  if (!match) return null;
  const cents = Number(match[1]) * 100 + Number((match[2] ?? '').padEnd(2, '0'));
  return Number.isSafeInteger(cents) ? cents : null;
}

function normalizeTime(value) {
  const match = /^(\d{4})[-/](\d{1,2})[-/](\d{1,2})[ T](\d{1,2}):(\d{2})(?::(\d{2}))?$/.exec(value);
  if (!match) return null;
  const [, year, month, day, hour, minute, second] = match.map(part => part?.padStart(2, '0'));
  const time = `${year}-${month}-${day}T${hour}:${minute}`;
  const precise = `${time}:${second ?? '00'}`;
  const parsed = new Date(`${precise}Z`);
  if (!Number.isFinite(+parsed) || parsed.toISOString().slice(0, 19) !== precise) return null;
  return second ? precise : time;
}

export function parseBill(bytes) {
  const rows = readCsv(decodeBill(bytes));
  const headerIndex = rows.findIndex(row => Object.values(fields).slice(0, 3)
    .every(aliases => aliases.some(alias => row.includes(alias))));
  if (headerIndex < 0) throw new Error('找不到支付宝 CSV 表头，请使用支付宝导出的交易明细。');

  const header = rows[headerIndex];
  const columns = Object.fromEntries(Object.entries(fields)
    .map(([key, aliases]) => [key, header.findIndex(cell => aliases.includes(cell))]));
  if (columns.status < 0) throw new Error('账单缺少交易状态列，无法统计有效收支。');

  const period = rows.slice(0, headerIndex).flat().find(cell => cell.includes('起始时间') && cell.includes('终止时间'));
  const dates = period?.match(/\d{4}-\d{2}-\d{2}/g);
  const transactions = [];
  for (const [position, row] of rows.slice(headerIndex + 1).entries()) {
    if (!row.some(Boolean) || /^-{5,}/.test(row[0]) || /^共\s*\d+\s*笔/.test(row[0])) continue;
    const get = key => row[columns[key]] === '/' ? '' : row[columns[key]] || '';
    const time = normalizeTime(get('time'));
    const cents = amountInCents(get('amount'));
    if (!time || cents === null) {
      throw new Error(`账单表头后的第 ${position + 1} 条记录时间或金额格式有误，请检查 CSV。`);
    }

    const direction = get('direction');
    const status = get('status');
    transactions.push({
      time,
      cents,
      direction: direction === '收入' || direction === '支出' ? direction : '不计收支',
      included: completedStatuses.has(status) && (direction === '收入' || direction === '支出'),
      status: status || '未知状态',
      category: get('category') || '未分类',
      merchant: get('merchant'),
      description: get('description'),
      method: get('method'),
    });
  }
  transactions.sort((a, b) => b.time.localeCompare(a.time));

  const firstDay = transactions.at(-1)?.time.slice(0, 10);
  const lastDay = transactions[0]?.time.slice(0, 10);
  return {
    start: dates?.[0] || firstDay || null,
    end: dates?.[1] || lastDay || null,
    transactions,
  };
}
