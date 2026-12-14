"""Unified LLM client abstraction for Mistral and Anthropic.

Normalized message format (used by all approach classes):
  {"role": "system"|"user",  "content": str}
  {"role": "assistant", "content": str, "tool_calls": [{"id": str, "name": str, "arguments": dict}]}
  {"role": "tool", "tool_call_id": str, "content": str}

Tool definitions are passed in Mistral's function-calling format;
the Anthropic adapter converts them automatically.
"""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from experiment import config


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict


@dataclass
class ChatResponse:
    content: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0  # tokens served from cache (subset of input_tokens)
    reasoning: str = ""    # content of <think>...</think> blocks, if any
    finish_reason: str = ""  # e.g. "stop"/"length"(OpenAI-compat), "end_turn"/"max_tokens"(Anthropic)

    @property
    def has_tool_calls(self) -> bool:
        return bool(self.tool_calls)

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens


class LLMClient(ABC):
    @abstractmethod
    def complete(
        self,
        messages: list[dict],
        tools: list[dict] | None = None,
        tool_choice: str | None = None,
    ) -> ChatResponse:
        """Send messages and return a normalized ChatResponse."""
        ...


# ---------------------------------------------------------------------------
# Mistral adapter
# ---------------------------------------------------------------------------

class MistralLLMClient(LLMClient):
    def __init__(self, api_key: str):
        from mistralai import Mistral
        self._raw = Mistral(api_key=api_key)

    def _to_mistral_messages(self, messages: list[dict]) -> list[dict]:
        result = []
        for msg in messages:
            role = msg["role"]
            if role == "assistant" and msg.get("tool_calls"):
                mistral_tcs = [
                    {
                        "id": tc["id"],
                        "type": "function",
                        "function": {
                            "name": tc["name"],
                            "arguments": json.dumps(tc["arguments"]),
                        },
                    }
                    for tc in msg["tool_calls"]
                ]
                result.append({
                    "role": "assistant",
                    "content": msg.get("content") or "",
                    "tool_calls": mistral_tcs,
                })
            elif role == "tool":
                result.append({
                    "role": "tool",
                    "tool_call_id": msg["tool_call_id"],
                    "content": msg["content"],
                })
            else:
                result.append(msg)
        return result

    def complete(self, messages: list[dict], tools: list[dict] | None = None, tool_choice: str | None = None) -> ChatResponse:
        kwargs: dict = {
            "model": config.MODEL_NAME,
            "messages": self._to_mistral_messages(messages),
            "temperature": config.TEMPERATURE,
        }
        if tools:
            kwargs["tools"] = tools
            if tool_choice:
                kwargs["tool_choice"] = tool_choice
        response = self._raw.chat.complete(**kwargs)
        choice = response.choices[0]

        tool_calls = []
        if choice.message.tool_calls:
            for tc in choice.message.tool_calls:
                tool_calls.append(ToolCall(
                    id=tc.id,
                    name=tc.function.name,
                    arguments=json.loads(tc.function.arguments),
                ))
        usage = getattr(response, "usage", None)
        extra = getattr(usage, "model_extra", {}) or {}
        cached = (extra.get("prompt_tokens_details") or {}).get("cached_tokens", 0) or 0
        return ChatResponse(
            content=choice.message.content or "",
            tool_calls=tool_calls,
            input_tokens=getattr(usage, "prompt_tokens", 0) or 0,
            output_tokens=getattr(usage, "completion_tokens", 0) or 0,
            cached_tokens=cached,
            finish_reason=choice.finish_reason or "",
        )


# ---------------------------------------------------------------------------
# Anthropic adapter
# ---------------------------------------------------------------------------

