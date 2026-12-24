#!/usr/bin/env python3
"""Fetch BYD market inputs, validate monthly disclosures, and render the report."""
from __future__ import annotations

import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta
from html import escape
import json
import math
import tempfile
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from lxml import html
import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
from matplotlib import font_manager, pyplot as plt
from matplotlib.ticker import PercentFormatter
import numpy as np
import pandas as pd

from monthly_sales import BASIS, load_sales

ROOT = Path(__file__).resolve().parent
TZ = ZoneInfo("Asia/Shanghai")
TENCENT = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param="
SAFE = "https://www.safe.gov.cn/AppStructured/hlw/RMBQuery.do"
A_SOURCE = "https://cn.investing.com/equities/byd-a-historical-data"
H_SOURCE = "https://cn.investing.com/equities/byd-co.-historical-data"
TAX_H = "https://guangdong.chinatax.gov.cn/gdsw/zjfg/2016-12/06/content_ef44ae6fe5be411d9d6b1decc28c3409.shtml"
TAX_A = "https://www.chinatax.gov.cn/chinatax/n810341/n810765/n1465977/n1466017/c1967339/content.html"
HK_FEES = "https://www.hkex.com.hk/Services/Rules-and-Forms-and-Fees/Fees/Securities-%28Hong-Kong%29/Trading/Transaction?sc_lang=en"
COLORS = ["#17685f", "#c07336", "#475d9a"]
CHART_NAMES = ["十年周度 A/H 溢价", "A/H 溢价频数分布", "汽车月销量",
               "纯电与插混乘用车", "海外销量与出口", "滚动 12 个月汽车销量"]


def retrieve(url, *, form=None, headers=None):
    last_error = None
    for _ in range(2):
        try:
            request = Request(url, data=urlencode(form).encode() if form else None,
                              headers={"User-Agent": "Mozilla/5.0", **(headers or {})})
            with urlopen(request, timeout=12) as response:
                return response.read()
        except OSError as exc:
            last_error = exc
    raise ValueError(f"数据请求失败 {url}（{last_error}）")


def quote_url(symbol, start, end):
    return f"{TENCENT}{symbol},day,{start},{end},640,"


def fx_url(start, end):
    return SAFE + "?" + urlencode({"startDate": start, "endDate": end, "queryYN": "true"})


def load_quotes(symbol, start, end):
    series_name = "a" if symbol == "sz002594" else "h"
    values = {}
    for year in range(start.year, end.year + 1):
        first = max(start, date(year, 1, 1))
        last = min(end, date(year, 12, 31))
        payload = json.loads(retrieve(quote_url(symbol, first, last)))
        if payload.get("code") != 0 or symbol not in payload.get("data", {}):
            raise ValueError(f"腾讯行情返回异常 {symbol} {first} 至 {last}")
        for row in payload["data"][symbol].get("day", []):
            trading_day = date.fromisoformat(row[0])
            if first <= trading_day <= last and float(row[5]) > 0:
                values[trading_day] = float(row[2])
    return pd.Series(values, name=series_name, dtype=float)


def load_fx(start, end):
    tree = html.fromstring(retrieve(fx_url(start, end)), parser=html.HTMLParser(encoding="utf-8"))
    headings = [cell.text_content().strip() for cell in tree.xpath("//th")]
    if "港元" not in headings:
        # The SAFE header uses td in several versions of the page.
        headings = next((cells for tr in tree.xpath("//tr")
                         if "港元" in (cells := [td.text_content().strip() for td in tr.xpath("./td")])), [])
    if "港元" not in headings:
        raise ValueError("外汇局结果中找不到港元列")
    # Header rows selected from the actual table normally include 日期 as their first cell.
    idx = headings.index("港元") - headings.index("日期")
    values = {}
    for row in tree.xpath('//tr[@class="first"]'):
        cells = [cell.text_content().strip() for cell in row.xpath("./td")]
        if len(cells) > idx and len(cells[0]) == 10:
            trading_day = date.fromisoformat(cells[0])
            if start <= trading_day <= end and cells[idx] != "-":
                values[trading_day] = float(cells[idx]) / 100
    return pd.Series(values, name="cny_per_hkd", dtype=float)


