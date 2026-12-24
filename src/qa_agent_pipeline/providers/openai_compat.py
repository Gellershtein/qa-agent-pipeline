"""Backend for any server that speaks the OpenAI chat-completions HTTP API (OpenAI, Ollama, vLLM, LM Studio).

Chosen by `get_provider("openai-compatible")`. The base URL must be https, or http on a loopback host only, so the
API key and the requirements text never travel in clear text over a network."""

from __future__ import annotations

import http.client
import json
import os
import urllib.parse
import urllib.request

from .base import LLMProvider, LLMResponse, ProviderError

# Room for one answer when R2T_OPENAI_MAX_TOKENS is unset. A full test model with autotests needs far more than 4096.
MAX_TOKENS = 16_000


def _max_tokens_from_env() -> int:
    """R2T_OPENAI_MAX_TOKENS, or the default when unset. Raises ValueError for anything but a positive whole number."""
    value = os.environ.get("R2T_OPENAI_MAX_TOKENS", "").strip()
    if not value:
        return MAX_TOKENS
    if not value.isdigit() or int(value) < 1:
        raise ValueError("R2T_OPENAI_MAX_TOKENS must be a positive whole number")
    return int(value)


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """urllib would send the API key along to the new address, so a redirect is an HTTP error here."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        """No new request: urllib then raises `HTTPError` with the redirect status."""
        return None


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
        self.max_tokens = _max_tokens_from_env()
        self.reasoning = os.environ.get("R2T_OPENAI_REASONING", "").strip()

    def complete(self, system: str, prompt: str, *, max_tokens: int | None = None) -> LLMResponse:
        """POST one chat completion and return the first choice's text.

        Raises ProviderError on a failed or empty answer and on one that was cut off at the token limit: half a document
        would only fail the gate with a misleading reason."""
        limit = max_tokens or self.max_tokens
        payload = {
            "model": self.model,
            "max_tokens": limit,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
        }
        if self.reasoning:  # sent only on request: not every server knows the field
            payload["reasoning_effort"] = self.reasoning
        body = json.dumps(payload).encode()
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        req = urllib.request.Request(f"{self.base_url}/chat/completions", body, headers)
        try:
            with urllib.request.build_opener(_NoRedirects).open(req, timeout=600) as resp:
                data = json.load(resp)
            choice = data["choices"][0]
            # some local models put their reasoning into the answer; only the text after it is the answer
            text = (choice["message"]["content"] or "").rsplit("</think>", 1)[-1].strip()
        except (OSError, http.client.HTTPException, KeyError, IndexError, json.JSONDecodeError) as exc:
            # OSError covers URLError and a read timeout, HTTPException an answer that breaks off
            raise ProviderError(f"openai-compatible call failed: {exc}") from exc
        if choice.get("finish_reason") == "length":
            raise ProviderError(
                f"the answer was cut off at the token limit ({limit}): raise R2T_OPENAI_MAX_TOKENS, give the model a larger "
                "context, or turn its reasoning down with R2T_OPENAI_REASONING"
            )
        if not text:
            raise ProviderError("openai-compatible returned empty output")
        return LLMResponse(text, self.name, self.model)