class AnthropicLLMClient(LLMClient):
    def __init__(self, api_key: str):
        import anthropic
        self._raw = anthropic.Anthropic(api_key=api_key)

    def _to_anthropic_tools(self, tools: list[dict]) -> list[dict]:
        """Convert Mistral function format → Anthropic tool format."""
        result = []
        for t in tools:
            fn = t["function"]
            result.append({
                "name": fn["name"],
                "description": fn["description"],
                "input_schema": fn["parameters"],
            })
        return result

    def _to_anthropic_messages(self, messages: list[dict]) -> tuple[str | None, list[dict]]:
        """Extract system and convert messages to Anthropic format.

        Rules:
        - system messages are extracted (Anthropic takes them separately)
        - consecutive tool results are merged into a single user message
        """
        system: str | None = None
        converted: list[dict] = []

        for msg in messages:
            role = msg["role"]

            if role == "system":
                system = msg["content"]
                continue

            if role == "user":
                converted.append({"role": "user", "content": msg["content"]})
                continue

            if role == "assistant":
                tcs = msg.get("tool_calls", [])
                if tcs:
                    content_blocks: list[dict] = []
                    text = msg.get("content", "")
                    if text:
                        content_blocks.append({"type": "text", "text": text})
                    for tc in tcs:
                        content_blocks.append({
                            "type": "tool_use",
                            "id": tc["id"],
                            "name": tc["name"],
                            "input": tc["arguments"],
                        })
                    converted.append({"role": "assistant", "content": content_blocks})
                else:
                    converted.append({"role": "assistant", "content": msg.get("content", "")})
                continue

            if role == "tool":
                result_block = {
                    "type": "tool_result",
                    "tool_use_id": msg["tool_call_id"],
                    "content": msg["content"],
                }
                # Merge with previous user message if it already holds tool_results
                if (converted
                        and converted[-1]["role"] == "user"
                        and isinstance(converted[-1]["content"], list)):
                    converted[-1]["content"].append(result_block)
                else:
                    converted.append({"role": "user", "content": [result_block]})

        return system, converted

    def complete(self, messages: list[dict], tools: list[dict] | None = None, tool_choice: str | None = None) -> ChatResponse:
        system, converted = self._to_anthropic_messages(messages)
        kwargs: dict = {
            "model": config.MODEL_NAME,
            "max_tokens": config.MAX_TOKENS,
            "messages": converted,
        }
        if system:
            # Mark system prompt for caching — it's identical across all rows
            kwargs["system"] = [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
        if tools:
            kwargs["tools"] = self._to_anthropic_tools(tools)
            if tool_choice == "any":
                kwargs["tool_choice"] = {"type": "any"}

        response = self._raw.messages.create(**kwargs)

        content_text = ""
        tool_calls: list[ToolCall] = []
        for block in response.content:
            if block.type == "text":
                content_text = block.text
            elif block.type == "tool_use":
                tool_calls.append(ToolCall(
                    id=block.id,
                    name=block.name,
                    arguments=block.input,
                ))
        usage = getattr(response, "usage", None)
        cached = (getattr(usage, "cache_read_input_tokens", 0) or 0)
        return ChatResponse(
            content=content_text,
            tool_calls=tool_calls,
            input_tokens=getattr(usage, "input_tokens", 0) or 0,
            output_tokens=getattr(usage, "output_tokens", 0) or 0,
            cached_tokens=cached,
            finish_reason=getattr(response, "stop_reason", "") or "",
        )


# ---------------------------------------------------------------------------
# OpenAI-compatible adapter (Together.ai, MiniMax, etc.)
# ---------------------------------------------------------------------------

class _OpenAICompatLLMClient(LLMClient):
    """Base for any OpenAI-compatible API (subclasses set _BASE_URL)."""

    _BASE_URL: str = ""

    def __init__(self, api_key: str):
        import openai
        # Default client timeout is ~10min with automatic retries on top,
        # which let a single hung request block the whole batch for a long
        # time. 180s is well above how long a 4096-token completion should
        # ever take, so a real hang fails fast instead of stalling silently.
        # Retries are disabled (max_retries=0): run_experiment.py already
        # retries failed rows across runs via its checkpoint, so SDK-level
        # retries would just silently multiply billed tokens per failure.
        self._raw = openai.OpenAI(
            api_key=api_key, base_url=self._BASE_URL, timeout=180.0, max_retries=0
        )

    def _to_openai_messages(self, messages: list[dict]) -> list[dict]:
        result = []
        for msg in messages:
            role = msg["role"]
            if role == "assistant" and msg.get("tool_calls"):
                openai_tcs = [
                    {
                        "id": tc["id"],
                        "type": "function",
                        "function": {
                            "name": tc["name"],
                            "arguments": json.dumps(tc["arguments"]),
                        },
                    }
                    for tc in msg["tool_calls"]
                ]
                result.append({
                    "role": "assistant",
                    "content": msg.get("content") or "",
                    "tool_calls": openai_tcs,
                })
            elif role == "tool":
                result.append({
                    "role": "tool",
                    "tool_call_id": msg["tool_call_id"],
                    "content": msg["content"],
                })
            else:
                result.append(msg)
        return result

    def complete(self, messages: list[dict], tools: list[dict] | None = None, tool_choice: str | None = None) -> ChatResponse:
        kwargs: dict = {
            "model": config.MODEL_NAME,
            "messages": self._to_openai_messages(messages),
            "temperature": config.TEMPERATURE,
            "max_tokens": config.MAX_TOKENS,
        }
        if tools:
            kwargs["tools"] = tools
            if tool_choice == "any":
                kwargs["tool_choice"] = "required"
        response = self._raw.chat.completions.create(**kwargs)
        choice = response.choices[0]

        tool_calls = []
        if choice.message.tool_calls:
            for tc in choice.message.tool_calls:
                tool_calls.append(ToolCall(
                    id=tc.id,
                    name=tc.function.name,
                    arguments=json.loads(tc.function.arguments),
                ))
        usage = getattr(response, "usage", None)
        details = getattr(usage, "prompt_tokens_details", None)
        cached = (getattr(details, "cached_tokens", 0) or 0) if details else 0
        if not cached:
            cached = getattr(usage, "cached_tokens", 0) or 0
        raw_content = choice.message.content or ""
        think_match = re.search(r"<think>(.*?)</think>", raw_content, re.DOTALL)
        reasoning = think_match.group(1).strip() if think_match else ""
        content = re.sub(r"<think>.*?</think>", "", raw_content, flags=re.DOTALL).strip()
        return ChatResponse(
            content=content,
            tool_calls=tool_calls,
            input_tokens=getattr(usage, "prompt_tokens", 0) or 0,
            output_tokens=getattr(usage, "completion_tokens", 0) or 0,
            cached_tokens=cached,
            reasoning=reasoning,
            finish_reason=choice.finish_reason or "",
        )


class TogetherLLMClient(_OpenAICompatLLMClient):
    """OpenAI-compatible client for Together.ai."""
    _BASE_URL = "https://api.together.xyz/v1"


class MiniMaxLLMClient(_OpenAICompatLLMClient):
    """OpenAI-compatible client for MiniMax API (api.minimax.chat)."""
    _BASE_URL = "https://api.minimax.io/v1"


class DeepInfraLLMClient(_OpenAICompatLLMClient):
    """OpenAI-compatible client for DeepInfra (hosts open-weight models like MiniMax M2.7)."""
    _BASE_URL = "https://api.deepinfra.com/v1/openai"


class DeepSeekLLMClient(_OpenAICompatLLMClient):
    """OpenAI-compatible client for DeepSeek API (api.deepseek.com)."""
    _BASE_URL = "https://api.deepseek.com/v1"


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

def make_client() -> LLMClient:
    """Instantiate the right client based on config.LLM_PROVIDER / config.MODEL_NAME."""
    provider = config.LLM_PROVIDER
    if not provider:
        if config.MODEL_NAME.startswith("claude"):
            provider = "anthropic"
        elif "/" in config.MODEL_NAME:
            provider = "together"
        else:
            provider = "mistral"

    if provider == "anthropic":
        if not config.ANTHROPIC_API_KEY:
            raise ValueError("ANTHROPIC_API_KEY is not set in .env")
        return AnthropicLLMClient(api_key=config.ANTHROPIC_API_KEY)

    if provider == "together":
        if not config.TOGETHER_API_KEY:
            raise ValueError("TOGETHER_API_KEY is not set in .env")
        return TogetherLLMClient(api_key=config.TOGETHER_API_KEY)

    if provider == "minimax":
        if not config.MINIMAX_API_KEY:
            raise ValueError("MINIMAX_API_KEY is not set in .env")
        return MiniMaxLLMClient(api_key=config.MINIMAX_API_KEY)

    if provider == "deepinfra":
        if not config.DEEPINFRA_API_KEY:
            raise ValueError("DEEPINFRA_API_KEY is not set in .env")
        return DeepInfraLLMClient(api_key=config.DEEPINFRA_API_KEY)

    if provider == "deepseek":
        if not config.DEEPSEEK_API_KEY:
            raise ValueError("DEEPSEEK_API_KEY is not set in .env")
        return DeepSeekLLMClient(api_key=config.DEEPSEEK_API_KEY)

    if not config.MISTRAL_API_KEY:
        raise ValueError("MISTRAL_API_KEY is not set in .env")
    return MistralLLMClient(api_key=config.MISTRAL_API_KEY)
