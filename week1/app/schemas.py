from typing import Literal

from pydantic import BaseModel, Field


class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str


class PromptTemplateRef(BaseModel):
    name: str
    version: str | None = None
    variables: dict[str, str] = Field(default_factory=dict)


class ChatRequest(BaseModel):
    model: str = "deepseek-v4-pro"
    messages: list[ChatMessage] = Field(min_length=1)
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    max_tokens: int | None = Field(default=None, gt=0)
    response_format: Literal["json_object"] | None = None
    prompt_template: PromptTemplateRef | None = None


class RenderRequest(BaseModel):
    name: str
    version: str | None = None
    variables: dict[str, str] = Field(default_factory=dict)