def atomic_write(path, contents):
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(contents)
            stream.close()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def market_data(path, start, end, offline):
    if path.exists():
        cache = pd.read_csv(path, parse_dates=["date"]).set_index("date")
        if (cache.index.has_duplicates or not cache.index.is_monotonic_increasing
                or cache.isna().any().any() or (cache <= 0).any().any()):
            raise ValueError("market.csv 日期须唯一、递增，价格和汇率须为正数")
    else:
        cache = pd.DataFrame()
    notes = []
    if not offline:
        # Include the last week to pick up vendor corrections. Keep intact cache if fetching fails.
        first = start if cache.empty or cache.index.min().date() > start + timedelta(days=14) else max(
            start, min(end, cache.index.max().date()) - timedelta(days=7))
        with ThreadPoolExecutor(max_workers=3) as pool:
            pulls = [pool.submit(load_quotes, symbol, first, end) for symbol in ["sz002594", "hk01211"]]
            pulls.append(pool.submit(load_fx, first, end))
            try:
                series = [job.result() for job in pulls]
                fresh = pd.concat(series, axis=1).dropna().sort_index()
                if fresh.empty or (fresh <= 0).any().any() or not fresh.cny_per_hkd.between(0.5, 2).all():
                    raise ValueError("没有有效的新共同交易日，或汇率口径异常")
                fresh.index = pd.to_datetime(fresh.index)
                for column in series:
                    newest = column.index.max()
                    if pd.notna(newest) and newest > fresh.index.max().date():
                        notes.append(f"{column.name} 已到 {newest}，同日其余字段未齐。")
                cache = pd.concat([cache, fresh])
                cache = cache[~cache.index.duplicated(keep="last")].sort_index()
                atomic_write(path, cache.to_csv(index_label="date", float_format="%.6f"))
            except (ValueError, OSError, KeyError, IndexError) as exc:
                if cache.empty:
                    raise
                notes.append(f"联网刷新失败，使用本地行情缓存。{exc}")
    else:
        notes.append("离线模式，行情采用本地缓存。")
    if cache.empty:
        raise ValueError("没有可用行情")
    eligible = cache.loc[str(start):str(end)].copy()
    if len(eligible) < 2:
        raise ValueError("可用共同交易日不足")
    if eligible.index[-1].date() < end:
        notes.append(f"截至上限 {end}，最近共同数据为 {eligible.index[-1].date()}。请核对休市或源更新延迟。")
    return eligible, notes


def historical_stats(market, asof, company):
    market["a_aligned"] = market.a
    market["h_aligned"] = market.h
    for event in company["price_basis_adjustments"]:
        span = slice(event["start"], event["end"])
        market.loc[span, "a_aligned"] *= event["a_factor"]
        market.loc[span, "h_aligned"] *= event["h_factor"]
    market["c"] = market.h_aligned * market.cny_per_hkd
    market["premium"] = market.a_aligned / market.c - 1
    market["discount"] = 1 - market.c / market.a_aligned
    today = asof.date()
    friday = today + timedelta(days=4 - today.weekday())
    if today < friday or (today == friday and asof.time() < time(16, 20)):
        friday -= timedelta(days=7)
    completed = market.loc[:str(friday)]
    weekly = completed.groupby(completed.index.to_period("W-SUN")).tail(1)
    end = weekly.index[-1]
    beginning = end - pd.DateOffset(years=10)
    p = weekly.loc[weekly.index > beginning, "premium"]
    if len(p) < 2 or p.std() == 0:
        raise ValueError("周度样本不足，无法计算十年统计")
    last = market.iloc[-1].premium
    mean, std = p.mean(), p.std()
    expected = pd.period_range(beginning + pd.Timedelta(days=1), end, freq="W-SUN")
    absent = expected.difference(p.index.to_period("W-SUN"))
    bounds = (mean - 1.5 * std, mean + 1.5 * std)
    bins = np.array([-np.inf, *range(-5, 64, 4), np.inf]) / 100
    counts = pd.cut(p, bins).value_counts(sort=False).to_numpy()
    assert counts.sum() == len(p)
    return p, dict(mean=mean, std=std, bounds=bounds, bins=bins, counts=counts,
                   quantile=(p <= last).mean(), above=int((p > last).sum()),
                   z=(last - mean) / std, missing=absent)


def switch(a, c, n, lot, a1, c1, fees):
    """Percent-of-notional fees, four legs in order. All cash flows in CNY."""
    sell_a, buy_h, sell_h, buy_a = fees
    start = n * a
    cash = start * (1 - sell_a)
    h_shares = lot * math.floor(cash / (lot * c * (1 + buy_h)))
    residual = cash - h_shares * c * (1 + buy_h)
    hold_end = n * a1
    switch_end = h_shares * c1 * (1 - sell_h) + residual
    return dict(h_shares=h_shares, residual=residual, hold_pnl=hold_end - start,
                switch_pnl=switch_end - start, edge=switch_end - hold_end,
                after_buy=switch_end - hold_end * (1 + buy_a),
                buy_legs=start - cash + h_shares * c * buy_h,
                sell_legs=h_shares * c1 * sell_h + hold_end * buy_a)


