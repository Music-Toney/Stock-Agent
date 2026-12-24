"""Secondary A-share daily prices from Sina Finance."""

from datetime import date
from urllib.parse import urlencode

from .market import cutoff, price_card, request_json, search, symbol

KLINE = (
    "https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData"
)


def prices(code: str, as_of: str | None = None, sessions: int = 20) -> dict:
    ticker = symbol(code)
    end = cutoff(as_of)
    # 新浪仅支持从最新日线往前取 N 条，历史查询按日历天数多取，再按收盘日筛选。
    gap = (date.fromisoformat(cutoff()) - date.fromisoformat(end)).days
    params = {"symbol": ticker, "scale": 240, "ma": "no", "datalen": min(10000, 150 + gap)}
    try:
        name = next(row["name"] for row in search(code) if row["code"] == code)
        bars = request_json(KLINE, **params)
        points = []
        for row in bars:
            day = date.fromisoformat(row["day"]).isoformat()
            if day <= end and float(row["volume"]) > 0:
                points.append((day, float(row["close"])))
    except (AttributeError, KeyError, StopIteration, TypeError, ValueError) as exc:
        raise ValueError("未能核对证券代码或获取有效的新浪日线。") from exc
    source = {"label": "新浪财经 · 日线原始数据", "url": f"{KLINE}?{urlencode(params)}"}
    return price_card(
        points, sessions, name, source, "按新浪财经有成交的已收盘日线统计，盘中不含当日。"
    )
