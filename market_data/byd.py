"""Read BYD snapshots without fetching data or modifying the tracker cache."""

import csv
import json
import math
import re
from datetime import date, datetime, timedelta
from functools import wraps
from pathlib import Path
from zoneinfo import ZoneInfo

DATA = Path(__file__).resolve().parent / "snapshots" / "byd"
BEIJING = ZoneInfo("Asia/Shanghai")


def _day(value: str) -> date:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("日期应为 YYYY-MM-DD")
    return date.fromisoformat(value)


def _read(name):
    with (DATA / name).open(encoding="utf-8-sig", newline="") as file:
        return json.load(file) if name.endswith(".json") else list(csv.DictReader(file))


def _cache_errors(tool):
    @wraps(tool)
    def query(as_of=None):
        try:
            return tool(as_of)
        except (OSError, csv.Error, KeyError, TypeError, ZeroDivisionError) as error:
            raise ValueError("比亚迪本地数据文件缺失或格式异常") from error

    return query


def _metrics(values):
    return [{"label": key, "value": value} for key, value in values.items()]


def _weekly_rank(points, cutoff):
    # Match the tracker: only closed weeks, anchored on the last sample day.
    friday = cutoff - timedelta(days=(cutoff.weekday() - 4) % 7)
    weekly = {}
    for day, premium in points:
        if day <= friday:
            weekly[day.isocalendar()[:2]] = (day, premium)
    if not weekly:
        raise ValueError("没有已结束的共同交易周")
    end = next(reversed(weekly.values()))[0]
    try:
        start = end.replace(year=end.year - 10)
    except ValueError:  # February 29
        start = end.replace(year=end.year - 10, day=28)
    sample = [(day, p) for day, p in weekly.values() if day > start]
    if len(sample) < 2:
        raise ValueError("历史分位至少需要两个完整交易周")
    count = sum(p <= points[-1][1] for _, p in sample)
    note = (
        f"近十年取每个已结束周的最后共同交易日，实际样本 {sample[0][0]} 至 {end}，"
        f"溢价不高于当前值的周数为 {count}/{len(sample)}。"
    )
    return count / len(sample), note


@_cache_errors
def get_premium(as_of: str | None = None) -> dict:
    """比亚迪 A 相对 H 的收盘溢价与近十年完整周分位。"""
    cutoff = _day(as_of) if as_of is not None else None
    adjustments = _read("company.json")["price_basis_adjustments"]
    points = []
    notes = ["溢价 = 对齐股数后的 A 股价 ÷（H 股价 × 人民币/港元汇率）− 1。"]
    for row in _read("market.csv"):
        day = _day(row["date"])
        if cutoff and day > cutoff:
            continue
        if points and day <= points[-1][0]:
            raise ValueError("行情日期须唯一且递增")
        a, h, fx = (float(row[key]) for key in ("a", "h", "cny_per_hkd"))
        if not all(math.isfinite(v) and v > 0 for v in (a, h, fx)):
            raise ValueError("价格与汇率必须是正数")
        for event in adjustments:
            if event["start"] <= row["date"] <= event["end"]:
                a *= event["a_factor"]
                h *= event["h_factor"]
                if event["note"] not in notes:
                    notes.append(event["note"])
        points.append((day, a / (h * fx) - 1))
    if not points:
        raise ValueError("截至该日没有比亚迪共同收盘数据")
    latest, premium = points[-1]
    rank, sample_note = _weekly_rank(points, cutoff or latest)
    return {
        "title": "比亚迪 A/H 溢价",
        "summary": f"{latest}，A 股相对 H 股溢价率为 {premium:.2%}，历史周分位为 {rank:.2%}。",
        "as_of": latest.isoformat(),
        "metrics": _metrics(
            {
                "A/H 溢价": f"{premium:.2%}",
                "历史周分位": f"{rank:.2%}",
                "A 股（对齐后）": f"{a:.2f} 元",
                "H 股（对齐后）": f"{h:.2f} 港元",
                "人民币/港元": f"{fx:.5f}",
                "H 股折人民币": f"{h * fx:.2f} 元",
            }
        ),
        "sources": [
            {"label": "共同收盘价与汇率", "url": "byd_tracker/data/market.csv"},
            {"label": "送转调整依据", "url": "byd_tracker/data/company.json"},
        ],
        "notes": [sample_note, *notes],
        "series": [{"date": d.isoformat(), "value": p * 100} for d, p in points[-120:]],
        "unit": "%",
        "series_label": "A/H 日溢价率",
    }


