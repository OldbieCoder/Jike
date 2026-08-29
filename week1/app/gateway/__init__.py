"""LLM 网关注册表：实现类通过 @register(model) 自注册，按模型名路由。"""

from typing import TypeVar

from .base import LLMGateway
from .errors import GatewayStreamError, ModelNotSupportedError, UpstreamHTTPError

_GATEWAYS: dict[str, type[LLMGateway]] = {}

GatewayT = TypeVar("GatewayT", bound=type[LLMGateway])


def register(model: str):
    def decorator(cls: GatewayT) -> GatewayT:
        _GATEWAYS[model] = cls
        return cls

    return decorator


def get_gateway(model: str, *args, **kwargs) -> LLMGateway:
    cls = _GATEWAYS.get(model)
    if cls is None:
        raise ModelNotSupportedError(model, sorted(_GATEWAYS))
    return cls(*args, **kwargs)


# 导入实现模块，触发 @register 注册
from . import claude_demo, deepseek_flash, deepseek_pro  # noqa: E402,F401

__all__ = [
    "LLMGateway",
    "register",
    "get_gateway",
    "GatewayStreamError",
    "ModelNotSupportedError",
    "UpstreamHTTPError",
]
