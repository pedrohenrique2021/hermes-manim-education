"""Escolha do cliente a partir da configuração."""

from __future__ import annotations

from pathlib import Path

from ..config import Settings
from ..errors import LLMError
from .base import LLMClient
from .ollama import OllamaClient
from .openai_compat import OpenAICompatClient
from .replay import ReplayClient

PROVIDERS = ("ollama", "openai", "replay")


def make_client(
    settings: Settings | None = None,
    *,
    provider: str | None = None,
    model: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    replay_dir: str | Path | None = None,
) -> LLMClient:
    cfg = settings or Settings.from_env()
    chosen = (provider or cfg.provider).lower()
    if chosen == "ollama":
        return OllamaClient(model or cfg.model, base_url or cfg.base_url, timeout=cfg.timeout, num_ctx=cfg.num_ctx)
    if chosen in ("openai", "openai-compat"):
        return OpenAICompatClient(model or cfg.model, base_url or cfg.base_url, api_key or cfg.api_key, timeout=cfg.timeout)
    if chosen == "replay":
        if replay_dir is None:
            raise LLMError("O provedor 'replay' precisa de --replay-dir.")
        return ReplayClient.from_dir(replay_dir)
    raise LLMError(f"Provedor desconhecido: {chosen!r}. Use um de {PROVIDERS}.")