def _published(row):
    if row.get("published_at"):
        stamp = datetime.fromisoformat(row["published_at"])
        if stamp.tzinfo:
            stamp = stamp.astimezone(BEIJING)
        return stamp.date()
    match = re.search(r"_AN([0-9]{8})", row["source_url"])
    return date.fromisoformat(match[1]) if match else None


@_cache_errors
def get_sales(as_of: str | None = None) -> dict:
    """比亚迪月度汽车总销量，按北京时间当日结束时可见的公告筛选。"""
    cutoff = _day(as_of) if as_of is not None else None
    sales = {}
    for row in _read("sales.csv"):
        month = row["month"]
        if cutoff:
            if month >= as_of[:7]:
                continue
            published = _published(row)
            if published is None or published > cutoff:
                continue
        if month in sales or int(row["total"]) < 0:
            raise ValueError("销量月份须唯一且销量不得为负")
        sales[month] = row
    if not sales:
        raise ValueError("截至该日没有可用的比亚迪销量公告")
    months = sorted(sales)
    latest = months[-1]
    current = sales[latest]
    total = int(current["total"])
    first = _day(latest + "-01")
    last_month = (first - timedelta(days=1)).strftime("%Y-%m")
    last_year = first.replace(year=first.year - 1).strftime("%Y-%m")

    def growth(month):
        base = int(sales[month]["total"]) if month in sales else 0
        return f"{total / base - 1:+.2%}" if base else "暂无可比数据"

    yoy, mom = growth(last_year), growth(last_month)
    metrics = {
        "汽车总销量": f"{total:,} 辆",
        "同比": yoy,
        "环比": mom,
        "纯电乘用车": f"{int(current['bev']):,} 辆",
        "插混乘用车": f"{int(current['phev']):,} 辆",
        "新能源商用车": f"{int(current['commercial']):,} 辆",
    }
    if current["overseas"]:
        metrics[current["basis"]] = f"{int(current['overseas']):,} 辆"
    notes = ["销量按所属月份列示，海外销量与出口按公告原口径展示，不另加到总销量。"]
    if current.get("published_at"):
        notes.append(f"本期公告披露日为 {_published(current)}（北京时间）。")
    if any(not row.get("published_at") for row in sales.values()):
        notes.append(
            "部分历史月份缺少披露时间。回查时以公告文件名日期辅助筛选，实际披露日须核对原文。"
        )
    return {
        "title": "比亚迪月度销量",
        "summary": f"{latest} 汽车总销量 {total:,} 辆，同比 {yoy}，环比 {mom}。",
        "as_of": latest,
        "metrics": _metrics(metrics),
        "sources": [
            {"label": f"{m} 产销快报", "url": sales[m]["source_url"]}
            for m in (latest, last_month, last_year)
            if m in sales
        ]
        + [{"label": "月度销量明细", "url": "byd_tracker/data/sales.csv"}],
        "notes": notes,
        "series": [{"date": m, "value": float(sales[m]["total"])} for m in months[-24:]],
        "unit": "辆",
        "series_label": "汽车月销量",
    }


@_cache_errors
def get_financial(as_of: str | None = None) -> dict:
    """比亚迪本地财报摘要，以披露日为限。"""
    report = _read("company.json")["financial"]
    published = report["published"]
    if as_of is not None and _day(as_of) < _day(published):
        raise ValueError("截至该日本地没有已披露的比亚迪财报摘要")
    return {
        "title": "比亚迪财报摘要",
        "summary": f"{report['period']}，{report['note']}",
        "as_of": published,
        "metrics": _metrics({"报告期": report["period"], "披露日": published}),
        "sources": [{"label": report["period"], "url": report["url"]}],
        "notes": ["本地仅保存一期财报摘要，完整财务数据请查阅原公告。"],
        "series": [],
        "unit": "",
        "series_label": "",
    }
