"""Configuração por variáveis de ambiente (prefixo ``HME_``)."""

from __future__ import annotations

import os
from dataclasses import dataclass


def _env(name: str, default: str) -> str:
    value = os.environ.get(name)
    return value if value not in (None, "") else default


@dataclass(frozen=True)
class Settings:
    provider: str = "ollama"
    model: str = "qwen3:8b"
    base_url: str = ""
    api_key: str = ""
    timeout: float = 600.0
    num_ctx: int = 16384
    out_dir: str = "output"

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            provider=_env("HME_PROVIDER", "ollama"),
            model=_env("HME_MODEL", "qwen3:8b"),
            base_url=_env("HME_BASE_URL", ""),
            api_key=_env("HME_API_KEY", ""),
            timeout=float(_env("HME_TIMEOUT", "600")),
            num_ctx=int(_env("HME_NUM_CTX", "16384")),
            out_dir=_env("HME_OUT", "output"),
        )
