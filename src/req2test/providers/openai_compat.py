"""Backend for any server that speaks the OpenAI chat-completions HTTP API (OpenAI, Ollama, vLLM, LM Studio).

Chosen by `get_provider("openai-compatible")`. The base URL must be https, or http on a loopback host only, so the
API key and the requirements text never travel in clear text over a network."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request

from .base import LLMProvider, LLMResponse, ProviderError


class OpenAICompatProvider(LLMProvider):
    """Any server that speaks /v1/chat/completions (OpenAI, Ollama, vLLM, LM Studio...)."""

    name = "openai-compatible"

    def __init__(self, base_url: str, model: str, api_key: str = "") -> None:
        """Validate the settings. Raises ValueError for an empty model or a base URL that is not https (or loopback http)."""
        if not model:
            raise ValueError("R2T_OPENAI_MODEL is required for the openai-compatible provider")
        parts = urllib.parse.urlsplit(base_url.strip())
        host = (parts.hostname or "").lower()
        loopback = host in {"localhost", "127.0.0.1", "::1"}
        if not host or not (parts.scheme == "https" or (parts.scheme == "http" and loopback)):
            raise ValueError("R2T_OPENAI_BASE_URL must start with https:// (http:// is allowed only for localhost)")
        self.base_url = base_url.strip().rstrip("/")
        self.model = model
        self.api_key = api_key

    def complete(self, system: str, prompt: str, *, max_tokens: int = 4096) -> LLMResponse:
        """POST one chat completion and return the first choice's text. Raises ProviderError on a failed or empty answer."""
        body = json.dumps(
            {
                "model": self.model,
                "max_tokens": max_tokens,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": prompt},
                ],
            }
        ).encode()
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        req = urllib.request.Request(f"{self.base_url}/chat/completions", body, headers)
        try:
            with urllib.request.urlopen(req, timeout=600) as resp:
                data = json.load(resp)
            text = data["choices"][0]["message"]["content"].strip()
        except (urllib.error.URLError, KeyError, IndexError, json.JSONDecodeError) as exc:
            raise ProviderError(f"openai-compatible call failed: {exc}") from exc
        if not text:
            raise ProviderError("openai-compatible returned empty output")
        return LLMResponse(text, self.name, self.model)
