import json

import pytest


def ask(**kwargs):
    from agent.query import Query

    return Query(**{"code": "002594", "question": "综合研究", "offline": True, **kwargs})


def test_real_byd_and_history(tmp_path):
    from agent.research import Research

    app = Research(tmp_path / "test.db")
    report = app.run(ask(question="看看 A/H 溢价和销量", as_of="2026-12-11"))
    assert {c["tool"] for c in report["cards"]} == {"premium", "sales"}
    assert report["status"] == "ok" and len(report["trace"]) == 2
    assert app.store.get(report["id"]) == report
    assert app.store.recent()[0]["code"] == "002594"


def test_we_have_an_offline_byd_overview(tmp_path):
    from agent.research import Research

    r = Research(tmp_path / "test.db").run(ask())
    assert {"market", "financial", "premium", "sales"} == {c["tool"] for c in r["cards"]}
    assert r["status"] == "ok"
    assert "本地" in r["cards"][0]["origin"]
    cards = {c["tool"]: c for c in r["cards"]}
    assert "披露日" in str(cards["financial"]["notes"])
    for tool in ("premium", "sales"):
        assert cards[tool]["as_of"] in str(cards[tool]["notes"])


def test_no_silent_fallback_to_another_equity(tmp_path):
    from agent.research import Research

    app = Research(tmp_path / "test.db")
    result = app.run(ask(code="600519", question="看一下财报和行情"))
    assert not result["cards"] and result["status"] == "unavailable"
    assert "比亚迪" not in str(result)
    for args in [
        {"code": "AAPL"},
        {"as_of": "2999-04-30"},
        {"question": "   "},
        {"code": "600519", "question": "分析 000001"},
        {"offline": True, "mode": "model"},
    ]:
        with pytest.raises(ValueError):
            ask(**args)


def test_cache_is_scoped_by_code_window_and_cutoff(tmp_path, monkeypatch):
    from agent import research
    from market_data import market

    app = research.Research(tmp_path / "test.db")
    calls = []

    def spy(code, as_of, sessions):
        calls.append((code, sessions))
        return market.price_card(
            [("2026-10-01", 12)],
            sessions,
            "样例",
            {"label": "源", "url": "https://example.org"},
            "测试",
        )

    monkeypatch.setattr(market, "prices", spy)
    r = app.run(ask(code="600519", question="近 60 日行情", offline=False))
    assert r["cards"][0]["origin"] == "联网" and calls == [("600519", 60)]
    r = app.run(ask(code="600519", question="近60日行情"))
    assert r["cards"][0]["origin"] == "缓存" and len(calls) == 1
    for kwargs in (
        {"code": "600519", "as_of": "2025-11-01"},
        {"code": "600000"},
        {"code": "600519", "question": "20日行情"},
    ):
        assert not app.run(ask(**{"question": "近60日行情", **kwargs}))["cards"]


def call(name, args=None):
    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": "one",
                "type": "function",
                "function": {"name": name, "arguments": json.dumps(args or {})},
            }
        ],
    }


class Driver:
    def __init__(self, *turns):
        self.turns = iter(turns)
        self.inputs = []

    def complete(self, messages, tools):
        self.inputs.append(json.loads(json.dumps(messages)))
        return next(self.turns)


def test_model_evidence_checks_and_argument_validation(tmp_path):
    from agent.research import Research

    model = Driver(
        call("premium", {"code": "600519"}),
        call("premium"),
        call("finish", {"text": "证据不足", "refs": ["E90"]}),
        call("finish", {"text": "历史分位不表示未来下跌概率。", "refs": ["E1"]}),
    )
    result = Research(tmp_path / "db", model).run(ask(question="溢价", mode="model", offline=False))
    assert len(result["cards"]) == 1 and result["analysis"]["refs"] == ["E1"]
    assert "error" in model.inputs[1][-1]["content"]
    assert "error" in model.inputs[3][-1]["content"]
    assert model.inputs[2][-1]["tool_call_id"] == "one"
    assert "series" not in model.inputs[2][-1]["content"]


def test_model_loop_has_a_budget(tmp_path):
    from agent.research import Research

    model = Driver(*[call("unknown") for _ in range(20)])
    result = Research(tmp_path / "db", model).run(ask(question="销量", mode="model", offline=False))
    assert 0 < len(model.inputs) <= 6 and result["status"] == "unavailable"
    assert not result["analysis"]


def test_no_model_is_explicit(tmp_path):
    from agent.research import Research

    with pytest.raises(ValueError, match="模型"):
        Research(tmp_path / "db").run(ask(mode="model", offline=False))


def test_partial_success_with_remote_error(tmp_path, monkeypatch):
    from agent.research import Research
    from market_data import market

    def failure(*args, **kwargs):
        raise ValueError("公告服务异常")

    monkeypatch.setattr(market, "announcements", failure)
    r = Research(tmp_path / "test.db").run(ask(question="溢价和公告", offline=False))
    assert len(r["cards"]) == 1 and r["status"] == "partial"
    assert "公告服务异常" in str(r["trace"])


