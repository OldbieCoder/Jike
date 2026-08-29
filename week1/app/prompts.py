"""提示词版本管理：JSON 文件存储、{{变量}} 替换、按版本引用。"""

import json
import re
from pathlib import Path

_VAR_RE = re.compile(r"\{\{(\w+)\}\}")

PROMPTS_FILE = Path(__file__).parent.parent / "data" / "prompts.json"

_templates: list[dict] = []


class PromptNotFoundError(Exception):
    def __init__(self, name: str):
        super().__init__(f"提示词模板不存在: {name}")


class PromptVersionNotFoundError(Exception):
    def __init__(self, name: str, version: str):
        super().__init__(f"模板 {name} 的版本不存在: {version}")


class PromptRenderError(Exception):
    pass


def load() -> None:
    global _templates
    with open(PROMPTS_FILE, encoding="utf-8") as f:
        _templates = json.load(f).get("templates", [])


def extract_variables(content: str) -> list[str]:
    return sorted(set(_VAR_RE.findall(content)))


def _version_key(version: str) -> tuple[int, ...]:
    try:
        return tuple(int(p) for p in version.split("."))
    except ValueError:
        return (0,)


def _find(name: str, version: str | None) -> dict:
    candidates = [t for t in _templates if t["name"] == name]
    if not candidates:
        raise PromptNotFoundError(name)
    if version is None:
        return max(candidates, key=lambda t: _version_key(t["version"]))
    for t in candidates:
        if t["version"] == version:
            return t
    raise PromptVersionNotFoundError(name, version)


def list_templates() -> list[dict]:
    grouped: dict[str, list[dict]] = {}
    for t in _templates:
        grouped.setdefault(t["name"], []).append(t)
    result = []
    for name, versions in grouped.items():
        versions.sort(key=lambda t: _version_key(t["version"]))
        result.append(
            {
                "name": name,
                "latest_version": versions[-1]["version"],
                "versions": [
                    {
                        "version": t["version"],
                        "role": t.get("role", "system"),
                        "content": t["content"],
                        "variables": extract_variables(t["content"]),
                    }
                    for t in versions
                ],
            }
        )
    return result


def render(name: str, version: str | None = None, variables: dict[str, str] | None = None) -> dict:
    variables = variables or {}
    template = _find(name, version)
    missing = [v for v in extract_variables(template["content"]) if v not in variables]
    if missing:
        raise PromptRenderError(f"模板 {name} 缺少变量: {', '.join(missing)}")
    content = _VAR_RE.sub(lambda m: str(variables[m.group(1)]), template["content"])
    return {
        "name": name,
        "version": template["version"],
        "role": template.get("role", "system"),
        "content": content,
    }
