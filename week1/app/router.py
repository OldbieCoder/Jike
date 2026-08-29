import json
from collections.abc import AsyncIterator

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from . import config, observability, prompts
from .errors import ApiError, ErrorCode
from .gateway import GatewayStreamError, ModelNotSupportedError, UpstreamHTTPError, get_gateway
from .schemas import ChatRequest, RenderRequest

router = APIRouter()


def format_sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _ms(seconds: float | None) -> float | None:
    return round(seconds * 1000, 1) if seconds is not None else None


def _upstream_error_code(status_code: int) -> str:
    if status_code in (401, 403):
        return ErrorCode.UPSTREAM_AUTH_ERROR
    if status_code == 429:
        return ErrorCode.UPSTREAM_RATE_LIMITED
    if status_code >= 500:
        return ErrorCode.UPSTREAM_UNAVAILABLE
    return ErrorCode.UPSTREAM_ERROR


def _render_prompt_or_raise(ref) -> dict:
    try:
        return prompts.render(ref.name, ref.version, ref.variables)
    except prompts.PromptNotFoundError as exc:
        raise ApiError(ErrorCode.PROMPT_NOT_FOUND, str(exc), 400)
    except prompts.PromptVersionNotFoundError as exc:
        raise ApiError(ErrorCode.PROMPT_VERSION_NOT_FOUND, str(exc), 400)
    except prompts.PromptRenderError as exc:
        raise ApiError(ErrorCode.PROMPT_RENDER_ERROR, str(exc), 400)


@router.get("/api/prompts")
async def list_prompts():
    return {"templates": prompts.list_templates()}


@router.post("/api/prompts/render")
async def render_prompt(req: RenderRequest):
    return _render_prompt_or_raise(req)


@router.get("/api/metrics")
async def metrics():
    return observability.get_metrics()


@router.post("/api/chat")
async def chat(req: ChatRequest, request: Request) -> StreamingResponse:
    limiter = request.app.state.limiter
    if not await limiter.allow(req.model):
        await observability.record_call(
            {"model": req.model, "error_code": ErrorCode.RATE_LIMITED}
        )
        raise ApiError(ErrorCode.RATE_LIMITED, f"模型 {req.model} 请求过于频繁，请稍后重试", 429)

    messages = [m.model_dump() for m in req.messages]
    if req.prompt_template:
        rendered = _render_prompt_or_raise(req.prompt_template)
        messages.insert(0, {"role": rendered["role"], "content": rendered["content"]})

    try:
        gateway = get_gateway(req.model, request.app.state.client, config.BASE_URL, config.API_KEY)
    except ModelNotSupportedError as exc:
        raise ApiError(ErrorCode.MODEL_NOT_SUPPORTED, str(exc), 400, {"supported_models": exc.supported})

    async def gen() -> AsyncIterator[str]:
        usage: dict | None = None
        ttft: float | None = None
        total: float | None = None
        finish_reason: str | None = None
        error_code: str | None = None
        try:
            async for event in gateway.stream_chat(
                messages, req.temperature, req.max_tokens, req.response_format
            ):
                if event["type"] == "usage":
                    usage = event
                elif event["type"] == "done":
                    ttft = event.get("ttft_ms")
                    total = event.get("total_time_ms")
                    finish_reason = event["finish_reason"]
                yield format_sse(event["type"], event)
        except GatewayStreamError as exc:
            error_code = ErrorCode.STREAM_ERROR
            finish_reason = "error"
            ttft = _ms(exc.ttft)
            total = _ms(exc.total_time)
            yield format_sse("error", {"type": "error", "code": error_code, "message": exc.message})
            yield format_sse(
                "done",
                {
                    "type": "done",
                    "finish_reason": "error",
                    "ttft_ms": ttft,
                    "total_time_ms": total,
                    "model": gateway.model,
                },
            )
        except UpstreamHTTPError as exc:
            error_code = _upstream_error_code(exc.status_code)
            finish_reason = "error"
            yield format_sse(
                "error",
                {
                    "type": "error",
                    "code": error_code,
                    "message": f"上游返回 {exc.status_code}: {exc.body[:200]}",
                },
            )
            yield format_sse(
                "done",
                {
                    "type": "done",
                    "finish_reason": "error",
                    "ttft_ms": None,
                    "total_time_ms": None,
                    "model": gateway.model,
                },
            )
        finally:
            await observability.record_call(
                {
                    "model": req.model,
                    "prompt_tokens": usage.get("prompt_tokens") if usage else None,
                    "completion_tokens": usage.get("completion_tokens") if usage else None,
                    "total_tokens": usage.get("total_tokens") if usage else None,
                    "ttft_ms": ttft,
                    "total_time_ms": total,
                    "finish_reason": finish_reason,
                    "error_code": error_code,
                }
            )

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
