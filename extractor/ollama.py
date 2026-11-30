"""Ollama adapter (comparison model, DEC-31): a model running on this computer.

API, as documented at https://docs.ollama.com/api/chat and
https://docs.ollama.com/capabilities/structured-outputs (checked 2026-11-30):
- POST {OLLAMA_HOST}/api/chat (the docs' server is http://localhost:11434)
- body: model, messages, stream false, format (the string "json" or a JSON schema),
  options {temperature, seed}
- answer: message.content; prompt_eval_count / eval_count are token counts;
  durations are nanoseconds
The docs advise temperature 0 and also putting the schema in the prompt; we do both
(the prompt shows the field types and the answer shape).

Nothing leaves the computer: the request goes to the local server only. Cost is 0 EUR.
Settings: OLLAMA_HOST (default http://localhost:11434), OLLAMA_MODEL (.env).
"""
from __future__ import annotations

from typing import Any

from .base import Completion, Provider, ProviderError, Usage
from .config import Settings
from .http import post_json

DEFAULT_HOST = "http://localhost:11434"
TIMEOUT_S = 180.0   # the first call loads the model into memory
SEED = 7


class OllamaProvider(Provider):
    name = "ollama"
    live = False   # local: no data leaves the machine

    def __init__(self, settings: Settings, post=post_json) -> None:
        self.host = (settings.get("OLLAMA_HOST") or DEFAULT_HOST).rstrip("/")
        self.model = settings.require("OLLAMA_MODEL")
        self._post = post

    def request_body(self, messages: list[dict[str, str]], schema: dict[str, Any]) -> dict[str, Any]:
        return {"model": self.model, "messages": messages, "stream": False, "format": schema,
                "options": {"temperature": 0, "seed": SEED}}

    def complete(self, messages: list[dict[str, str]], schema: dict[str, Any]) -> Completion:
        try:
            payload, latency = self._post(f"{self.host}/api/chat", self.request_body(messages, schema), {}, TIMEOUT_S)
        except ProviderError as exc:
            if exc.status is None and not exc.retryable:
                raise ProviderError(f"{exc} (is Ollama running? Open the Ollama app or run `ollama serve`)",
                                    retryable=False) from None
            raise
        try:
            content = payload["message"]["content"]
            tin, tout = int(payload.get("prompt_eval_count", 0)), int(payload.get("eval_count", 0))
        except (KeyError, TypeError, ValueError) as exc:
            raise ProviderError(f"unexpected Ollama response shape: {exc}", retryable=False) from None
        return Completion(content=content or "", usage=Usage(tin, tout), latency_ms=latency,
                          model=payload.get("model", self.model))
