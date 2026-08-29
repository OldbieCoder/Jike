import os

from dotenv import load_dotenv

load_dotenv()

BASE_URL = os.getenv("BASE_URL", "https://api.deepseek.com/v1").rstrip("/")
API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")

TIMEOUT_CONNECT = 10.0
TIMEOUT_READ = 120.0

RETRY_MAX_ATTEMPTS = int(os.getenv("RETRY_MAX_ATTEMPTS", "3"))
RETRY_BACKOFF_SECONDS = float(os.getenv("RETRY_BACKOFF_SECONDS", "0.5"))


def parse_rate_limits(raw: str | None) -> dict[str, int]:
    limits: dict[str, int] = {}
    for part in (raw or "").split(","):
        part = part.strip()
        if not part:
            continue
        name, _, num = part.partition(":")
        try:
            limits[name.strip()] = int(num.strip())
        except ValueError:
            continue
    return limits


# 如 "deepseek-v4-pro:5,deepseek-v4-flash:10"，未配置的模型用默认值
RATE_LIMIT_PER_MIN = parse_rate_limits(os.getenv("RATE_LIMIT_PER_MIN"))
DEFAULT_RATE_LIMIT_PER_MIN = int(os.getenv("DEFAULT_RATE_LIMIT_PER_MIN", "60"))
