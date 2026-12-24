from dataclasses import dataclass

import httpx


class ModelError(RuntimeError):
    pass


@dataclass(frozen=True, repr=False)
class ChatModel:
    endpoint: str
    model: str
    api_key: str
    timeout: float = 25.0

    def __post_init__(self) -> None:
        try:
            url = httpx.URL(self.endpoint)
        except httpx.InvalidURL:
            raise ModelError("模型接口地址无效。") from None
        local_http = url.scheme == "http" and url.host in {"localhost", "127.0.0.1", "::1"}
        if not url.host or (url.scheme != "https" and not local_http):
            raise ModelError("模型接口须使用 HTTPS，仅本机可使用 HTTP。")

    def complete(self, messages: list[dict], tools: list[dict]) -> dict:
        body = {"model": self.model, "messages": messages}
        if tools:
            body["tools"] = tools
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        try:
            response = httpx.post(
                self.endpoint,
                json=body,
                headers=headers,
                timeout=self.timeout,
                follow_redirects=False,
            )
        except httpx.TimeoutException:
            raise ModelError("模型请求超时。") from None
        except httpx.RequestError:
            raise ModelError("无法连接模型服务。") from None
        if not response.is_success:
            raise ModelError(f"模型请求失败，HTTP {response.status_code}。")
        try:
            message = response.json()["choices"][0]["message"]
        except (ValueError, TypeError, KeyError, IndexError):
            raise ModelError("模型响应格式无效。") from None
        if not isinstance(message, dict) or message.get("role") != "assistant":
            raise ModelError("模型未返回助手消息。")
        calls = message.get("tool_calls")
        if calls is not None and (
            not isinstance(calls, list) or not all(_valid_call(call) for call in calls)
        ):
            raise ModelError("模型返回的工具调用格式无效。")
        content = message.get("content")
        if not calls and not (isinstance(content, str) and content.strip()):
            raise ModelError("模型未返回文本或工具调用。")
        return message


def _valid_call(call: object) -> bool:
    if not isinstance(call, dict) or call.get("type") != "function":
        return False
    function = call.get("function")
    return (
        isinstance(call.get("id"), str)
        and bool(call["id"])
        and isinstance(function, dict)
        and isinstance(function.get("name"), str)
        and bool(function["name"])
        and isinstance(function.get("arguments"), str)
    )
