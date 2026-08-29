"""本地假上游（端口 9001）：用于验证指数退避重试、response_format 与模板注入的透传。

用法：
  MOCK_FAIL_429=2 .venv/Scripts/python.exe tests/mock_upstream.py   # 前 2 次返回 429，之后成功
  MOCK_FAIL_500=3 .venv/Scripts/python.exe tests/mock_upstream.py
再以 BASE_URL=http://127.0.0.1:9001/v1 启动主服务指向它。
GET /__inspect 查看最近一次收到的请求体。
"""

import json
import os

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

app = FastAPI()

_fail_429_left = int(os.getenv("MOCK_FAIL_429", "0"))
_fail_500_left = int(os.getenv("MOCK_FAIL_500", "0"))
last_payload: dict | None = None


@app.post("/v1/chat/completions")
async def chat_completions(request: Request):
    global _fail_429_left, _fail_500_left, last_payload
    payload = await request.json()
    last_payload = payload

    if _fail_429_left > 0:
        _fail_429_left -= 1
        return JSONResponse({"error": {"message": "mock rate limited"}}, status_code=429)
    if _fail_500_left > 0:
        _fail_500_left -= 1
        return JSONResponse({"error": {"message": "mock internal error"}}, status_code=500)

    def gen():
        for i in range(1, 4):
            chunk = {"choices": [{"delta": {"content": f"第{i}块"}, "finish_reason": None}]}
            yield f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n"
        final = {
            "choices": [{"delta": {}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30},
        }
        yield f"data: {json.dumps(final, ensure_ascii=False)}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream")


@app.get("/__inspect")
async def inspect():
    return {"last_payload": last_payload}


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=9001, log_level="warning")