@pytest.mark.parametrize(
    "question", ["2024 年年报", "2025-04-25 收盘价", "截至 4 月 25 日的股价", "2024Q3 财报"]
)
def test_absolute_dates_need_explicit_cutoff(question):
    with pytest.raises(ValueError, match="截止日期"):
        ask(question=question)


def test_calendar_day_is_not_a_trading_window():
    from agent.query import plan

    q = ask(question="截至 4 月 25 日的近 60 个交易日股价", as_of="2025-04-25")
    assert plan(q) == [("market", {"sessions": 60})]
    assert plan(ask(question="截至4月25日的股价", as_of="2025-04-25")) == [
        ("market", {"sessions": 20})
    ]


def _card(name, day, origin="联网"):
    return {
        "title": name,
        "as_of": day,
        "origin": origin,
        "summary": name,
        "metrics": [],
        "notes": [],
        "sources": [],
    }


def test_model_overview_requires_attempts_and_citations_even_on_partial_failure(
    tmp_path, monkeypatch
):
    from agent import research, session

    def collect(query, store, name, args):
        if name == "financial":
            raise ValueError("财报源不可用")
        return _card(name, "2025-04-25")

    monkeypatch.setattr(session.tools, "collect", collect)
    early = call("finish", {"text": "仅有行情。", "refs": ["E1"]})
    model = Driver(
        call("market"),
        early,
        call("financial"),
        call("announcements"),
        early,
        call("finish", {"text": "财报缺失。", "refs": ["E1", "E2"]}),
    )
    report = research.Research(tmp_path / "db", model).run(ask(mode="model", offline=False))
    assert "financial" in model.inputs[2][-1]["content"]
    assert "announcements" in model.inputs[5][-1]["content"]
    assert report["analysis"]["refs"] == ["E1", "E2"]
    assert report["status"] == "partial" and "财报源不可用" in str(report["warnings"])


def test_misaligned_price_and_premium_dates_are_visible_to_model(tmp_path, monkeypatch):
    from agent import research, session

    def collect(query, store, name, args):
        if name == "premium":
            return _card(name, "2025-04-24", "本地")
        return _card(name, "2025-04-25")

    monkeypatch.setattr(session.tools, "collect", collect)
    model = Driver(
        call("premium"),
        call("market"),
        call("finish", {"text": "日期不同。", "refs": ["E1", "E2"]}),
    )
    report = research.Research(tmp_path / "db", model).run(
        ask(question="能对照下两者吗", as_of="2025-04-25", mode="model", offline=False)
    )
    assert report["status"] == "partial"
    for day in ("2025-04-24", "2025-04-25"):
        assert day in str(report["warnings"])
        assert day in model.inputs[-1][-1]["content"]


def test_soft_deadline_preserves_evidence_and_stops_before_next_request(tmp_path, monkeypatch):
    from agent import research, session

    clock = [0.0]
    monkeypatch.setattr(session, "monotonic", lambda: clock[0])

    def slow_collect(query, store, name, args):
        clock[0] += 600
        return _card(name, "2025-04-25")

    monkeypatch.setattr(session.tools, "collect", slow_collect)
    model = Driver(call("market"), call("finish", {"text": "行情。", "refs": ["E1"]}))
    report = research.Research(tmp_path / "db", model).run(
        ask(question="行情", mode="model", offline=False)
    )
    assert len(model.inputs) == len(report["cards"]) == 1
    assert report["status"] == "partial" and "超时" in str(report["warnings"])
    local = research.Research(tmp_path / "db").run(ask(question="行情和财报"))
    assert len(local["cards"]) == 1 and local["status"] == "partial"


def test_total_query_budget_across_turns(tmp_path, monkeypatch):
    from agent import research, session

    monkeypatch.setattr(session, "MAX_TOOL_CALLS", 1)
    monkeypatch.setattr(session.tools, "collect", lambda q, s, n, a: _card(n, "2025-04-25"))
    model = Driver(call("market"), call("announcements"))
    report = research.Research(tmp_path / "db", model).run(ask(mode="model", offline=False))
    assert len(report["cards"]) == 1 and report["status"] == "partial"
    assert "取证次数" in str(report["warnings"])
    assert report["trace"][-1]["status"] == "error"


def test_offline_by_company_requires_no_model_and_forbids_credential_leak(tmp_path):
    from agent.research import Research

    model = Driver(call("sales"), call("finish", {"text": "阅读公告原文。", "refs": ["E1"]}))
    model.model = "my-dev-model"
    result = Research(tmp_path / "test.db", model).run(
        ask(question="月度销量", mode="model", offline=False)
    )
    assert result["model_name"] == "my-dev-model"
    assert result["status"] == "ok"
    assert "byd_tracker" not in str(model.inputs)
    assert "reasoning_content" not in str(result)


def test_unsourced_textual_refs_are_rejected(tmp_path):
    from agent.research import Research

    model = Driver(
        call("sales"),
        call("finish", {"text": "销量 E99", "refs": ["E1"]}),
        call("finish", {"text": "销量 E1", "refs": ["E1"]}),
    )
    report = Research(tmp_path / "test.db", model).run(
        ask(question="月度销量", mode="model", offline=False)
    )
    assert report["analysis"]["text"] == "销量 E1"
