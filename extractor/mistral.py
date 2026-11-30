"""Mistral adapter (default provider, DEC-03). One chat-completions call, JSON mode.

API, as documented at https://docs.mistral.ai/api/endpoint/chat (checked 2026-11-30):
- POST https://api.mistral.ai/v1/chat/completions, header `Authorization: Bearer <key>`
- body: model, messages, temperature, random_seed, max_tokens,
  response_format {"type": "json_object"} (JSON mode; the prompt must also ask for JSON)
- answer: choices[0].message.content; usage.prompt_tokens / usage.completion_tokens

JSON mode, not the `json_schema` response format: DEC-21 decision 1 chose the provider's
JSON mode plus our own schema check, and the docs name the schema field in a way we
could not confirm for the raw HTTP API. Our validator (verify.py) is the real guard.

Settings: MISTRAL_API_KEY, MISTRAL_MODEL, MISTRAL_PRICE_EUR_PER_MTOK_IN / _OUT (.env).
The key is read once and only put in the request header. It is never logged.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from .base import Completion, Provider, ProviderError, Usage
from .config import Settings
from .http import post_json

URL = "https://api.mistral.ai/v1/chat/completions"
TIMEOUT_S = 60.0
SEED = 7
MAX_TOKENS = 1000
MTOK = Decimal(1_000_000)


class MistralProvider(Provider):
    name = "mistral"
    live = True

    def __init__(self, settings: Settings, post=post_json) -> None:
        self._key = settings.require("MISTRAL_API_KEY")
        self.model = settings.require("MISTRAL_MODEL")
        self.price_in = settings.decimal("MISTRAL_PRICE_EUR_PER_MTOK_IN")
        self.price_out = settings.decimal("MISTRAL_PRICE_EUR_PER_MTOK_OUT")
        self._post = post

    def __repr__(self) -> str:  # never show the key
        return f"MistralProvider(model={self.model!r})"

    def cost(self, input_tokens: int, output_tokens: int) -> Decimal:
        return (Decimal(input_tokens) * self.price_in + Decimal(output_tokens) * self.price_out) / MTOK

    def request_body(self, messages: list[dict[str, str]]) -> dict[str, Any]:
        return {"model": self.model, "messages": messages, "temperature": 0, "random_seed": SEED,
                "max_tokens": MAX_TOKENS, "response_format": {"type": "json_object"}}

    def complete(self, messages: list[dict[str, str]], schema: dict[str, Any]) -> Completion:
        payload, latency = self._post(URL, self.request_body(messages),
                                      {"Authorization": f"Bearer {self._key}"}, TIMEOUT_S)
        try:
            content = payload["choices"][0]["message"]["content"]
            usage = payload.get("usage") or {}
            tin, tout = int(usage.get("prompt_tokens", 0)), int(usage.get("completion_tokens", 0))
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ProviderError(f"unexpected Mistral response shape: {exc}", retryable=False) from None
        return Completion(content=content or "", usage=Usage(tin, tout, self.cost(tin, tout)),
                          latency_ms=latency, model=payload.get("model", self.model))