def chart_setup(font_path):
    if font_path:
        font_manager.fontManager.addfont(font_path)
        font = font_manager.FontProperties(fname=font_path).get_name()
    else:
        known = {item.name for item in font_manager.fontManager.ttflist}
        font = next((candidate for candidate in ["Hiragino Sans GB", "Heiti SC", "PingFang SC",
                                                "Microsoft YaHei", "Noto Sans CJK SC", "WenQuanYi Zen Hei"]
                     if candidate in known), None)
    if not font:
        raise ValueError("找不到简体中文字体。可安装 Noto Sans CJK SC，或传 --font 字体文件路径")
    # Some Chinese font families only provide light and semibold faces.
    weights = [item.weight for item in font_manager.fontManager.ttflist if item.name == font]
    score_weight = font_manager.fontManager.score_weight
    body_weight = min(weights, key=lambda weight: score_weight("normal", weight))
    title_weight = min(weights, key=lambda weight: score_weight("bold", weight))
    plt.rcParams.update({"font.family": font, "font.size": 11, "font.weight": body_weight,
                         "axes.labelweight": body_weight, "figure.titleweight": title_weight,
                         "axes.unicode_minus": False,
                         "text.color": "#24352f", "axes.labelcolor": "#465751",
                         "xtick.color": "#465751", "ytick.color": "#465751",
                         "axes.edgecolor": "#c9d3cf", "axes.spines.top": False,
                         "axes.spines.right": False, "grid.color": "#e4ebe7",
                         "figure.facecolor": "white", "legend.frameon": False})


def charts(out, market, p, stats, sales):
    files = []
    latest = market.iloc[-1]

    def create(i, unit, subtitle):
        fig, ax = plt.subplots(figsize=(10.3, 4.2))
        fig.subplots_adjust(left=.103, right=.925, bottom=.16, top=.74)
        fig.text(.103, .91, CHART_NAMES[i], size=19, weight=plt.rcParams["figure.titleweight"])
        fig.text(.103, .825, subtitle, size=10, color="#60736b")
        ax.set_ylabel(unit)
        ax.set_axisbelow(True)
        ax.grid(axis="y")
        return fig, ax

    def save(i, fig):
        path = out / f"{i + 1:02d}.png"
        fig.savefig(path, dpi=150)
        plt.close(fig)
        files.append(path)

    fig, ax = create(0, "溢价率", f"{p.index[0].date()} 至 {p.index[-1].date()}  ·  每周最后一个共同交易日")
    ax.plot(p.index, p, c=COLORS[0], lw=1.25)
    ax.axhline(stats["mean"], c=COLORS[2], ls="--", label=f"均值 {stats['mean']:.2%}")
    low, high = stats["bounds"]
    ax.axhline(high, c=COLORS[1], ls=":", label=f"均值 ± 1.5σ（{low:.2%}、{high:.2%}）")
    ax.axhline(low, c=COLORS[1], ls=":")
    ax.scatter([latest.name], [latest.premium], c="#b14939", zorder=5, label=f"{latest.name:%m-%d}  {latest.premium:.2%}")
    ax.legend(loc="upper left", ncols=3, fontsize=9)
    ax.set_ylim(top=max(p.max(), latest.premium, high) + .095)
    ax.yaxis.set_major_formatter(PercentFormatter(1))
    ax.xaxis.set_major_locator(mdates.YearLocator(2))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    save(0, fig)

    fig, ax = create(1, "周数", f"{len(p)} 周  ·  当前 {latest.premium:.2%}  ·  经验分位 {stats['quantile']:.2%}")
    bins = stats["bins"]
    group = np.searchsorted(bins[1:], latest.premium, side="left")
    colors = [COLORS[0] if index == group else "#a5bbb2" for index in range(len(bins) - 1)]
    ax.bar(np.arange(len(colors)), stats["counts"], color=colors, width=.8)
    ticks = ["≤-5%"] + [f"{value}%" for value in range(-1, 64, 4)] + [">63%"]
    ax.set_xticks(range(len(colors)), ticks, rotation=45, ha="right", fontsize=8)
    fig.subplots_adjust(bottom=.25)
    ax.set_xlabel("各组右端点（含）")
    twin = ax.twinx()
    x = np.linspace(0, len(colors) - 1, 200)
    center = (-7 + x * 4) / 100
    mu, sd = stats["mean"], stats["std"]
    density = np.exp(-.5 * ((center - mu) / sd) ** 2) / (sd * math.sqrt(2 * math.pi))
    twin.plot(x, density / 100, c=COLORS[1], lw=1.8)
    twin.set_ylabel("参考正态密度（每百分点）")
    save(1, fig)

    months = sales.index.to_timestamp()
    for i in range(2, 6):
        captions = {2: "集团汽车销量，早期含燃油车", 3: "新能源乘用车，同一口径",
                    4: "按公告口径分段，空缺代表未披露", 5: "当月及之前 11 个月合计"}
        fig, ax = create(i, "万辆", f"{captions[i]}  ·  截至 {sales.index[-1]}")
        if i == 2:
            ax.bar(months, sales.total / 10000, width=19, color=COLORS[0], alpha=.85)
        elif i == 3:
            ax.plot(months, sales.bev / 10000, color=COLORS[0], lw=2, label="纯电")
            ax.plot(months, sales.phev / 10000, color=COLORS[1], lw=2, label="插混")
            ax.legend(loc="upper left", ncols=2)
        elif i == 4:
            first = sales.overseas.first_valid_index()
            ax.set_xlim(first.start_time - pd.Timedelta(days=20), months[-1] + pd.Timedelta(days=25))
            for color, basis in zip(COLORS, BASIS):
                ax.bar(months, sales.overseas.where(sales.basis.eq(basis)) / 10000,
                       width=18, color=color, label=basis)
            ax.scatter(months, sales.included_exports / 10000, marker="d", s=12, color="#263c34",
                       label="其中出口（个别月份另披露）")
            ax.legend(loc="upper left", fontsize=9, ncols=2)
        else:
            ax.plot(months, sales.ttm / 10000, color=COLORS[0], lw=2.25)
        ax.set_ylim(bottom=0)
        if i != 4:
            starting = sales.ttm.first_valid_index() if i == 5 else sales.index[0]
            ax.set_xlim(starting.start_time - pd.Timedelta(days=22), months[-1] + pd.Timedelta(days=26))
        ax.xaxis.set_major_locator(mdates.YearLocator())
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
        save(i, fig)
    return files


