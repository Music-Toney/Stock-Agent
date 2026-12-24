"""A-share cumulative earnings from Eastmoney's public performance report table."""

import math
import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

import httpx

_ENDPOINT = "https://datacenter-web.eastmoney.com/api/data/v1/get"
_COLUMNS = (
    "SECURITY_CODE,SECUCODE,SECURITY_NAME_ABBR,REPORTDATE,NOTICE_DATE,"
    "TOTAL_OPERATE_INCOME,PARENT_NETPROFIT,YSTZ,SJLTZ"
)
_PERIODS = {"03-31": "一季报", "06-30": "半年报", "09-30": "三季报", "12-31": "年报"}


def _fetch_reports(code: str, cutoff: date) -> list:
    params = {
        "reportName": "RPT_LICO_FN_CPD",
        "columns": _COLUMNS,
        "filter": f"""(SECURITY_CODE="{code}")(NOTICE_DATE<='{cutoff}')""",
        "pageSize": 24,
        "pageNumber": 1,
        "sortColumns": "REPORTDATE",
        "sortTypes": -1,
        "source": "WEB",
        "client": "WEB",
    }
    try:
        response = httpx.get(_ENDPOINT, params=params, timeout=4.0)
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise ValueError("东方财富业绩报表请求失败或响应格式异常") from exc
    result = payload.get("result") if isinstance(payload, dict) else None
    rows = result.get("data") if isinstance(result, dict) else None
    if not rows or not isinstance(rows, list):
        raise ValueError(f"东方财富未返回 {code} 截至 {cutoff} 的有效业绩报表")
    return rows


def _reports_by_period(rows: list, code: str, cutoff: date) -> dict:
    """Check dates locally too. A period end alone does not establish availability."""
    reports = {}
    for row in rows:
        if not isinstance(row, dict) or row.get("SECURITY_CODE") != code:
            continue
        if row.get("SECUCODE") not in (f"{code}.SH", f"{code}.SZ", f"{code}.BJ"):
            continue
        try:
            period = date.fromisoformat(str(row.get("REPORTDATE")).split(" ")[0])
            notice = date.fromisoformat(str(row.get("NOTICE_DATE")).split(" ")[0])
        except ValueError:
            continue
        if period.strftime("%m-%d") not in _PERIODS or not period <= notice <= cutoff:
            continue
        if period not in reports or notice > reports[period][0]:
            reports[period] = (notice, row)
    if not reports:
        raise ValueError(f"东方财富未找到 {code} 截至 {cutoff} 已披露的沪深北财报")
    return reports


def _number(value) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _money(yuan: float) -> str:
    if 0 < abs(yuan) < 1e4:
        return f"{yuan:.2f}元"
    if 0 < abs(yuan) < 1e8:
        return f"{yuan / 1e4:.2f}万元"
    return f"{yuan / 1e8:.2f}亿元"


def _growth(value) -> str:
    rate = _number(value)
    return "暂无" if rate is None else f"{rate:+.2f}%"


def get_fundamentals(code: str, as_of: str | None = None) -> dict:
    """Use disclosure dates as the cutoff and return the selected period end as as_of."""
    if not isinstance(code, str) or not re.fullmatch(r"(?:[03468][0-9]{5}|92[0-9]{4})", code):
        raise ValueError("请提供沪深北 A 股六位代码")
    today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
    cutoff = today if as_of is None else date.fromisoformat(str(as_of))
    if cutoff > today:
        raise ValueError("财报查询截止日不能晚于今天")

    reports = _reports_by_period(_fetch_reports(code, cutoff), code, cutoff)
    period = max(reports)
    notice, row = reports[period]
    revenue = _number(row.get("TOTAL_OPERATE_INCOME"))
    profit = _number(row.get("PARENT_NETPROFIT"))
    if revenue is None or profit is None:
        raise ValueError(f"东方财富 {code} 在 {period} 的营业总收入或归母净利润缺失")

    name = row.get("SECURITY_NAME_ABBR") or code
    label = _PERIODS[period.strftime("%m-%d")]
    revenue_yoy, profit_yoy = _growth(row.get("YSTZ")), _growth(row.get("SJLTZ"))
    series = []
    for day in sorted(reports):
        if day.month == period.month:
            amount = _number(reports[day][1].get("PARENT_NETPROFIT"))
            if amount is not None:
                series.append({"date": day.isoformat(), "value": amount / 1e8})

    return {
        "name": name,
        "title": f"{period.year}年{label} · 财务摘要",
        "summary": (
            f"{name}{period.year}年{label}于 {notice} 披露，"
            f"累计营业总收入{_money(revenue)}，同比{revenue_yoy}，"
            f"归母净利润{_money(profit)}，同比{profit_yoy}。"
        ),
        "as_of": period.isoformat(),
        "metrics": [
            {"label": "营业总收入", "value": _money(revenue)},
            {"label": "营收同比", "value": revenue_yoy},
            {"label": "归母净利润", "value": _money(profit)},
            {"label": "归母净利润同比", "value": profit_yoy},
            {"label": "报告期末", "value": period.isoformat()},
            {"label": "公告日期", "value": notice.isoformat()},
        ],
        "sources": [
            {
                "label": f"东方财富 · {code} 业绩报表",
                "url": f"https://data.eastmoney.com/bbsj/{code}.html",
            }
        ],
        "notes": [
            "金额按年初至报告期末累计，图中只比较历年同期。同比取自数据源。",
            "按公告日期筛选，历史数据可能经后续重述，无法还原首次披露版本。",
        ],
        "series": series[-5:] if len(series) >= 2 else [],
        "unit": "亿元",
        "series_label": f"历年{label}归母净利润",
    }
