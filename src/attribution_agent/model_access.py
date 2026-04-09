from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, AsyncIterator, Iterator, Mapping, Sequence

if TYPE_CHECKING:
    from openai import AsyncOpenAI, OpenAI


Message = Mapping[str, Any]


class ModelAccessError(RuntimeError):
    """Raised when the model access layer cannot produce a valid result."""


@dataclass(slots=True)
class ModelConfig:
    """Configuration for any OpenAI-compatible model endpoint."""

    model: str = field(default_factory=lambda: os.getenv("OPENAI_MODEL", "gpt-4o-mini"))
    api_key: str = field(default_factory=lambda: os.getenv("OPENAI_API_KEY", ""))
    base_url: str | None = field(default_factory=lambda: os.getenv("OPENAI_BASE_URL"))
    timeout: float = field(default_factory=lambda: float(os.getenv("OPENAI_TIMEOUT", "60")))
    max_retries: int = field(default_factory=lambda: int(os.getenv("OPENAI_MAX_RETRIES", "2")))
    default_temperature: float | None = field(
        default_factory=lambda: _optional_float(os.getenv("OPENAI_TEMPERATURE"))
    )

    @classmethod
    def from_env(cls) -> "ModelConfig":
        """Load config from environment variables."""
        config = cls()
        if not config.api_key:
            raise ModelAccessError("Missing OPENAI_API_KEY.")
        return config


class OpenAICompatibleModelClient:
    """Thin wrapper around the OpenAI SDK for OpenAI-compatible endpoints."""

    def __init__(self, config: ModelConfig):
        try:
            from openai import AsyncOpenAI, OpenAI
        except ImportError as exc:
            raise ModelAccessError(
                "openai package is not installed. Run `pip install openai` before using the model layer."
            ) from exc

        self.config = config
        self._client = OpenAI(
            api_key=config.api_key,
            base_url=config.base_url,
            timeout=config.timeout,
            max_retries=config.max_retries,
        )
        self._async_client = AsyncOpenAI(
            api_key=config.api_key,
            base_url=config.base_url,
            timeout=config.timeout,
            max_retries=config.max_retries,
        )

    def chat(
        self,
        messages: Sequence[Message],
        *,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        response_format: Mapping[str, Any] | None = None,
        extra_body: Mapping[str, Any] | None = None,
    ) -> Any:
        """Return the raw chat completion response."""
        payload = self._build_payload(
            messages=messages,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            response_format=response_format,
            extra_body=extra_body,
        )
        return self._client.chat.completions.create(**payload)

    async def achat(
        self,
        messages: Sequence[Message],
        *,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        response_format: Mapping[str, Any] | None = None,
        extra_body: Mapping[str, Any] | None = None,
    ) -> Any:
        """Async version of chat()."""
        payload = self._build_payload(
            messages=messages,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            response_format=response_format,
            extra_body=extra_body,
        )
        return await self._async_client.chat.completions.create(**payload)

    def chat_text(
        self,
        messages: Sequence[Message],
        *,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        extra_body: Mapping[str, Any] | None = None,
    ) -> str:
        """Return the assistant's text content."""
        response = self.chat(
            messages,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            extra_body=extra_body,
        )
        return self._extract_text(response)

    async def achat_text(
        self,
        messages: Sequence[Message],
        *,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        extra_body: Mapping[str, Any] | None = None,
    ) -> str:
        """Async version of chat_text()."""
        response = await self.achat(
            messages,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            extra_body=extra_body,
        )
        return self._extract_text(response)

    def chat_json(
        self,
        messages: Sequence[Message],
        *,
        model: str | None = None,
        temperature: float | None = 0,
        max_tokens: int | None = None,
        extra_body: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Request a JSON object and parse it into a Python dict."""
        response = self.chat(
            messages,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            response_format={"type": "json_object"},
            extra_body=extra_body,
        )
        content = self._extract_text(response)
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError as exc:
            raise ModelAccessError(f"Model did not return valid JSON: {content}") from exc
        if not isinstance(parsed, dict):
            raise ModelAccessError(f"Expected a JSON object, got: {type(parsed).__name__}")
        return parsed

    async def achat_json(
        self,
        messages: Sequence[Message],
        *,
        model: str | None = None,
        temperature: float | None = 0,
        max_tokens: int | None = None,
        extra_body: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Async version of chat_json()."""
        response = await self.achat(
            messages,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            response_format={"type": "json_object"},
            extra_body=extra_body,
        )
        content = self._extract_text(response)
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError as exc:
            raise ModelAccessError(f"Model did not return valid JSON: {content}") from exc
        if not isinstance(parsed, dict):
            raise ModelAccessError(f"Expected a JSON object, got: {type(parsed).__name__}")
        return parsed

    def stream_text(
        self,
        messages: Sequence[Message],
        *,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        extra_body: Mapping[str, Any] | None = None,
    ) -> Iterator[str]:
        """Yield text chunks from a streaming chat completion."""
        payload = self._build_payload(
            messages=messages,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            extra_body=extra_body,
        )
        stream = self._client.chat.completions.create(stream=True, **payload)
        for chunk in stream:
            delta = chunk.choices[0].delta if chunk.choices else None
            content = getattr(delta, "content", None)
            if content:
                yield content

    async def astream_text(
        self,
        messages: Sequence[Message],
        *,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        extra_body: Mapping[str, Any] | None = None,
    ) -> AsyncIterator[str]:
        """Async version of stream_text()."""
        payload = self._build_payload(
            messages=messages,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            extra_body=extra_body,
        )
        stream = await self._async_client.chat.completions.create(stream=True, **payload)
        async for chunk in stream:
            delta = chunk.choices[0].delta if chunk.choices else None
            content = getattr(delta, "content", None)
            if content:
                yield content

    def _build_payload(
        self,
        *,
        messages: Sequence[Message],
        model: str | None,
        temperature: float | None,
        max_tokens: int | None,
        response_format: Mapping[str, Any] | None = None,
        extra_body: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": model or self.config.model,
            "messages": self._normalize_messages(messages),
        }
        resolved_temperature = (
            temperature if temperature is not None else self.config.default_temperature
        )
        if resolved_temperature is not None:
            payload["temperature"] = resolved_temperature
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        if response_format is not None:
            payload["response_format"] = dict(response_format)
        if extra_body:
            payload.update(dict(extra_body))
        return payload

    @staticmethod
    def _normalize_messages(messages: Sequence[Message]) -> list[dict[str, Any]]:
        normalized: list[dict[str, Any]] = []
        for index, message in enumerate(messages):
            role = message.get("role")
            content = message.get("content")
            if not role or content is None:
                raise ModelAccessError(
                    f"Message at index {index} must contain both 'role' and 'content'."
                )
            normalized.append(dict(message))
        return normalized

    @staticmethod
    def _extract_text(response: Any) -> str:
        if not getattr(response, "choices", None):
            raise ModelAccessError("Model response did not contain any choices.")
        message = response.choices[0].message
        content = getattr(message, "content", None)
        if not content:
            raise ModelAccessError("Model response did not contain text content.")
        return content


def _optional_float(value: str | None) -> float | None:
    if value in (None, ""):
        return None
    return float(value)


if __name__ == "__main__":
    client = OpenAICompatibleModelClient(ModelConfig.from_env())
    result = client.chat_text(
        [
            {"role": "system", "content": "你是一个专业的数据分析助手。"},
            {"role": "user", "content": "请用一句话说明归因分析的目标。"},
        ]
    )
    print(result)
