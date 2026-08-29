# LLM Gateway Chat

基于 FastAPI 的 LLM 流式聊天项目：统一抽象层按 `model` 字段路由到不同协议适配器，SSE 流式返回，支持结构化输出与提示词版本管理，具备可观测性与韧性能力（统一错误码、指数退避重试、按模型独立限流）。

- 后端：FastAPI + httpx（手写流式调用，不依赖 openai SDK）
- 协议适配：OpenAI 兼容协议（`deepseek-v4-pro` / `deepseek-v4-flash`）+ Anthropic 协议演示（`claude-demo`）
- 前端：单文件 HTML+JS，`fetch` + `ReadableStream` 解析 SSE，含指标面板，无框架无构建

## 目录结构

```
.
├── app/
│   ├── main.py               # FastAPI 入口：lifespan 初始化、异常处理器、托管静态页
│   ├── config.py             # 从 .env 加载 BASE_URL / API_KEY / 重试 / 限流配置
│   ├── errors.py             # 统一错误码 ErrorCode + ApiError
│   ├── schemas.py            # pydantic 请求模型（ChatMessage / ChatRequest / RenderRequest）
│   ├── router.py             # /api/chat、/api/prompts、/api/metrics 端点
│   ├── prompts.py            # 提示词模板管理（加载/变量提取/渲染/版本选择）
│   ├── observability.py      # 调用记录（JSONL 落盘 + 环形缓冲 + 聚合指标）
│   ├── ratelimit.py          # 按模型独立滑动窗口限流
│   └── gateway/              # 网关 + 协议适配层
│       ├── base.py           # LLMGateway：统一调用入口（重试/流式解析/计时/事件产出）
│       ├── adapters.py       # ProtocolAdapter ABC + OpenAICompatAdapter + AnthropicAdapter
│       ├── errors.py         # 网关内部异常
│       ├── deepseek_pro.py / deepseek_flash.py / claude_demo.py   # @register 声明式实现
│       └── __init__.py       # 注册表：register 装饰器 + get_gateway 工厂
├── data/
│   └── prompts.json          # 提示词模板（name/version/role/content）
├── logs/                     # 运行时生成的调用记录（calls.jsonl）
├── static/
│   └── index.html            # 前端页面（全部逻辑）
├── tests/
│   └── mock_upstream.py      # 本地假上游（验证重试/透传），端口 9001
├── .env                      # 环境配置（不入库）
└── requirements.txt
```

## 架构设计

```
浏览器 (index.html)
   │  POST /api/chat  {model, messages, temperature?, max_tokens?, response_format?, prompt_template?}
   ▼
FastAPI router ──限流检查──▶ 模板渲染注入 ──▶ get_gateway(model) 注册表路由
   │                                                │
   │  StreamingResponse (SSE)                       ▼
   │                                    LLMGateway.stream_chat()
   │                                       │  重试循环（预流阶段）
   │                                       ▼
   │                                    ProtocolAdapter（协议差异封装）
   │                                       │  auth_headers / endpoint /
   │                                       │  build_request_body / parse_chunk
   │                                       ▼
   │                                    httpx 流式调用上游
   │
   ◀─────────────── 逐帧 event: xxx\ndata: {...}\n\n ────┘
调用结束 → observability.record_call() → logs/calls.jsonl + /api/metrics
```

### 统一抽象层（适配器模式 + 注册表）

两级抽象，职责分离：

- **`ProtocolAdapter`（协议适配层）**：封装不同 API 协议在鉴权、请求体结构、响应解析上的差异，四个钩子 `auth_headers()` / `endpoint()` / `build_request_body()` / `parse_chunk()`。网关不感知具体协议。
- **`LLMGateway`（统一调用入口）**：模板方法 `stream_chat()` 编排「重试 → 上游请求 → 流式解析 → 计时 → 产出统一事件」，协议差异全部经 adapter 下沉。
- **注册表**：实现类用 `@register("模型名")` 自注册，`get_gateway(model)` 按请求 `model` 字段动态路由。新增模型/协议只需一个声明式子类（约 10 行）。

| 模型（路由键） | 适配器 | 上游模型名 | 默认参数 |
|---|---|---|---|
| deepseek-v4-pro | OpenAICompatAdapter（Bearer，/chat/completions） | deepseek-v4-pro | temp 0.7 / max_tokens 8192 |
| deepseek-v4-flash | OpenAICompatAdapter | deepseek-v4-flash | temp 0.3 / max_tokens 4096 |
| claude-demo | AnthropicAdapter（x-api-key + anthropic-version，/v1/messages） | claude-3-5-haiku-20241022 | temp 0.5 / max_tokens 4096 |

