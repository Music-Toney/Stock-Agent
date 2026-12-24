"""User request contract and deterministic routing."""

import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from market_data import market

from .tools import LABELS, PERIODS

OVERVIEW = re.compile(r"综合研究|综合分析|综合评估|全景|全面分析|研究报告")
CALENDAR_DATE = re.compile(
    r"(?<!\d)(?:(?:19|20)\d{2}\s*(?:年|[Qq][1-4]|[-/.]\d{1,2}(?:[-/.]\d{1,2})?|\d{4}(?!\d))"
    r"|\d{1,2}\s*月\s*\d{1,2}\s*[日号])"
)


class Query(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    code: str = Field(min_length=6, max_length=6)
    as_of: str | None = None
    question: str = Field(default="综合研究", min_length=1, max_length=600)
    mode: Literal["local", "model"] = "local"
    offline: bool = False

    @model_validator(mode="after")
    def validate_scope(self):
        market.symbol(self.code)
        if self.offline and self.mode == "model":
            raise ValueError("离线模式不能请求模型服务。")
        if self.as_of is None and CALENDAR_DATE.search(self.question):
            raise ValueError(
                "问题中包含具体日期或报告期，请设置截止日期。财报只查询截止日已披露的最新一期。"
            )
        if self.as_of is not None:
            parsed = datetime.strptime(self.as_of, "%Y-%m-%d").date()
            if parsed.isoformat() != self.as_of or parsed > datetime.now(market.CHINA).date():
                raise ValueError("请选择今天或更早的日期，格式 YYYY-MM-DD。")
        if any(
            c != self.code
            for c in re.findall(
                r"(?<![0-9])(?:60[0-59]|68[89]|00[0-39]|30[01]|92[0-9])[0-9]{3}(?![0-9])",
                self.question,
            )
        ):
            raise ValueError("每次仅研究一个证券代码，问题与所选证券不符。")
        return self

    def available(self):
        return list(LABELS) if self.code == "002594" else ["market", "financial", "announcements"]


def plan(query):
    """A transparent deterministic baseline for when no model is connected."""
    text = query.question
    if re.search(r"综合|概览|全景|基本面分析|全面|研究报告", text):
        names = query.available()
        if query.offline and query.code == "002594":
            names.remove("announcements")
    else:
        patterns = {
            "market": r"行情|股价|价格|涨跌|走势|收盘|均线|日线|趋势|均价|表现|技术面|K线",
            "financial": r"业绩|盈利|利润|收入|财报|营收|财务|基本面|净利|毛利|季报|年报",
            "announcements": r"公告|披露|通告",
            "premium": r"A[/／ ]?H|溢价|折价|价差|分位",
            "sales": r"销量|卖了|出口|产销",
        }
        names = [
            key for key, pattern in patterns.items() if re.search(pattern, text, re.IGNORECASE)
        ]
    if not names:
        raise ValueError("本地模式可查询综合研究、收盘行情、财报和公告。自由提问请配置模型。")
    if any(n not in query.available() for n in names):
        raise ValueError("A/H 溢价和汽车销量仅对比亚迪 002594 开放。")
    match = re.search(r"([0-9]+)\s*(?:个\s*)?(?:交易)?[日天期]", CALENDAR_DATE.sub(" ", text))
    period = int(match[1]) if match and "market" in names else 20
    if period not in PERIODS:
        raise ValueError(f"可用行情区间为 {PERIODS} 个交易日。")
    return [(name, {"sessions": period} if name == "market" else {}) for name in names]
