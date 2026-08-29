from typing import ClassVar

from . import register
from .adapters import OpenAICompatAdapter
from .base import LLMGateway


@register("deepseek-v4-flash")
class DeepSeekFlashGateway(LLMGateway):
    model: ClassVar[str] = "deepseek-v4-flash"
    upstream_model: ClassVar[str] = "deepseek-v4-flash"
    adapter_cls: ClassVar[type[OpenAICompatAdapter]] = OpenAICompatAdapter
    default_temperature: ClassVar[float] = 0.3
    default_max_tokens: ClassVar[int] = 4096
