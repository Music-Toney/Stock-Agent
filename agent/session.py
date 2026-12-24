"""Evidence, validation, budgets and trace for a single research run."""

import re
from time import monotonic

from infrastructure.model import ModelError

from . import tools
from .query import OVERVIEW

MAX_SECONDS = 60
MAX_TOOL_CALLS = 12
CORE = {"market", "financial", "announcements"}


def finish(args, cards):
    text, refs = args.get("text"), args.get("refs")
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 3000:
        raise ValueError("解读须为 1 到 3000 字。")
    ids = {c["id"] for c in cards}
    if (
        not isinstance(refs, list)
        or not refs
        or any(not isinstance(r, str) or r not in ids for r in refs)
    ):
        raise ValueError("解读必须引用本轮已获取的证据编号。")
    if set(args) != {"text", "refs"} or set(re.findall(r"E[0-9]+", text)) - set(refs):
        raise ValueError("解读中的证据编号应与 refs 一致，仅提交 text 和 refs。")
    return {"text": text.strip(), "refs": list(dict.fromkeys(refs))}


class Session:
    def __init__(self, store, query, report):
        self.store, self.query, self.report = store, query, report
        self.seen = set()
        self.deadline = monotonic() + MAX_SECONDS

    def check_time(self):
        if monotonic() >= self.deadline:
            raise ModelError(f"研究超时，已达到 {MAX_SECONDS} 秒预算，停止发起新请求。")

    def validate_overview(self, refs, cards):
        if not OVERVIEW.search(self.query.question):
            return
        missing = CORE - {name for name, _ in self.seen}
        if missing:
            raise ValueError("综合研究还需调用 " + "、".join(sorted(missing)))
        omitted = (CORE & {c["tool"] for c in cards}) - {
            c["tool"] for c in cards if c["id"] in refs
        }
        if omitted:
            raise ValueError("综合研究还需引用 " + "、".join(sorted(omitted)))

    def invoke(self, name, args):
        self.check_time()
        started = monotonic()
        entry = {
            "tool": name,
            "label": tools.LABELS.get(name, "提交解读" if name == "finish" else "未知工具"),
            "status": "ok",
            "args": {},
        }
        self.report["trace"].append(entry)
        cards = self.report["cards"]
        fetching = False
        try:
            if name == "finish" and isinstance(args, dict):
                analysis = finish(args, cards)
                self.validate_overview(analysis["refs"], cards)
                self.report["analysis"] = analysis
                entry["detail"] = "引用 " + "、".join(self.report["analysis"]["refs"])
                return {"done": True}
            args = tools.normalize(self.query, name, args)
            entry["args"] = args
            key = (name, tuple(args.items()))
            if key in self.seen:
                raise ValueError("已执行同一查询，请更换工具或提交报告。")
            if len(self.seen) >= MAX_TOOL_CALLS:
                entry.update(
                    status="error", detail=f"已达取证次数上限 {MAX_TOOL_CALLS}，停止发起新请求。"
                )
                raise ModelError(entry["detail"])
            self.seen.add(key)
            fetching = True
            card = tools.collect(self.query, self.store, name, args)
            card.update(id=f"E{len(cards) + 1}", tool=name)
            if card.get("name") and self.report["name"] == self.query.code:
                self.report["name"] = card["name"]
            cards.append(card)
            entry["detail"] = f"{card['id']} · {card['origin']} · {card['as_of']}"
            if (
                card["origin"] != "联网"
                and not self.query.offline
                and name not in ("sales", "premium")
            ):
                self.report["warnings"].append(f"{entry['label']}使用存档，详见数据说明。")
            if name in ("premium", "market"):
                days = {c["tool"]: c["as_of"] for c in cards}
                if "market" in days and "premium" in days and days["market"] != days["premium"]:
                    warning = f"行情截至 {days['market']}，A/H 溢价截至 {days['premium']}，不能按同日比较。"
                    card["notes"].append(warning)
                    if warning not in self.report["warnings"]:
                        self.report["warnings"].append(warning)
            # Only pass the data needed for synthesis. No raw time series, URLs or local paths.
            result = {
                k: card[k]
                for k in ("id", "title", "as_of", "summary", "metrics", "origin", "notes")
            }
            if name == "announcements":
                result["headlines"] = [s["label"] for s in card["sources"]]
            return result
        except (OSError, TypeError, KeyError, IndexError, AttributeError, ValueError) as exc:
            msg = str(exc) if type(exc) is ValueError else "工具返回的数据不完整或格式异常。"
            entry.update(status="error", detail=msg)
            if fetching or self.query.mode == "local":
                self.report["warnings"].append(f"{entry['label']} · {msg}")
            return {"error": msg}
        finally:
            entry["ms"] = round((monotonic() - started) * 1000)