def scenarios(current, mean):
    a, h, f, c, p = current.a, current.h, current.cny_per_hkd, current.c, current.premium
    return [("H 不变，溢价回到均值", c * (1 + mean), h, f),
            ("H 不变，溢价回到 20%", c * 1.20, h, f),
            ("两地和汇率均不变", a, h, f),
            ("H 不变，溢价扩大 10 个百分点", c * (1 + p + .10), h, f),
            ("A 不变，H 移至均值对应价", a, a / ((1 + mean) * f), f),
            ("A 跌 30%，H 跌 20%", a * .70, h * .80, f),
            ("两地原币价格不变，港元升值 5%", a, h, f * 1.05),
            ("两地原币价格不变，港元贬值 5%", a, h, f * .95)]


def html_table(headers, rows):
    head = "".join(f"<th scope='col'>{escape(str(cell))}</th>" for cell in headers)
    body = "".join("<tr>" + "".join(f"<td>{escape(str(cell))}</td>" for cell in row) + "</tr>"
                   for row in rows)
    return f"<div class='table'><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>"


def link(label, url):
    return f'<a href="{escape(url, quote=True)}">{escape(label)}</a>'


def pct(value, signed=False):
    if pd.isna(value):
        return "—"
    return f"{value:+.2%}" if signed else f"{value:.2%}"


def number(value, signed=False):
    if pd.isna(value):
        return "—"
    return f"{value:+,.0f}" if signed else f"{value:,.0f}"


def growth(new, old):
    return new / old - 1 if pd.notna(new) and pd.notna(old) and old > 0 else np.nan


def compare_sales(sales):
    latest = sales.index[-1]
    current, prev, old = (sales.loc[latest - shift] for shift in [0, 1, 12])
    year = sales.loc[str(latest.year)]
    last_year = sales.loc[pd.Period(f"{latest.year - 1}-01"):latest - 12]
    rows = []
    fields = [("汽车总销", "total"), ("新能源乘用车", "passenger"), ("纯电乘用车", "bev"),
              ("插混乘用车", "phev"), ("新能源商用车", "commercial")]
    for label, col in fields:
        rows.append([label, *(number(row[col]) for row in [current, prev, old]),
                     pct(growth(current[col], prev[col]), True), pct(growth(current[col], old[col]), True),
                     number(year[col].sum()), pct(growth(year[col].sum(), last_year[col].sum()), True)])
    # Match the primary disclosure label. Compare national exports only to exports with the same definition.
    basis = current.basis
    comparable = sales.overseas.where(sales.basis.eq(basis))
    values = [comparable.at[latest - shift] for shift in [0, 1, 12]]
    ytd, prior_ytd = comparable.reindex(year.index), comparable.reindex(last_year.index)
    ytd_total = ytd.sum() if ytd.notna().all() else np.nan
    prior_total = prior_ytd.sum() if prior_ytd.notna().all() and len(prior_ytd) == latest.month else np.nan
    rows.append([basis, *map(number, values), pct(growth(values[0], values[1]), True),
                 pct(growth(values[0], values[2]), True), number(ytd_total),
                 pct(growth(ytd_total, prior_total), True)])
    return rows


