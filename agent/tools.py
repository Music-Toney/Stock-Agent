"""Offer scoped tools to the model and validate calls before dispatch."""

from market_data import service

LABELS = {
    "market": "收盘行情",
    "financial": "财务摘要",
    "announcements": "公司公告",
    "premium": "A/H 溢价",
    "sales": "汽车销量",
}
PERIODS = [5, 10, 20, 30, 60, 120]
DESCRIPTIONS = {
    "market": "截至指定日的未复权收盘价、区间变化和均价。sessions 为交易期间隔，默认 20。",
    "financial": "查询已披露的最近报告期累计营收、归母净利等财务数据。",
    "announcements": "取最新公告的标题和日期，不含正文。limit 默认为 5。",
    "premium": "用本地比亚迪 A/H 共同交易日、股本调整和汇率计算溢价与周分位。",
    "sales": "取本地比亚迪月度销量、同比、环比与车型构成。",
}
PARAMS = {
    "market": {"sessions": {"type": "integer", "enum": PERIODS}},
    "announcements": {"limit": {"type": "integer", "minimum": 1, "maximum": 8}},
}


def schema(query):
    def spec(name, desc, fields, required):
        params = {
            "type": "object",
            "properties": fields,
            "required": required,
            "additionalProperties": False,
        }
        return {
            "type": "function",
            "function": {"name": name, "description": desc, "parameters": params},
        }

    items = [spec(n, DESCRIPTIONS[n], PARAMS.get(n, {}), []) for n in query.available()]
    return items + [
        spec(
            "finish",
            "根据已获得的证据撰写中文解读。refs 是证据编号列表。",
            {"text": {"type": "string"}, "refs": {"type": "array", "items": {"type": "string"}}},
            ["text", "refs"],
        )
    ]


def normalize(query, name, args):
    if (
        name not in query.available()
        or not isinstance(args, dict)
        or set(args) - set(PARAMS.get(name, {}))
    ):
        raise ValueError("工具不可用或含多余参数，代码和日期由服务端指定。")
    if name in PARAMS:
        key, default, allowed = (
            ("sessions", 20, PERIODS) if name == "market" else ("limit", 5, range(1, 9))
        )
        value = args.get(key, default)
        if type(value) is not int or value not in allowed:
            raise ValueError(f"参数 {key} 超出可用范围。")
        return {key: value}
    return {}


def collect(query, store, name, args):
    """Dispatch a validated call with the server-bound scope."""
    return service.collect(query.code, query.as_of, query.offline, store, name, args)
