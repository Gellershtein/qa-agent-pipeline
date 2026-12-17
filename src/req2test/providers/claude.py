from __future__ import annotations

from ._cli import run_cli
from .base import LLMProvider, LLMResponse, ProviderError


class ClaudeProvider(LLMProvider):
    """Claude via the Anthropic SDK ("api") or the Claude Code CLI ("cli")."""

    name = "claude"

    def __init__(self, mode: str = "cli", model: str = "claude-sonnet-5-5") -> None:
        if mode not in ("api", "cli"):
            raise ValueError(f"claude mode must be 'api' or 'cli', got {mode!r}")
        self.mode = mode
        self.model = model

    def complete(self, system: str, prompt: str, *, max_tokens: int = 4096) -> LLMResponse:
        if self.mode == "cli":
            text = run_cli(["claude", "-p", "--model", self.model], f"{system}\n\n{prompt}")
            return LLMResponse(text, self.name, self.model)
        try:
            import anthropic
        except ImportError as exc:
            raise ProviderError("install the SDK: pip install '.[anthropic]'") from exc
        client = anthropic.Anthropic()
        msg = client.messages.create(
            model=self.model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": prompt}],
        )
        text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text").strip()
        if not text:
            raise ProviderError("claude returned empty output")
        return LLMResponse(text, self.name, self.model)
