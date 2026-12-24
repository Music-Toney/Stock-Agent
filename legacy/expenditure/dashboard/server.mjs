import { createServer } from 'node:http';
import { readdir, readFile, stat } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { join } from 'node:path';
import { parseBill } from './bill.mjs';

const billDirectory = fileURLToPath(new URL('../', import.meta.url));
const port = Number(process.env.PORT || 8765);
const assets = new Map([
  ['/', ['index.html', 'text/html; charset=utf-8']],
  ['/styles.css', ['styles.css', 'text/css; charset=utf-8']],
  ['/app.js', ['app.js', 'text/javascript; charset=utf-8']],
  ['/charts.js', ['charts.js', 'text/javascript; charset=utf-8']],
]);
let cachedBill;

async function loadLatestBill() {
  const candidates = (await readdir(billDirectory, { withFileTypes: true }))
    .filter(entry => entry.isFile() && /\.csv$/i.test(entry.name));
  const files = (await Promise.all(candidates.map(async entry => {
    const path = join(billDirectory, entry.name);
    try {
      return { name: entry.name, path, info: await stat(path) };
    } catch (error) {
      if (error.code !== 'ENOENT') throw error;
      return null;
    }
  }))).filter(Boolean);
  files.sort((a, b) => b.info.mtimeMs - a.info.mtimeMs || b.name.localeCompare(a.name, 'zh-CN'));
  const selected = files[0];
  if (!selected) {
    return { source: null, error: '请将支付宝交易明细 CSV 放到 expenditure 文件夹中。' };
  }

  const { name, path, info } = selected;
  const version = JSON.stringify([name, info.ino, info.size, info.mtimeMs, info.ctimeMs]);
  if (cachedBill?.version === version) return cachedBill;

  const source = { name, modified: info.mtime.toISOString() };
  const bytes = await readFile(path);
  try {
    cachedBill = { source, version, ...parseBill(bytes) };
  } catch (error) {
    cachedBill = { source, version, error: error.message };
  }
  return cachedBill;
}

function reply(response, status, body, type = 'text/plain; charset=utf-8') {
  response.writeHead(status, {
    'Content-Type': type,
    'Cache-Control': 'no-store',
    'X-Content-Type-Options': 'nosniff',
    'Content-Security-Policy': "default-src 'self'; style-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'",
  });
  response.end(body);
}

const server = createServer(async (request, response) => {
  if (![`127.0.0.1:${port}`, `localhost:${port}`].includes(request.headers.host)) {
    return reply(response, 403, '仅接受本机访问。');
  }
  if (request.method !== 'GET') return reply(response, 405, '仅支持 GET。');
  const pathname = request.url.split('?')[0];

  try {
    if (pathname === '/api/bill') {
      return reply(response, 200, JSON.stringify(await loadLatestBill()), 'application/json; charset=utf-8');
    }
    const asset = assets.get(pathname);
    if (!asset) return reply(response, 404, '页面不存在。');
    const [filename, type] = asset;
    const body = await readFile(new URL(`./public/${filename}`, import.meta.url));
    reply(response, 200, body, type);
  } catch (error) {
    const message = error.code === 'ENOENT'
      ? '账单文件正在替换，请稍候。'
      : '读取账单失败，请确认文件可读。';
    reply(response, 500, JSON.stringify({ error: message }), 'application/json; charset=utf-8');
  }
});

server.on('error', error => {
  console.error(error.code === 'EADDRINUSE'
    ? `端口 ${port} 正在使用。可使用 PORT=8766 node server.mjs 指定其他端口。`
    : error.message);
  process.exitCode = 1;
});
server.listen(port, '127.0.0.1', () => {
  console.log(`支付宝账本已启动 · http://127.0.0.1:${port}`);
});
