"""POST/GET JSON usando apenas a biblioteca padrão."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

from ..errors import LLMError


class HTTPStatusError(LLMError):
    def __init__(self, status: int, body: str):
        super().__init__(f"HTTP {status}: {body[:300]}")
        self.status = status
        self.body = body


def request_json(
    url: str,
    payload: dict[str, Any] | None = None,
    *,
    headers: dict[str, str] | None = None,
    timeout: float = 600.0,
) -> dict[str, Any]:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        method="GET" if payload is None else "POST",
        headers={"Content-Type": "application/json", **(headers or {})},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - URL vem da configuração
            body = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        raise HTTPStatusError(exc.code, exc.read().decode("utf-8", "replace")) from exc
    except urllib.error.URLError as exc:
        raise LLMError(f"Não consegui conectar em {url}: {exc.reason}") from exc
    except TimeoutError as exc:
        raise LLMError(f"Tempo esgotado ({timeout:.0f}s) esperando o modelo em {url}.") from exc
    try:
        return json.loads(body)
    except json.JSONDecodeError as exc:
        raise LLMError(f"Resposta que não é JSON de {url}: {body[:200]!r}") from exc
