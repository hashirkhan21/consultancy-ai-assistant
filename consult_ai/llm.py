"""Optional model step. The workflows run without it.

LLM_PROVIDER=offline (default)  rule-based extraction only, no network
LLM_PROVIDER=anthropic          Claude via the official `anthropic` SDK
LLM_PROVIDER=openai             OpenAI via the official `openai` SDK

Each provider returns a dict that matches a JSON schema. Callers validate
that dict themselves and fall back to the offline result if the model call
fails or returns something unusable, so a bad response never reaches a client.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Protocol

log = logging.getLogger(__name__)


class LLMError(RuntimeError):
    """The model call failed or returned unusable output."""


class Provider(Protocol):
    name: str

    def complete_json(self, system: str, user: str, schema: dict) -> dict: ...


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, model: str | None = None, effort: str | None = None):
        try:
            import anthropic
        except ImportError as exc:  # pragma: no cover - depends on install
            raise LLMError("pip install anthropic to use LLM_PROVIDER=anthropic") from exc
        # The client reads ANTHROPIC_API_KEY (or an `ant auth login` profile)
        # and retries rate limits and server errors on its own.
        self._client = anthropic.Anthropic()
        self.model = model or os.getenv("ANTHROPIC_MODEL", "claude-opus-5-6")
        self.effort = effort or os.getenv("ANTHROPIC_EFFORT", "medium")

    def complete_json(self, system: str, user: str, schema: dict) -> dict:
        import anthropic

        try:
            response = self._client.beta.messages.create(
                model=self.model,
                max_tokens=16000,
                system=system,
                messages=[{"role": "user", "content": user}],
                output_config={
                    "effort": self.effort,
                    "format": {"type": "json_schema", "schema": schema},
                },
                # if a safety check declines, the API retries on a fallback model
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except anthropic.APIConnectionError as exc:
            raise LLMError(f"could not reach the Claude API: {exc}") from exc
        except anthropic.APIStatusError as exc:
            raise LLMError(f"Claude API error {exc.status_code}: {exc.message}") from exc

        if response.stop_reason != "end_turn":
            raise LLMError(f"no usable output (stop_reason={response.stop_reason})")
        text = "".join(b.text for b in response.content if b.type == "text")
        return _loads(text)


class OpenAIProvider:
    name = "openai"

    def __init__(self, model: str | None = None):
        try:
            import openai
        except ImportError as exc:  # pragma: no cover - depends on install
            raise LLMError("pip install openai to use LLM_PROVIDER=openai") from exc
        self._client = openai.OpenAI()  # reads OPENAI_API_KEY
        self.model = model or os.getenv("OPENAI_MODEL")
        if not self.model:
            raise LLMError("set OPENAI_MODEL to the model you want to use")

    def complete_json(self, system: str, user: str, schema: dict) -> dict:
        import openai

        prompt = (
            f"{system}\n\nReply with one JSON object that matches this JSON schema, "
            f"and nothing else:\n{json.dumps(schema)}"
        )
        try:
            response = self._client.chat.completions.create(
                model=self.model,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": prompt},
                    {"role": "user", "content": user},
                ],
            )
        except openai.OpenAIError as exc:
            raise LLMError(f"OpenAI API error: {exc}") from exc
        choice = response.choices[0]
        if choice.finish_reason != "stop":
            raise LLMError(f"no usable output (finish_reason={choice.finish_reason})")
        return _loads(choice.message.content or "")


def _loads(text: str) -> dict:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise LLMError(f"model returned invalid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise LLMError("model returned JSON that is not an object")
    return data


def get_provider(name: str | None = None) -> Provider | None:
    """Return the configured provider, or None for offline mode."""
    name = (name or os.getenv("LLM_PROVIDER", "offline")).strip().lower()
    if name in ("", "offline", "none"):
        return None
    if name in ("anthropic", "claude"):
        return AnthropicProvider()
    if name == "openai":
        return OpenAIProvider()
    raise LLMError(f"unknown LLM_PROVIDER '{name}' (use offline, anthropic or openai)")
