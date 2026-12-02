"""统一的模型 HTTP 调用层。

Supports providers exposing the Chat Completions tool-calling protocol. Credentials,
prompts, tool arguments and raw provider responses never enter application logs.
"""

import asyncio
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field


class FunctionCall(BaseModel):
    """模型请求执行的函数名称及 JSON 参数字符串。"""
    name: str = Field(min_length=1, max_length=100)
    arguments: str = Field(max_length=16000)


class ToolCall(BaseModel):
    """一次工具调用；模型 API 常以 id 关联后续工具结果。"""
    model_config = ConfigDict(extra="ignore")
    id: str = Field(min_length=1, max_length=200)
    type: str = "function"
    function: FunctionCall


@dataclass(frozen=True)
class LLMResponse:
    """把不同模型服务的响应整理成项目内部一致的格式。"""
    content: str | None
    tool_calls: list[ToolCall]
    usage: dict[str, int] | None = None

    def message(self):
        """还原成对话历史中的 assistant 消息，以便接回工具调用循环。"""
        message = {"role": "assistant", "content": self.content or ""}
        if self.tool_calls:
            message["tool_calls"] = [call.model_dump() for call in self.tool_calls]
        return message


class LLMClient:
    """向 OpenAI Chat Completions 兼容接口发送请求，不记录密钥和原始内容。"""
    def __init__(self, settings):
        """保存模型地址、密钥、模型名和超时等配置的读取对象。"""
        self.settings = settings

    async def chat(self, messages, tools=None, *, use_tools=True, parallel_tool_calls=None):
        """发起一次模型调用。

        messages 是上下文；tools 是可选工具 schema。返回值可能含自然语言，
        也可能含 tool_calls。这里不执行工具，只负责网络请求和响应格式校验。
        """
        # 先构造统一请求体，下面按服务商兼容要求补充少量参数。
        body = {
            "model": self.settings.llm_model,
            "messages": messages,
            "stream": False,
            "max_tokens": 1500,
        }
        # DeepSeek enables thinking by default and requires reasoning_content
        # replay with tools. This draft workflow explicitly uses non-thinking
        # mode rather than persisting or replaying private reasoning.
        if urlsplit(self.settings.llm_url).hostname == "api.deepseek.com":
            body["thinking"] = {"type": "disabled"}
        # 有工具 schema 且本轮允许工具时，开启模型的 function calling。
        if tools and use_tools:
            body.update(tools=tools, tool_choice="auto")
            if parallel_tool_calls is not None:
                body["parallel_tool_calls"] = parallel_tool_calls
        # 每次请求使用有界超时；关闭环境代理继承，避免服务端请求意外走个人代理。
        body_url = self.settings.llm_url.rstrip("/") + "/chat/completions"
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(20, connect=5), follow_redirects=False, trust_env=False
        ) as client:
            # Inference is read-only, so one short retry is safe for transient
            # transport failures, rate limits, and provider/server errors.
            # Authentication, request validation, and other 4xx errors stop.
            for attempt in range(2):
                try:
                    response = await client.post(
                        body_url,
                        headers={"Authorization": "Bearer " + self.settings.llm_key},
                        json=body,
                    )
                except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError):
                    if attempt:
                        raise
                    await asyncio.sleep(0.5)
                    continue
                if response.status_code == 429 or response.status_code >= 500:
                    if attempt:
                        response.raise_for_status()
                    await asyncio.sleep(0.5)
                    continue
                response.raise_for_status()
                break
            if len(response.content) > 256000:
                raise ValueError("MODEL_RESPONSE_TOO_LARGE")
            # 解析并限制响应大小、调用数量和类型，避免异常响应进入后续执行流程。
            payload = response.json()
            choice = payload["choices"][0]
            if choice.get("finish_reason") in {"length", "content_filter"}:
                raise ValueError("MODEL_RESPONSE_INCOMPLETE")
            message = choice["message"]
            calls = [ToolCall.model_validate(call) for call in message.get("tool_calls", [])]
            if len(calls) > 8 or len({call.id for call in calls}) != len(calls):
                raise ValueError("INVALID_TOOL_BATCH")
            if any(call.type != "function" for call in calls):
                raise ValueError("UNSUPPORTED_TOOL_TYPE")
            content = message.get("content")
            if content is not None and not isinstance(content, str):
                raise ValueError("INVALID_MODEL_CONTENT")
            raw_usage = payload.get("usage")
            usage = (
                {
                    key: value
                    for key, value in raw_usage.items()
                    if key
                    in {
                        "prompt_tokens",
                        "completion_tokens",
                        "total_tokens",
                        "prompt_cache_hit_tokens",
                        "prompt_cache_miss_tokens",
                    }
                    and type(value) is int
                    and value >= 0
                }
                if isinstance(raw_usage, dict)
                else {}
            )
            return LLMResponse(content=content, tool_calls=calls, usage=usage or None)
