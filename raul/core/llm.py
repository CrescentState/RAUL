"""Client for the local ``llama-server`` HTTP API."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import httpx

from ..config import LLMConfig
from .actions import ACTION_SCHEMA, Action, parse_action


class LLMError(RuntimeError):
    """Raised when the local model server cannot satisfy a request."""


class LLMClient:
    """Thin synchronous client around a local OpenAI-compatible endpoint."""

    def __init__(self, config: LLMConfig) -> None:
        self.config = config
        self._client = httpx.Client(
            base_url=config.base_url.rstrip("/"),
            timeout=httpx.Timeout(config.timeout_s),
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> LLMClient:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def health(self) -> bool:
        try:
            response = self._client.get("/health", timeout=3.0)
        except httpx.HTTPError:
            return False
        return response.status_code == 200

    def _template_kwargs(self) -> dict[str, Any]:
        if self.config.enable_thinking:
            return {}
        return {"chat_template_kwargs": {"enable_thinking": False}}

    def decide(self, messages: list[dict[str, Any]]) -> Action:
        """Ask the model for the next action, constrained to the action schema."""
        body = {
            "messages": messages,
            "max_tokens": 256,
            "temperature": 0.0,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "action", "schema": ACTION_SCHEMA},
            },
            **self._template_kwargs(),
        }
        try:
            response = self._client.post("/v1/chat/completions", json=body)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise LLMError(f"model server request failed: {exc}") from exc

        try:
            data = response.json()
            content = data["choices"][0]["message"].get("content") or ""
            if not isinstance(content, str):
                raise ValueError("action content must be text")
            return parse_action(content)
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
            raise LLMError(f"invalid model action response: {exc}") from exc

    def stream_text(
        self,
        messages: list[dict[str, Any]],
        *,
        temperature: float | None = None,
    ) -> Iterator[str]:
        """Stream a plain-text completion token by token."""
        body = {
            "messages": messages,
            "max_tokens": self.config.max_answer_tokens,
            "temperature": self.config.temperature if temperature is None else temperature,
            "stream": True,
            **self._template_kwargs(),
        }
        try:
            with self._client.stream("POST", "/v1/chat/completions", json=body) as response:
                response.raise_for_status()
                for line in response.iter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        break
                    chunk = json.loads(payload)
                    choices = chunk["choices"]
                    if not isinstance(choices, list):
                        raise ValueError("stream choices must be a list")
                    if not choices:
                        continue
                    delta = choices[0].get("delta") or {}
                    text = delta.get("content")
                    if text is not None:
                        if not isinstance(text, str):
                            raise ValueError("stream content must be text")
                        yield text
        except (
            httpx.HTTPError,
            ValueError,
            TypeError,
            AttributeError,
            IndexError,
            KeyError,
        ) as exc:
            raise LLMError(f"model server stream failed: {exc}") from exc

    def token_count(self, messages: list[dict[str, Any]]) -> int:
        try:
            response = self._client.post(
                "/apply-template", json={"messages": messages, **self._template_kwargs()}
            )
            response.raise_for_status()
            prompt = response.json()["prompt"]
            if not isinstance(prompt, str):
                raise ValueError("invalid rendered prompt")
            response = self._client.post(
                "/tokenize", json={"content": prompt, "add_special": False, "parse_special": True}
            )
            response.raise_for_status()
            tokens = response.json()["tokens"]
            if not isinstance(tokens, list):
                raise ValueError("invalid tokens")
            return len(tokens)
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            raise LLMError("Unable to count prompt tokens") from exc

    def context_capacity(self) -> int:
        try:
            response = self._client.get("/props")
            response.raise_for_status()
            data = response.json()
            capacity = data.get("default_generation_settings", {}).get("n_ctx", data.get("n_ctx"))
            if not isinstance(capacity, int) or capacity <= 0:
                raise ValueError("invalid context capacity")
            return min(capacity, self.config.context_size)
        except (httpx.HTTPError, ValueError, TypeError, AttributeError) as exc:
            raise LLMError("Unable to determine server context capacity") from exc

    def complete_text(
        self,
        messages: list[dict[str, Any]],
        *,
        temperature: float | None = None,
    ) -> str:
        return "".join(self.stream_text(messages, temperature=temperature))