> `claude-demo` 为协议适配演示：会走 Anthropic 的鉴权头、请求体与事件式 SSE（message_start / content_block_delta / message_delta / message_stop）。当前 BASE_URL 指向 DeepSeek，无真实 Anthropic 端点，调用会返回清晰的上游错误。

### SSE 事件格式

统一帧格式 `event: <type>\ndata: <json>\n\n`：

| 事件 | data 内容 | 说明 |
|---|---|---|
| `delta` | `{"type":"delta","content":"增量文本"}` | 每个内容 chunk 一帧 |
| `usage` | `{"type":"usage","prompt_tokens":n,"completion_tokens":n,"total_tokens":n}` | token 分类统计 |
| `done` | `{"type":"done","finish_reason":"stop","ttft_ms":2865.7,"total_time_ms":3303.9,"model":"deepseek-v4-pro"}` | 每轮收尾，携带计时 |
| `error` | `{"type":"error","code":"UPSTREAM_RATE_LIMITED","message":"..."}` | 流中途出错，携带统一错误码，保留已渲染内容 |

### 三大能力

- **流式输出**：`stream: true`，SSE 逐块返回（OpenAI 协议附 `stream_options.include_usage` 取 token 统计）。
- **结构化输出**：请求传 `response_format: "json_object"`，由 OpenAICompatAdapter 转 `{"type": "json_object"}` 透传上游，约束返回合法 JSON。上游要求提示词中出现 "json" 字样，缺失时适配层自动注入 system 消息「请以 JSON 格式输出。」，前端无需关心。
- **提示词版本管理**：模板存 `data/prompts.json`（name/version/role/content，content 含 `{{变量}}`）；`prompt_template: {name, version?, variables}` 渲染后按模板 role 插入 messages 头部；`version` 缺省取最新版本。端点：`GET /api/prompts`（列出模板、版本与变量）、`POST /api/prompts/render`（渲染预览）。

### 性能指标（TTFT / 总耗时）

计时在后端完成（口径统一、不受前端解析影响）：`t0 = perf_counter()` 在发出上游请求前；**TTFT** = 收到第一个含内容的 chunk 时 `t1 - t0`；**总耗时** = 收到最终 usage/结束 chunk 时 `t_end - t0`。

### 可观测性

每次调用（成功/失败/被限流）都会记录：模型、三项 token、TTFT、总耗时、finish_reason、错误码。落地方式：

- **持久化**：追加写入 `logs/calls.jsonl`（每行一条 JSON，asyncio.Lock 保证并发不截断）
- **内存环形缓冲**（500 条）+ **`GET /api/metrics`**：按模型聚合（调用数、平均 TTFT、平均总耗时、token 分类合计）+ 最近 20 条明细
- 前端「指标」Tab：CSS 柱状图（平均 TTFT 对比）+ 聚合表 + 最近调用表

### 韧性基础

**统一错误码**：所有错误（HTTP JSON 响应与 SSE error 帧）都携带 `code` 字段：

| 场景 | code | HTTP |
|---|---|---|
| 模型不支持 | MODEL_NOT_SUPPORTED | 400 |
| 请求参数校验失败 | VALIDATION_ERROR | 422 |
| 本地限流 | RATE_LIMITED | 429 |
| 模板不存在 / 版本不存在 / 变量缺失 | PROMPT_NOT_FOUND / PROMPT_VERSION_NOT_FOUND / PROMPT_RENDER_ERROR | 400 |
| 上游 401/403 | UPSTREAM_AUTH_ERROR | 502 |
| 上游 429（重试后仍失败） | UPSTREAM_RATE_LIMITED | 429 |
| 上游 5xx / 连接失败（重试耗尽） | UPSTREAM_UNAVAILABLE | 503 |
| 其他上游错误 | UPSTREAM_ERROR | 502 |
| 流中途解析失败 | STREAM_ERROR | 502 |

**指数退避重试**：预流阶段（响应头已发出前的连接/状态码阶段）对 `httpx.RequestError` 与上游 429/5xx 重试，最多 3 次尝试，退避 `0.5s / 1s`（`RETRY_BACKOFF_SECONDS * 2^(n-1)`）；流已开始产出则不重试，降级为 error 帧。

**按模型独立限流**：进程内存滑动窗口（60s），每个模型独立计数，`.env` 按 `RATE_LIMIT_PER_MIN="模型名:次数,..."` 配置；超限立即返回 429 + `RATE_LIMITED`（与上游 429 区分，不消耗上游配额）。

## 主要功能实现逻辑

### 后端流式链路

