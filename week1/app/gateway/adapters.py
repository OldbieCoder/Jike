"""协议适配层：封装不同 API 协议在鉴权、请求体结构、响应解析上的差异。"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any


@dataclass
class ParsedChunk:
    content: str | None = None
    finish_reason: str | None = None
    usage: dict[str, int] | None = None


class ProtocolAdapter(ABC):
    """统一协议接口：网关只依赖这几个钩子，不感知具体协议。"""

    def __init__(self, api_key: str):
        self.api_key = api_key

    @abstractmethod
    def auth_headers(self) -> dict[str, str]: ...

    @abstractmethod
    def endpoint(self) -> str: ...

    @abstractmethod
    def build_request_body(
        self,
        model: str,
        messages: list[dict[str, str]],
        temperature: float,
        max_tokens: int,
        response_format: str | None,
    ) -> dict[str, Any]:
        """构造上游请求体（含 stream 相关字段）。temperature/max_tokens 已由网关填默认值。"""

    @abstractmethod
    def parse_chunk(self, raw: dict[str, Any]) -> ParsedChunk:
        """把上游一行 SSE data 解析为统一结构。"""

    def is_done_marker(self, data: str) -> bool:
        """该协议是否用该 data 行表示流结束（如 OpenAI 的 [DONE]）。"""
        return False


class OpenAICompatAdapter(ProtocolAdapter):
    def auth_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}"}

    def endpoint(self) -> str:
        return "/chat/completions"

    def build_request_body(self, model, messages, temperature, max_tokens, response_format):
        body: dict[str, Any] = {
            "model": model,
            "messages": list(messages),
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if response_format == "json_object":
            body["response_format"] = {"type": "json_object"}
            # DeepSeek 等 OpenAI 兼容上游要求提示词中出现 "json" 字样才允许 json_object 模式，
            # 缺失时自动补一条 system 消息，把协议怪癖屏蔽在适配层
            if not any("json" in m.get("content", "").lower() for m in messages):
                body["messages"].insert(0, {"role": "system", "content": "请以 JSON 格式输出。"})
        return body

    def parse_chunk(self, raw: dict[str, Any]) -> ParsedChunk:
        choice = (raw.get("choices") or [{}])[0]
        delta = choice.get("delta") or {}
        usage = raw.get("usage")
        return ParsedChunk(
            content=delta.get("content"),
            finish_reason=choice.get("finish_reason"),
            usage={
                k: usage.get(k)
                for k in ("prompt_tokens", "completion_tokens", "total_tokens")
                if usage.get(k) is not None
            }
            if usage
            else None,
        )

    def is_done_marker(self, data: str) -> bool:
        return data == "[DONE]"


_STOP_REASON_MAP = {"end_turn": "stop", "stop_sequence": "stop", "max_tokens": "length"}


class AnthropicAdapter(ProtocolAdapter):
    """Anthropic Messages 协议适配器（演示用）：x-api-key 鉴权、/v1/messages、事件式 SSE。"""

    def __init__(self, api_key: str):
        super().__init__(api_key)
        self._input_tokens: int | None = None
        self._output_tokens: int | None = None

    def auth_headers(self) -> dict[str, str]:
        return {"x-api-key": self.api_key, "anthropic-version": "2023-06-01"}

    def endpoint(self) -> str:
        return "/v1/messages"

    def build_request_body(self, model, messages, temperature, max_tokens, response_format):
        system_parts = [m["content"] for m in messages if m["role"] == "system"]
        anthropic_messages = [
            {"role": m["role"], "content": m["content"]}
            for m in messages
            if m["role"] in ("user", "assistant")
        ]
        body: dict[str, Any] = {
            "model": model,
            "messages": anthropic_messages,
            "max_tokens": max_tokens,  # Anthropic 协议必填
            "temperature": temperature,
            "stream": True,
        }
        if system_parts:
            body["system"] = "\n".join(system_parts)
        return body

    def parse_chunk(self, raw: dict[str, Any]) -> ParsedChunk:
        event_type = raw.get("type")
        if event_type == "message_start":
            usage = (raw.get("message") or {}).get("usage") or {}
            self._input_tokens = usage.get("input_tokens")
            return ParsedChunk()
        if event_type == "content_block_delta":
            delta = raw.get("delta") or {}
            if delta.get("type") == "text_delta":
                return ParsedChunk(content=delta.get("text"))
            return ParsedChunk()
        if event_type == "message_delta":
            usage = raw.get("usage") or {}
            self._output_tokens = usage.get("output_tokens")
            stop_reason = (raw.get("delta") or {}).get("stop_reason")
            return ParsedChunk(finish_reason=_STOP_REASON_MAP.get(stop_reason, stop_reason))
        if event_type == "message_stop":
            usage = None
            if self._input_tokens is not None or self._output_tokens is not None:
                usage = {
                    "prompt_tokens": self._input_tokens,
                    "completion_tokens": self._output_tokens,
                    "total_tokens": (self._input_tokens or 0) + (self._output_tokens or 0),
                }
            return ParsedChunk(usage=usage)
        return ParsedChunk()
