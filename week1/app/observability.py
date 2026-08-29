"""调用记录：JSONL 持久化 + 内存环形缓冲 + 按模型聚合指标。"""

import asyncio
import json
import time
from collections import deque
from pathlib import Path

LOG_DIR = Path(__file__).parent.parent / "logs"
LOG_FILE = LOG_DIR / "calls.jsonl"

_write_lock = asyncio.Lock()
_buffer: deque[dict] = deque(maxlen=500)


def ensure_dir() -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)


async def record_call(record: dict) -> None:
    record = {"ts": round(time.time(), 3), **record}
    _buffer.append(record)
    line = json.dumps(record, ensure_ascii=False)
    async with _write_lock:
        # 单行小写入足够快，锁内同步写保证并发下不截断
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")


def get_metrics() -> dict:
    by_model: dict[str, dict] = {}
    for r in _buffer:
        m = by_model.setdefault(
            r.get("model", "unknown"),
            {
                "calls": 0,
                "ttft_ms_sum": 0.0,
                "ttft_ms_count": 0,
                "total_ms_sum": 0.0,
                "total_ms_count": 0,
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0,
            },
        )
        m["calls"] += 1
        if r.get("ttft_ms") is not None:
            m["ttft_ms_sum"] += r["ttft_ms"]
            m["ttft_ms_count"] += 1
        if r.get("total_time_ms") is not None:
            m["total_ms_sum"] += r["total_time_ms"]
            m["total_ms_count"] += 1
        m["prompt_tokens"] += r.get("prompt_tokens") or 0
        m["completion_tokens"] += r.get("completion_tokens") or 0
        m["total_tokens"] += r.get("total_tokens") or 0

    result = {}
    for model, m in by_model.items():
        result[model] = {
            "calls": m["calls"],
            "avg_ttft_ms": round(m["ttft_ms_sum"] / m["ttft_ms_count"], 1) if m["ttft_ms_count"] else None,
            "avg_total_time_ms": round(m["total_ms_sum"] / m["total_ms_count"], 1) if m["total_ms_count"] else None,
            "prompt_tokens": m["prompt_tokens"],
            "completion_tokens": m["completion_tokens"],
            "total_tokens": m["total_tokens"],
        }
    return {"by_model": result, "recent": list(_buffer)[-20:]}