1. `POST /api/chat` 接收请求 → 本地限流检查（超限 429）→ 模板渲染注入（若有 `prompt_template`）→ pydantic 校验；
2. `get_gateway(model)` 按注册表实例化网关（复用 lifespan 创建的全局 `httpx.AsyncClient`，read 超时 120s）；
3. `stream_chat()`：重试循环内 `client.stream()` 上游请求 → `aiter_lines()` 逐行解析 `data:` 行 → adapter 解析为统一 `ParsedChunk` → 记录 TTFT → 产出 delta/usage/done 事件；
4. router 用 `format_sse()` 逐帧转字节流经 `StreamingResponse` 返回，收尾时 `record_call()` 落盘。

### 前端渲染链路（static/index.html）

1. **多轮对话**：前端维护 `messages` 数组随请求原样透传，后端无状态；
2. **流式解析**：POST 请求体不能用 EventSource，用 `fetch` + `ReadableStream`：`TextDecoder(stream: true)` 处理跨块多字节字符；按 `\n\n` 分帧、容忍 `\r\n`；每帧提取所有 `data:` 行（忽略 `event:` 行）后 `JSON.parse` 按 `type` 分发；
3. **渲染**：`delta` 用 `textContent` 追加（防 XSS）；`usage`/`done` 更新统计栏；`error` 显示红色横幅（含错误码）并保留已渲染文本；
4. **模板选择器**：启动时 `GET /api/prompts` 填充下拉框，选中后按变量列表动态生成输入框；
5. **停止**：`AbortController.abort()` 中断 fetch，后端 `async with` 自动关闭上游连接。

## 服务启动方式

### 1. 配置环境变量（`.env`）

```ini
DEEPSEEK_API_KEY="你的key"
BASE_URL="https://api.deepseek.com/v1"
ANTHROPIC_API_KEY=""                  # claude-demo 演示用，可留空

RETRY_MAX_ATTEMPTS=3                  # 重试最大尝试次数
RETRY_BACKOFF_SECONDS=0.5             # 退避基数（0.5s / 1s / 2s ...）
RATE_LIMIT_PER_MIN="deepseek-v4-pro:60,deepseek-v4-flash:60,claude-demo:5"
DEFAULT_RATE_LIMIT_PER_MIN=60         # 未单独配置的模型默认限速
```

### 2. 安装依赖

```bash
cd F:\jike\Test
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### 3. 启动服务

```bash
.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```

浏览器打开 <http://127.0.0.1:8000/>：选模型、选模板（可选）、勾选 JSON 输出（可选）→ 输入提示词 → Enter 发送；「指标」Tab 查看调用统计。

### 4. API 端点

| 端点 | 说明 |
|---|---|
| `POST /api/chat` | 聊天（SSE 流式），OpenAI Chat Completions 兼容 + `response_format` / `prompt_template` 扩展 |
| `GET /api/prompts` | 列出提示词模板（版本、变量） |
| `POST /api/prompts/render` | 渲染模板预览 `{name, version?, variables}` |
| `GET /api/metrics` | 调用聚合指标与最近明细 |

### API 调用示例

```bash
curl -N -X POST http://127.0.0.1:8000/api/chat \
  -H "Content-Type: application/json" \
  -d '{"model":"deepseek-v4-flash","messages":[{"role":"user","content":"用一句话介绍Python"}]}'
```

> Windows 终端若内联中文报 "error parsing the body"（编码问题），可改用 `--data-binary @xxx.json` 从 UTF-8 文件读取。

```json
{
  "model": "deepseek-v4-pro",
  "messages": [{"role": "user", "content": "你好"}],
  "response_format": "json_object",
  "prompt_template": {
    "name": "translator",
    "version": "1.1.0",
    "variables": {"target_lang": "英文", "text": "你好世界"}
  }
}
```

### 5. 本地验证重试（可选）

```bash
# 终端 A：假上游（前 2 次请求返回 429，之后成功）
MOCK_FAIL_429=2 .venv/Scripts/python.exe tests/mock_upstream.py
# 终端 B：主服务指向假上游
BASE_URL=http://127.0.0.1:9001/v1 .venv/Scripts/python.exe -m uvicorn app.main:app --port 8000
# 终端 C：发请求，日志可见 0.5s/1s 退避后第 3 次成功
curl -N -X POST http://127.0.0.1:8000/api/chat -H "Content-Type: application/json" \
  -d '{"model":"deepseek-v4-flash","messages":[{"role":"user","content":"hi"}]}'
# 查看假上游收到的请求体（验证 response_format / 模板注入透传）
curl http://127.0.0.1:9001/__inspect
```