def report(out, asof, market, p, stats, sales, company, options, notes, figures):
    now = market.iloc[-1]
    trading_day = now.name
    n = options.shares
    lot = company["h_lot"]
    fees = [value / 10000 for value in options.fees_bps]
    a, h, c, f = now.a, now.h, now.c, now.cny_per_hkd
    gross = switch(a, c, n, lot, a, c, [0] * 4)
    rated = switch(a, c, n, lot, a, c, fees)
    cap, cost = n * a, options.cost * n
    low, high = stats["bounds"]

    comparison_rows = []
    drivers = []
    for label, date_limit in [("最新", trading_day), ("前一共同日", market.index[-2]),
                              ("一月前", trading_day - pd.DateOffset(months=1)),
                              ("一年前", trading_day - pd.DateOffset(years=1))]:
        row = market.loc[:date_limit].iloc[-1]
        change = now.premium - row.premium
        comparison_rows.append([label, row.name.date(), f"{row.a:.2f}", f"{row.h:.2f}",
                                f"{row.cny_per_hkd:.5f}", f"{row.c:.2f}", pct(row.premium),
                                pct(row.discount), f"{change * 100:+.2f}"])
        if label != "最新":
            premium_a = now.a_aligned / (row.h_aligned * row.cny_per_hkd) - 1
            premium_h = now.a_aligned / (now.h_aligned * row.cny_per_hkd) - 1
            parts = [(premium_a - row.premium), (premium_h - premium_a), (now.premium - premium_h)]
            drivers.append([label, *[f"{x * 100:+.2f}" for x in parts], f"{change * 100:+.2f}"])

    switch_rows = []
    before = []
    for title, a1, h1, f1 in scenarios(now, stats["mean"]):
        c1 = h1 * f1
        q = a1 / c1 - 1
        g = switch(a, c, n, lot, a1, c1, [0] * 4)
        adj = switch(a, c, n, lot, a1, c1, fees)
        switch_rows.append([title, f"{a1:.2f}", f"{h1:.2f}", f"{f1:.5f}", pct(q),
                            number(g["hold_pnl"], True), number(g["switch_pnl"], True),
                            number(g["edge"], True), number(g["after_buy"], True)])
        before.append([title, number(adj["switch_pnl"], True), number(adj["edge"], True),
                       number(adj["after_buy"], True), number(adj["buy_legs"] + adj["sell_legs"])])
    switch_headers = ["情景", "A 元", "H 港元", "人民币/港元", "期末溢价",
                      "持 A 盈亏（元）", "换 H 盈亏（元）", "相对差（元）", "买回余额（元）"]
    current_month = sales.index[-1]
    newest, prior, last_year = (sales.loc[current_month - shift] for shift in [0, 1, 12])
    same_export = sales.overseas.where(sales.basis.eq(BASIS[2])).dropna()
    export_pairs = [(month, value) for month, value in same_export.items()
                    if month.year == current_month.year and month - 12 in same_export.index]
    paired_text = ""
    if export_pairs:
        first = export_pairs[0][0].month
        plus = sum(value for _, value in export_pairs)
        baseline = sum(same_export.at[month - 12] for month, _ in export_pairs)
        paired_text = (f"有同口径基数的 {first}–{export_pairs[-1][0].month} 月，"
                       f"合计出口 {number(plus)} 辆，同比 {pct(growth(plus, baseline), True)}。")
    mix = newest.bev / newest.passenger
    mix_change = (mix - last_year.bev / last_year.passenger) * 100
    chart_cards = []
    for name, path in zip(CHART_NAMES, figures):
        data = base64.b64encode(path.read_bytes()).decode("ascii")
        chart_cards.append(f'<figure><img alt="{name}" src="data:image/png;base64,{data}"><figcaption>'
                           f'{name} · <a href="{path.name}" download>下载 PNG</a></figcaption></figure>')
    chart_html = "".join(chart_cards)

    observed = f"高于上界 {100*(now.premium-high):.2f} 个百分点" if now.premium > high else (
        f"低于下界 {100*(low-now.premium):.2f} 个百分点" if now.premium < low else "位于历史上下界之间")
    if trading_day >= pd.Timestamp(company["share_published"]):
        share_a, share_h = company["shares_a"], company["shares_h"]
        total = share_a + share_h
        valuation = html_table(["股本基准", "已发行 A 股", "已发行 H 股", "总股数", "按 A 估值",
                                "按 H 估值", "隐含差额", "按类别合计"],
                               [[company["share_date"], number(share_a), number(share_h), number(total),
                                 *[f"{v / 1e8:,.2f} 亿" for v in [a * total, c * total,
                                                                  (a - c) * total, a * share_a + c * share_h]]]])
        valuation += f"<p class='note'>人民币口径。{link('公司证券变动月报', company['share_url'])}</p>"
        if trading_day.date() - date.fromisoformat(company["share_date"]) > timedelta(days=55):
            notes.append("股本公告基准已超过 55 天，请复核最新股本和交易单位。")
    else:
        valuation = "<p>现有股本公告晚于目标日期，省略估值。</p>"
    months_behind = (asof.year - current_month.year) * 12 + asof.month - current_month.month
    if months_behind > 1 and asof.day >= 7:
        notes.append("销量表落后于最近完整月份。请核对该月是否已发布或有更正。")
    financial = company.get("financial")
    fundamental = ""
    if financial and asof.date() >= date.fromisoformat(financial["published"]):
        fundamental = f"<p>{escape(financial['note'])} {link(financial['period'], financial['url'])}</p>"
    friction = ""
    if rated["h_shares"]:
        deal = rated["h_shares"]
        threshold = cap * (1-fees[0]) / (deal * h * (1+fees[1]))
        a1 = c * (1+stats["mean"])
        best = switch(a, c, n, lot, a1, c, fees)
        stress = switch(a, c, n, lot, a * .7, c * .8, fees)
        percent_points_needed = -rated["after_buy"] / (cap * (1 + fees[3])) * (1 + now.premium)
        friction = (f"<p>要买 {deal} 股，若原币价格不动，按示例入场成本，可承受的最高人民币/港元成交价"
                    f"约为 {threshold:.5f}。H 及汇率不动时，在假定费率下溢价约收窄 "
                    f"{percent_points_needed * 100:.2f} 个百分点才能覆盖四段摩擦。"
                    f"这两个门槛假定整手股数固定，未纳入持有期间的股息现金流。</p>")
        decision = (f"<p>若 H 价和汇率保持不变、A 的溢价回到十年均值，换仓后买回 {n} 股约余 "
                    f"{number(best['after_buy'])} 元，而换仓本身的绝对盈亏约为 "
                    f"{number(best['switch_pnl'], True)} 元。若 A 跌 30%、H 跌 20%，价差可能收窄，"
                    f"换 H 仍约亏 {number(-stress['switch_pnl'])} 元。你的投资组合集中在比亚迪，改持 H 股仍承受同一公司的盈利与股价波动，"
                    f"还多一个港元折算变量。若目标优先控制绝对亏损，现有价差不足以支持一次性全换。</p>")
    else:
        decision = "<p>按当前持仓与示例费率，资金不足以买入一整手 H 股。请核对股数、换汇价与费用。</p>"
    quarter = f"<p>纯电占新能源乘用车 {mix:.2%}，较去年同月变动 {mix_change:+.2f} 个百分点。"
    ttm_yoy = growth(newest.ttm, last_year.ttm)
    export_ratio = (f"当月出口占新能源汽车销量 {newest.export/newest.nev:.2%}。" if pd.notna(newest.export) else "")
    partial = ""
    partial_n = (n // 200) * 100
    if partial_n and partial_n < n:
        partial_trade = switch(a, c, partial_n, lot, a, c, fees)
        if partial_trade["h_shares"]:
            partial = (f"<p>如果明确想把部分仓位移到估值较低的一侧，同一组报价下，卖 {partial_n} 股 A 可模拟买入 "
                       f"{partial_trade['h_shares']} 股 H，余 {partial_trade['residual']:,.2f} 元，仍持有 {n-partial_n} 股 A。"
                       f"两部分仍属于比亚迪的单一公司敞口。</p>")
    css = """
    *{box-sizing:border-box} body{background:#f6f8f7;color:#20352e;font:16px/1.65 system-ui,sans-serif;margin:0}
    main{max-width:1140px;margin:auto;padding:36px 24px 68px}header{border-top:5px solid #276658;padding:25px 0 12px}
    h1{font-size:clamp(2rem,4.8vw,3.15rem);line-height:1.18;margin:.1em 0 .42em;letter-spacing:-.04em}
    h2{font-size:1.55rem;margin:0 0 .7em}h3{font-size:1.12rem;margin:1.35em 0 .5em}
    section{background:white;border:1px solid #dee8e2;padding:22px;margin:20px 0;border-radius:10px}
    a{color:#17685f;text-underline-offset:3px} p{margin:.6em 0} .note,figcaption{font-size:.88rem;color:#50665d}
    .numbers,.figures{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
    .numbers{grid-template-columns:repeat(3,minmax(0,1fr));margin:19px 0}.numbers div{padding:12px 16px;background:#e7f0eb;border-radius:6px}
    strong.kpi{font-size:1.65rem;display:block;font-variant-numeric:tabular-nums} .table{overflow:auto;margin:.8em 0}
    table{width:100%;border-collapse:collapse;font-size:.87rem;font-variant-numeric:tabular-nums}
    th,td{border-bottom:1px solid #dce7e1;padding:7px 9px;text-align:right;white-space:nowrap}th{background:#eef4ef}
    th:first-child,td:first-child{text-align:left;white-space:normal;min-width:104px}tbody tr:nth-child(even){background:#f8faf9}
    figure{margin:0;padding:4px;background:white;border:1px solid #e1e9e4;border-radius:6px}
    img{width:100%;height:auto;display:block}figcaption{padding:0 8px 8px}
    @media(max-width:700px){main{padding:19px 12px}.figures{grid-template-columns:1fr}.numbers{gap:5px}.numbers div{padding:8px}.kpi{font-size:1.15rem!important}}
    """
    ds = [datetime.fromisoformat(str(day)).date() for day in p.index]
    missing = ", ".join(str(period.start_time.date()) for period in stats["missing"])
    source_a = quote_url("sz002594", trading_day.date(), trading_day.date())
    source_h = quote_url("hk01211", trading_day.date(), trading_day.date())
    report_html = f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>比亚迪 A/H 价差与销量</title>
<style>{css}</style><main><header><p class="note">行情与经营跟踪 · 002594.SZ / 01211.HK</p>
<h1>比亚迪 A/H 价差与销量</h1><p>查询 {asof:%Y-%m-%d %H:%M}（北京时间） · 共同收盘 {trading_day.date()} · 销量 {current_month}</p></header>
<div class="numbers">
<div>A 股相对溢价<strong class="kpi">{pct(now.premium)}</strong></div>
<div>十年经验分位<strong class="kpi">{pct(stats["quantile"])}</strong></div>
<div>当月汽车销量<strong class="kpi">{number(newest.total)} 辆</strong></div></div>
<p>H 股折合 {c:.2f} 元，较 A 股每股低 {a-c:.2f} 元。当前溢价{observed}。
最新月汽车总销同比 {pct(growth(newest.total,last_year.total),True)}，纯电同比 {pct(growth(newest.bev,last_year.bev),True)}，
插混同比 {pct(growth(newest.phev,last_year.phev),True)}。</p>
<section><h2>{n} 股持仓与换仓测算</h2>
<p>当前测算持仓为 {n} 股，成本 {options.cost:.2f} 元/股，总成本 {number(cost)} 元，按收盘市值 {number(cap)} 元，
账面盈亏 {number(cap-cost,True)} 元（{pct(growth(cap,cost),True)}）。券商成本如含历史费用或除息处理，以账单为准。</p>
<p>按 H 股每手 {lot} 股，忽略费用可买 {gross['h_shares']} 股，余 {gross['residual']:,.2f} 元。
按示例成本估算可买 {rated['h_shares']} 股，余 {rated['residual']:,.2f} 元。{link('港交所每手股数公告',company['h_lot_url'])}</p>
{decision}{friction}{partial}
<h3>各情景毛额</h3>
{html_table(switch_headers,switch_rows)}
<p class="note">持 A 与换 H 的盈亏都以当前市值为起点，买回余额是卖出 H 后买回原股数的余额，负值代表资金缺口。
假设余款留在人民币账户，所有情景均不计后续股息。</p>
<h3>计入一组示例交易成本</h3>
<p>卖 A、买 H、卖 H、买 A 依次取 {", ".join(f"{v:g}" for v in options.fees_bps)} 基点的综合成本（1 基点 = 0.01%）。
用于估算佣金、税费、滑点和换汇摩擦的合计影响。券商最低收费、结算汇率、换汇和资金到账安排请按账户的实际报价复核。</p>
{html_table(["情景","换 H 盈亏（元）","相对差（元）","买回余额（元）","四段示例成本（元）"],before)}
<p>两地价格由各自投资者、流动性和交易制度形成，折价可以延续数年。内地个人通过深港通持 H 股，股息通常按 20% 代扣，A 股股息按持股期限适用差别化税率。
最终比较要加回持仓期间各自的税后股息，并核实港股通权限、资金到账、成交价格与实际收费。
{link('深港通税收政策',TAX_H)} · {link('A 股股息税政策',TAX_A)} · {link('港交所交易费用',HK_FEES)}</p></section>
<section><h2>两地定价</h2>
{html_table(["基准","日期","A 元","H 港元","人民币/港元","H 折人民币","A 溢价","H 折价","最新减基准（百分点）"],comparison_rows)}
<p>当日比价 A ÷ H 折人民币为 {a/c:.4f} 倍。按 A 价格除以折算 H 价减 1 得溢价。按折算 H 价除以 A 价、再用 1 减去结果得 H 股折价。
{link('腾讯 A 日线',source_a)} · {link('腾讯 H 日线',source_h)} · {link('外汇局',fx_url(trading_day.date(),trading_day.date()))}。收盘价亦可从 {link('A 股历史行情',A_SOURCE)} 与 {link('H 股历史行情',H_SOURCE)} 交叉核对。</p>
<h3>溢价变动分解（百分点）</h3>
{html_table(["相对基准","A 股价格","H 股价格","汇率","合计"],drivers)}
<p class="note">按 A 价、H 价、汇率依次替换基准值分解，顺序影响各项归因。</p>
{valuation}</section>
<section><h2>十年样本与分布</h2>
{html_table(["样本","均值","中位数","样本标准差","下界","上界","最小","最大"],
[[f"{ds[0]} 至 {ds[-1]} · {len(p)} 周",pct(stats["mean"]),pct(p.median()),f'{100*stats["std"]:.2f} 个百分点',pct(low),pct(high),
f"{pct(p.min())} · {p.idxmin().date()}",f"{pct(p.max())} · {p.idxmax().date()}"]])}
<p>最新值较均值 {100*(now.premium-stats["mean"]):+.2f} 个百分点，Z 值 {stats["z"]:.2f}。
{stats["above"]} 周高于当前值，历史分位为 {pct(stats["quantile"])}。
样本取完整周最后一个共同交易日，2025 年按公告处理送转错位。{sum(stats["counts"])} 次观测进入频数图。
分布图用 4 个百分点分组，参考正态曲线只用于对照历史形状。</p>
<details><summary>查看各组实际频数与占比</summary>
{html_table(["溢价区间","周数","占样本比例"],[[("≤-5%" if i==0 else ">63%" if i==len(stats["counts"])-1 else f"({edge*100:.0f}%, {stats['bins'][i+1]*100:.0f}%]"),count,pct(count/len(p))] for i,(edge,count) in enumerate(zip(stats["bins"],stats["counts"]))])}</details>
<p class="note">窗口内无样本的周（按周一标记，含休市及窗口边界）{escape(missing or "无")}。
{link('A 股权益分派',company["price_basis_adjustments"][0]["a_url"])} · {link('H 股送转',company["price_basis_adjustments"][0]["h_url"])}</p></section>
<section><h2>销量与经营</h2>
{html_table(["销量（辆）","本月","上月","上年同月","环比","同比","本年累计","累计同比"],compare_sales(sales))}
{quarter}总销较去年同月 {number(newest.total-last_year.total,True)} 辆，其中纯电 {number(newest.bev-last_year.bev,True)}，
插混 {number(newest.phev-last_year.phev,True)}，商用车 {number(newest.commercial-last_year.commercial,True)}，
燃油车 {number(newest.fuel-last_year.fuel,True)}。{escape(export_ratio)}{escape(paired_text)}</p>
<p>滚动 12 个月销量 {number(newest.ttm)} 辆，上月 {number(prior.ttm)} 辆，去年同月 {number(last_year.ttm)} 辆，
同比 {pct(ttm_yoy,True)}。{'单月与滚动 12 个月同比同向。' if (ttm_yoy >= 0) == (growth(newest.total,last_year.total) >= 0) else '单月与滚动 12 个月同比方向不同。'}</p>
{fundamental}<p class="note">破折号表示缺可比数据或零基数。海外乘用车、海外新能源汽车与出口按披露口径分开。
{link(str(current_month)+' 产销快报',newest.source_url)} · {link('上月',prior.source_url)} · {link('去年同月',last_year.source_url)}</p></section>
<section><h2>六张图</h2><div class="figures">{chart_html}</div></section>
<section><h2>数据状态</h2><p>{escape(' '.join(notes) or '行情和汇率已联网确认，销量来自 CSV 中逐月引用的公司公告。')}</p>
<p class="note">历史回算按已记录的公告发布时间筛选。较早的种子数据只记录所属月与公告链接，严格复盘时请核对原公告。</p></section>
</main></html>"""
    atomic_write(out / "report.html", report_html)


def parse_asof(value):
    if len(value) == 10:
        return datetime.combine(date.fromisoformat(value), time(23, 59), tzinfo=TZ)
    return datetime.fromisoformat(value)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--as-of", type=parse_asof,
                        help="北京时间 ISO 格式。只填日期时采用当天 23:59")
    parser.add_argument("--offline", action="store_true", help="仅使用缓存的行情、汇率和销量")
    parser.add_argument("--data", type=Path, default=ROOT.parents[1] / "market_data" / "snapshots" / "byd")
    parser.add_argument("--output", type=Path, help="默认输出到 reports/共同收盘日")
    parser.add_argument("--shares", type=int, default=400)
    parser.add_argument("--cost", type=float, default=83.75, help="人民币成本价，供账面盈亏使用")
    parser.add_argument("--fees-bps", nargs=4, type=float, default=(15, 40, 40, 10),
                        metavar=("SELL_A", "BUY_H", "SELL_H", "BUY_A"))
    parser.add_argument("--font", help="自选中文字体文件")
    args = parser.parse_args()
    if args.shares <= 0 or not math.isfinite(args.cost) or args.cost <= 0 or any(
            not math.isfinite(value) or not 0 <= value < 10000 for value in args.fees_bps):
        parser.error("股数和成本必须为正，费率须介于 0 与 10000 基点之间")
    asof = args.as_of or datetime.now(TZ)
    asof = asof.astimezone(TZ) if asof.tzinfo else asof.replace(tzinfo=TZ)
    ceiling = min(asof, datetime.now(TZ))
    if ceiling.date() != asof.date():
        parser.error("截止日期不得晚于今天")
    asof = ceiling
    completed = asof.date() - timedelta(days=asof.time() < time(16, 20))
    oldest = (pd.Timestamp(completed) - pd.DateOffset(years=10) - pd.Timedelta(days=14)).date()
    args.data.mkdir(parents=True, exist_ok=True)
    company = json.loads((args.data / "company.json").read_text(encoding="utf-8"))
    with ThreadPoolExecutor(max_workers=2) as pool:
        sales_job = pool.submit(load_sales, args.data / "sales.csv", asof, args.offline, retrieve,
                                atomic_write, persist=args.as_of is None)
        market, notes = market_data(args.data / "market.csv", oldest, completed, args.offline)
        sales, sales_notes = sales_job.result()
    notes.extend(sales_notes)
    weekly, stats = historical_stats(market, asof, company)
    base = weekly.index[-1] - pd.DateOffset(years=10)
    if market.index[0] > base + pd.Timedelta(days=14):
        notes.append("历史行情的起点晚于十年窗口，分位仅基于可用样本。")
    out = args.output or ROOT.parent / "reports" / market.index[-1].strftime("%Y-%m-%d")
    out.mkdir(parents=True, exist_ok=True)
    chart_setup(args.font)
    figures = charts(out, market, weekly, stats, sales)
    report(out, asof, market, weekly, stats, sales, company, args, notes, figures)
    print(f"共同收盘 {market.index[-1].date()} | 销量 {sales.index[-1]} | {len(weekly)} 周 | {out / 'report.html'}")
    for note in notes:
        print(note)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError) as error:
        raise SystemExit(f"更新失败：{error}") from error
