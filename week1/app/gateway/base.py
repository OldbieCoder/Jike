import asyncio
import json
import time
from collections.abc import AsyncIterator
from typing import Any, ClassVar

import httpx

from .. import config
from .adapters import ProtocolAdapter
from .errors import GatewayStreamError, UpstreamHTTPError

RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class LLMGateway:
    """统一调用入口：编排「重试 → 上游请求 → 流式解析 → 计时 → 产出事件」。

    协议差异全部下沉到 adapter_cls 指向的 ProtocolAdapter；子类只声明差异
    （路由名 model、上游模型名 upstream_model、协议适配器、默认参数）。
    """

    model: ClassVar[str] = ""
    upstream_model: ClassVar[str] = ""
    adapter_cls: ClassVar[type[ProtocolAdapter]] = ProtocolAdapter
    default_temperature: ClassVar[float] = 0.7
    default_max_tokens: ClassVar[int] = 4096

    def __init__(self, client: httpx.AsyncClient, base_url: str, api_key: str):
        self.client = client
        self.base_url = base_url
        self.adapter = self.adapter_cls(api_key)

    async def stream_chat(
        self,
        messages: list[dict[str, str]],
        temperature: float | None = None,
        max_tokens: int | None = None,
        response_format: str | None = None,
    ) -> AsyncIterator[dict]:
        t0 = time.perf_counter()
        ttft: float | None = None
        usage: dict[str, int] | None = None
        finish_reason: str | None = None
        seen_done = False

        temperature = self.default_temperature if temperature is None else temperature
        max_tokens = self.default_max_tokens if max_tokens is None else max_tokens

        def fail(message: str) -> GatewayStreamError:
            return GatewayStreamError(message, ttft, time.perf_counter() - t0)

        url = f"{self.base_url}{self.adapter.endpoint()}"
        headers = self.adapter.auth_headers()
        body = self.adapter.build_request_body(
            self.upstream_model, messages, temperature, max_tokens, response_format
        )

        max_attempts = max(1, config.RETRY_MAX_ATTEMPTS)
        for attempt in range(1, max_attempts + 1):
            try:
                async with self.client.stream("POST", url, headers=headers, json=body) as resp:
                    if resp.status_code != 200:
                        resp_body = (await resp.aread()).decode(errors="replace")[:500]
                        # 预流阶段：可重试状态且未到上限 → 指数退避后重试
                        if resp.status_code in RETRYABLE_STATUS and attempt < max_attempts:
                            await asyncio.sleep(config.RETRY_BACKOFF_SECONDS * 2 ** (attempt - 1))
                            continue
                        raise UpstreamHTTPError(resp.status_code, resp_body)

                    async for line in resp.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if self.adapter.is_done_marker(data):
                            seen_done = True
                            break
                        try:
                            chunk = json.loads(data)
                        except json.JSONDecodeError as exc:
                            raise fail(f"上游返回了无法解析的 SSE 行: {data[:100]!r}") from exc

                        parsed = self.adapter.parse_chunk(chunk)
                        if parsed.content:
                            if ttft is None:
                                ttft = time.perf_counter() - t0
                            yield {"type": "delta", "content": parsed.content}
                        if parsed.finish_reason:
                            finish_reason = parsed.finish_reason
                        if parsed.usage:
                            usage = parsed.usage
            except UpstreamHTTPError:
                raise
            except httpx.RequestError as exc:
                # 流已开始产出（ttft 已记录）则不重试，直接降级为流错误
                if attempt < max_attempts and ttft is None:
                    await asyncio.sleep(config.RETRY_BACKOFF_SECONDS * 2 ** (attempt - 1))
                    continue
                raise fail(f"上游请求失败: {exc}") from exc
            break

        if not seen_done and finish_reason is None and usage is None:
            raise fail("上游流意外中断（未收到结束标记/usage）")

        if usage:
            yield {"type": "usage", **usage}
        yield {
            "type": "done",
            "finish_reason": finish_reason or "stop",
            "ttft_ms": round(ttft * 1000, 1) if ttft is not None else None,
            "total_time_ms": round((time.perf_counter() - t0) * 1000, 1),
            "model": self.model,
        }
