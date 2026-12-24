"""Public data adapters. No model-produced URLs, code or arithmetic."""

import csv
import math
import re
from datetime import datetime, time, timedelta
from statistics import fmean
from zoneinfo import ZoneInfo

import httpx

from . import byd

CHINA = ZoneInfo("Asia/Shanghai")
KLINE = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
NOTICES = "https://np-anotice-stock.eastmoney.com/api/security/ann"
LOOKUP = "https://searchapi.eastmoney.com/api/suggest/get"


def cutoff(as_of=None, now=None):
    now = (now or datetime.now(CHINA)).astimezone(CHINA)
    # 盘后预留 20 分钟供数据源结算，休市时由实际日线再确定日期。
    end = (now.date() - timedelta(days=int(now.time() < time(15, 20)))).isoformat()
    return min(as_of or end, end)


def symbol(code):
    if not re.fullmatch(r"(60[0-59]|68[89]|00[0-39]|30[01]|92[0-9])[0-9]{3}", code):
        raise ValueError("请输入沪深京上市 A 股的六位代码，例如 600519、002594 或 920047。")
    return ("sh" if code.startswith("6") else "bj" if code.startswith("92") else "sz") + code


def request_json(url, **params):
    try:
        res = httpx.get(url, params=params, timeout=7)
        res.raise_for_status()
        return res.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise ValueError("数据源暂时不可用，请稍后重试。") from exc


def search(query):
    payload = request_json(LOOKUP, input=query, type=14, count=12)
    rows = (payload.get("QuotationCodeTable") or {}).get("Data") or []
    result = []
    for row in rows:
        code = row.get("Code", "")
        if row.get("SecurityTypeName") not in ("沪A", "深A", "京A"):
            continue
        try:
            symbol(code)
        except ValueError:
            continue
        result.append({"code": code, "name": row["Name"]})
    return result


def price_card(points, sessions, name, source, basis):
    if not points:
        raise ValueError("截止日之前没有有效的交易数据，请核对代码和上市日期。")
    points.sort()
    if len({d for d, _ in points}) != len(points) or any(
        not math.isfinite(p) or p <= 0 for _, p in points
    ):
        raise ValueError("日线有重复日期或价格异常。")
    day, last = points[-1]
    metrics = [{"label": "收盘价", "value": f"¥{last:,.2f}"}]
    notes = [basis, "按未复权收盘价计算，分红送转可能导致价格跳变，涨跌幅不等于持有收益。"]
    summary = f"{day} 收盘 {last:,.2f} 元"
    for period in dict.fromkeys((1, sessions)):
        if len(points) <= period:
            notes.append(f"截止日可用数据不足 {period + 1} 条，无法计算 {period} 期变化。")
            continue
        past_day, start = points[-period - 1]
        change = last / start - 1
        label = "较前收盘" if period == 1 else f"近 {period} 期"
        summary += f"，{label} {change:+.2%}"
        metrics.append({"label": label, "value": f"{change:+.2%}"})
        if period > 1:
            notes.append(f"区间起点 {past_day}，收盘 {start:,.2f} 元。")
    if len(points) >= sessions:
        mean = fmean(p for _, p in points[-sessions:])
        metrics.append({"label": f"{sessions} 期均价", "value": f"¥{mean:,.2f}"})
    return {
        "name": name,
        "title": "收盘行情",
        "summary": summary + "。",
        "as_of": day,
        "metrics": metrics,
        "sources": [source],
        "notes": notes,
        "series_label": "未复权收盘价",
        "unit": "元",
        "series": [{"date": d, "value": p} for d, p in points[-max(60, sessions + 1) :]],
    }


def prices(code, as_of=None, sessions=20):
    ticker = symbol(code)
    end = cutoff(as_of)
    param = f"{ticker},day,,{end},150,"
    payload = request_json(KLINE, param=param)
    try:
        data = payload["data"][ticker]
        quote = data["qt"][ticker]
        if payload["code"] != 0 or quote[2] != code:
            raise ValueError()
        points = [
            (datetime.strptime(row[0], "%Y-%m-%d").date().isoformat(), float(row[2]))
            for row in data["day"]
            if row[0] <= end and float(row[5]) > 0
        ]
    except (KeyError, AttributeError, TypeError, IndexError, ValueError) as exc:
        raise ValueError("腾讯日线无有效返回，请确认证券代码或更换截止日。") from exc
    return price_card(
        points,
        sessions,
        quote[1],
        {"label": "腾讯财经 · 日线原始数据", "url": f"{KLINE}?param={param}"},
        "仅使用有成交的已收盘日线，盘中不含当日。",
    )


def local_byd_prices(as_of=None, sessions=20):
    path = byd.DATA / "market.csv"
    end = cutoff(as_of)
    with path.open(encoding="utf-8-sig") as f:
        points = [(r["date"], float(r["a"])) for r in csv.DictReader(f) if r["date"] <= end]
    return price_card(
        points,
        sessions,
        "比亚迪",
        {"label": "比亚迪 · 本地行情", "url": "byd_tracker/data/market.csv"},
        "仅含 A/H 共同交易日，缺席日未补齐，各期按共同日计算。",
    )


def announcements(code, as_of=None, limit=5):
    symbol(code)
    end = as_of or datetime.now(CHINA).date().isoformat()
    payload = request_json(
        NOTICES, sr=-1, page_size=20, page_index=1, ann_type="A", stock_list=code, end_time=end
    )
    found = {}
    for item in (payload.get("data") or {}).get("list") or []:
        ident = item.get("art_code") or ""
        match = next((c for c in item.get("codes") or [] if c.get("stock_code") == code), None)
        date = (item.get("notice_date") or "")[:10]
        if (
            match
            and re.fullmatch(r"AN[0-9]+", ident)
            and item.get("title")
            and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", date)
            and date <= end
        ):
            found[ident] = (date, item["title"][:200], match.get("short_name", ""))
    if not found:
        raise ValueError("未取得符合代码与截止日的公告。")
    entries = sorted(found.items(), key=lambda x: x[1][0], reverse=True)[:limit]
    sources = [
        {
            "label": f"{date} · {title}",
            "url": f"https://data.eastmoney.com/notices/detail/{code}/{art}.html",
        }
        for art, (date, title, _) in entries
    ]
    newest, title, name = entries[0][1]
    return {
        "name": name,
        "title": "公司公告",
        "as_of": newest,
        "sources": sources,
        "metrics": [],
        "summary": f"列出 {len(entries)} 条公告，最近一条为《{title}》。",
        "notes": ["东方财富公告索引，按公告日筛选。仅读取标题，未解读正文。"],
        "series": [],
        "series_label": "",
        "unit": "",
    }
