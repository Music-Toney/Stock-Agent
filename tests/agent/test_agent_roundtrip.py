"""Run with pytest -s. The model is simulated, the other components are real."""

import json

import httpx

from agent.query import Query
from agent.research import make_research


def test_repair_citation_and_save_snapshot(tmp_path, monkeypatch):
    monkeypatch.setenv("STOCK_AGENT_BASE_URL", "https://model.example.test/v1")
    monkeypatch.setenv("STOCK_AGENT_MODEL", "training-double")
    monkeypatch.setenv("STOCK_AGENT_API_KEY", "fake-key")
    monkeypatch.setenv("STOCK_AGENT_DB", str(tmp_path / "local.sqlite3"))
    # 只模拟服务商的 HTTP 响应，实际执行两个本地工具，故意提交一次错误引用。
    turns = [
        [("premium", {}), ("sales", {})],
        [("finish", {"text": "尝试引用不存在的证据。", "refs": ["E9"]})],
        [
            (
                "finish",
                {"text": "价差和销量的统计周期不同，不能直接作因果推断。", "refs": ["E1", "E2"]},
            )
        ],
    ]
    requests = []

    def respond(_transport, request):
        assert str(request.url) == "https://model.example.test/v1/chat/completions"
        req = json.loads(request.content)
        messages = req["messages"]
        number = len(requests)
        requests.append(req)
        print("第", number + 1, "轮工具请求", turns[number])
        if number == 0:
            print("可用工具", [t["function"]["name"] for t in req["tools"]])
        elif number == 1:
            for idx, message in enumerate(messages[-2:]):
                data = json.loads(message["content"])
                assert message["tool_call_id"] == f"step0-{idx}"
                assert data["id"] == f"E{idx + 1}"
                print("证据", data["id"], data["summary"])
        else:
            print("上一步被拒绝", json.loads(messages[-1]["content"])["error"])
        calls = [
            {
                "type": "function",
                "id": f"step{number}-{i}",
                "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)},
            }
            for i, (name, args) in enumerate(turns[number])
        ]
        return httpx.Response(
            200, json={"choices": [{"message": {"role": "assistant", "tool_calls": calls}}]}
        )

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", respond)
    agent = make_research()
    report = agent.run(
        Query(
            code="002594", as_of="2026-12-11", question="A/H 溢价与销量能互相解释吗？", mode="model"
        )
    )
    print("执行轨迹", [(e["tool"], e["detail"]) for e in report["trace"]])
    assert report["status"] == "ok"
    assert len(requests) == 3
    assert report["analysis"]["refs"] == ["E1", "E2"]
    assert "fake-key" not in json.dumps(report)
    assert agent.store.get(report["id"]) == report
