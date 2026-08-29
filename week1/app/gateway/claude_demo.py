from typing import ClassVar

from .. import config
from . import register
from .adapters import AnthropicAdapter
from .base import LLMGateway


@register("claude-demo")
class ClaudeDemoGateway(LLMGateway):
    """演示 Anthropic 协议适配器：请求会走 /v1/messages 与 x-api-key 鉴权。

    当前 BASE_URL 指向 DeepSeek，无真实 Anthropic 端点，调用会返回清晰的上游错误。
    鉴权 key 使用 .env 中的 ANTHROPIC_API_KEY。
    """

    model: ClassVar[str] = "claude-demo"
    upstream_model: ClassVar[str] = "claude-3-5-haiku-20241022"
    adapter_cls: ClassVar[type[AnthropicAdapter]] = AnthropicAdapter
    default_temperature: ClassVar[float] = 0.5
    default_max_tokens: ClassVar[int] = 4096

    def __init__(self, client, base_url: str, api_key: str):
        super().__init__(client, base_url, config.ANTHROPIC_API_KEY)
