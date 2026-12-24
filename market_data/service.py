"""Fetch market evidence and keep per-query fallback snapshots."""

import json
from datetime import datetime, time, timedelta

from . import byd, fundamentals, market


def remote(name, code, date, args):
    if name == "market":
        from . import alternate

        first, backup = (alternate, market) if code.startswith("92") else (market, alternate)
        try:
            return first.prices(code, date, **args)
        except ValueError:
            card = backup.prices(code, date, **args)
            card["notes"].append("首选行情源不可用，已切换备用行情源。")
            return card
    if name == "financial":
        return fundamentals.get_fundamentals(code, date)
    if name == "announcements":
        return market.announcements(code, date, **args)
    raise ValueError("没有此数据源。")


def collect(code, as_of, offline, store, name, args):
    now = datetime.now(market.CHINA)
    today = now.date().isoformat()
    end = as_of or today
    if name in ("premium", "sales"):
        last = (now.date() - timedelta(days=int(now.time() < time(16, 20)))).isoformat()
        card = byd.get_premium(min(end, last)) if name == "premium" else byd.get_sales(end)
        card["notes"].insert(0, f"本地快照仅到 {card['as_of']}，未联网核对后续数据。")
        return dict(card, origin="本地")

    key = json.dumps([code, as_of, name, args], sort_keys=True)
    error = "离线模式未请求外部数据。"
    if not offline:
        try:
            card = remote(name, code, as_of, args)
            card["fetched_at"] = now.isoformat(timespec="seconds")
            store.cache(key, card)
            return dict(card, origin="联网")
        except ValueError as exc:
            error = str(exc)

    card = store.cache(key)
    if card:
        origin = "缓存"
    elif code == "002594" and name in {"market", "financial"}:
        origin = "本地"
        card = market.local_byd_prices(end, **args) if name == "market" else byd.get_financial(end)
        if name == "financial":
            card["notes"].append(
                "本地财报的数据日期是披露日，报告期见指标。联网财报的数据日期是报告期末。"
            )
    else:
        raise ValueError(error + " 没有匹配该次查询的缓存。")
    card["notes"].insert(0, error + " 使用存档，实际数据日期见标题。")
    return dict(card, origin=origin)
