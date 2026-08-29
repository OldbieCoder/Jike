from typing import ClassVar

from . import register
from .adapters import OpenAICompatAdapter
from .base import LLMGateway


@register("deepseek-v4-pro")
class DeepSeekProGateway(LLMGateway):
    model: ClassVar[str] = "deepseek-v4-pro"
    upstream_model: ClassVar[str] = "deepseek-v4-pro"
    adapter_cls: ClassVar[type[OpenAICompatAdapter]] = OpenAICompatAdapter
    default_temperature: ClassVar[float] = 0.7
    default_max_tokens: ClassVar[int] = 8192
