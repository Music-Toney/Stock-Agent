import json

import httpx
import pytest

from infrastructure.model import ChatModel, ModelError

ENDPOINT = "https://api.example.test/v1/chat/completions"


@pytest.fixture
def mock_api(monkeypatch):
    def install(handler):
        transport = httpx.MockTransport(handler)
        monkeypatch.setattr(
            httpx.HTTPTransport, "handle_request", lambda _, req: transport.handle_request(req)
        )

    return install


def test_preserves_parallel_calls_and_reasoning(mock_api):
    messages = [{"role": "user", "content": "比较两只股票"}]
    tools = [{"type": "function", "function": {"name": "quote"}}]
    reply = {
        "role": "assistant",
        "content": None,
        "reasoning_content": "需要两份行情。",
        "tool_calls": [
            {
                "id": symbol,
                "type": "function",
                "function": {"name": "quote", "arguments": json.dumps({"symbol": symbol})},
            }
            for symbol in ("AAA", "BBB")
        ],
    }

    def handler(request):
        assert request.method == "POST"
        assert request.url == ENDPOINT
        assert request.headers["authorization"] == "Bearer fake-token"
        assert request.extensions["timeout"]["read"] == 12.0
        body = json.loads(request.content)
        assert body["model"] == "demo"
        assert body["messages"] == messages
        assert body["tools"] == tools
        return httpx.Response(200, json={"choices": [{"message": reply}]})

    mock_api(handler)
    model = ChatModel(ENDPOINT, "demo", "fake-token", timeout=12.0)
    assert model.complete(messages, tools) == reply


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "[::1]"])
def test_local_server_without_token_or_tools(mock_api, host):
    reply = {"role": "assistant", "content": "结果"}

    def handler(request):
        assert "authorization" not in request.headers
        assert "tools" not in json.loads(request.content)
        return httpx.Response(200, json={"choices": [{"message": reply}]})

    mock_api(handler)
    local = ChatModel(f"http://{host}:8080/v1/chat/completions", "demo", "")
    assert local.complete([], []) == reply


@pytest.mark.parametrize("endpoint", ["http://localhost.example.test/x", "ftp://localhost/x", "/x"])
def test_unsafe_endpoint_never_sends_token(mock_api, endpoint):
    mock_api(lambda _: pytest.fail("unsafe endpoint received a request"))
    with pytest.raises(ModelError):
        ChatModel(endpoint, "demo", "fake-token").complete([], [])


@pytest.mark.parametrize("status", [307, 401, 503])
def test_http_errors_reveal_only_status_and_do_not_follow_redirects(mock_api, status):
    def handler(request):
        assert request.url == ENDPOINT
        return httpx.Response(status, text="private", headers={"Location": "/private"})

    mock_api(handler)
    with pytest.raises(ModelError, match=str(status)) as exc:
        ChatModel(ENDPOINT, "demo", "fake-token").complete([], [])
    assert "private" not in str(exc.value)


@pytest.mark.parametrize("error", [httpx.ReadTimeout, httpx.ConnectError])
def test_network_error_is_sanitized(mock_api, error):
    def handler(request):
        raise error("private", request=request)

    mock_api(handler)
    with pytest.raises(ModelError) as exc:
        ChatModel(ENDPOINT, "demo", "fake-token").complete([], [])
    assert "private" not in str(exc.value)


@pytest.mark.parametrize(
    "payload",
    [
        "private",
        {"choices": []},
        {"choices": [{"message": None}]},
        {"choices": [{"message": {"role": "user", "content": "private"}}]},
        {"choices": [{"message": {"role": "assistant", "content": " "}}]},
        {"choices": [{"message": {"role": "assistant", "tool_calls": {}}}]},
        {"choices": [{"message": {"role": "assistant", "tool_calls": [{"id": "private"}]}}]},
    ],
)
def test_malformed_response_is_sanitized(mock_api, payload):
    content = payload if isinstance(payload, str) else json.dumps(payload)
    mock_api(lambda _: httpx.Response(200, content=content))
    with pytest.raises(ModelError) as exc:
        ChatModel(ENDPOINT, "demo", "fake-token").complete([], [])
    assert "private" not in str(exc.value)
