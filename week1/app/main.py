from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from . import config, observability, prompts
from .errors import ApiError, ErrorCode
from .ratelimit import SlidingWindowLimiter
from .router import router


@asynccontextmanager
async def lifespan(app: FastAPI):
    observability.ensure_dir()
    prompts.load()
    app.state.client = httpx.AsyncClient(
        timeout=httpx.Timeout(config.TIMEOUT_READ, connect=config.TIMEOUT_CONNECT)
    )
    app.state.limiter = SlidingWindowLimiter(config.RATE_LIMIT_PER_MIN, config.DEFAULT_RATE_LIMIT_PER_MIN)
    yield
    await app.state.client.aclose()


app = FastAPI(title="LLM Gateway Chat", lifespan=lifespan)


@app.exception_handler(ApiError)
async def api_error_handler(request: Request, exc: ApiError):
    body = {"code": exc.code, "message": exc.message}
    if exc.extra:
        body.update(exc.extra)
    return JSONResponse(status_code=exc.http_status, content=body)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    return JSONResponse(
        status_code=422,
        content={"code": ErrorCode.VALIDATION_ERROR, "message": "请求参数校验失败", "detail": exc.errors()},
    )


app.include_router(router)
app.mount("/", StaticFiles(directory=Path(__file__).parent.parent / "static", html=True), name="static")
