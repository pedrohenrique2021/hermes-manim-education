"""Fixtures compartilhadas: dados de demonstração e um servidor HTTP que imita Ollama/OpenAI."""

from __future__ import annotations

import http.server
import importlib.util
import json
import shutil
import threading
from pathlib import Path
from typing import Any

import pytest

from hermes_education.demo import DEMO_DIR, list_demos

RENDER_OK = importlib.util.find_spec("manim") is not None and shutil.which("ffmpeg") is not None
needs_render = pytest.mark.skipif(not RENDER_OK, reason="precisa de manim e ffmpeg")


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "render: renderiza vídeos de verdade (lento)")


@pytest.fixture(scope="session")
def demo_names() -> list[str]:
    return list_demos()


def demo_files(name: str) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    base = DEMO_DIR / name
    load = lambda f: json.loads((base / f).read_text(encoding="utf-8"))  # noqa: E731
    return load("question.json"), load("analysis.json"), load("solution.json")


class FakeLLM:
    """Servidor HTTP local. ``queue`` guarda respostas de chat em ordem (texto ou (status, corpo))."""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.chat_queue: list[Any] = []
        self.tags = ["qwen3:8b"]
        fake = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:  # silencioso
                pass

            def _send(self, status: int, body: dict[str, Any]) -> None:
                data = json.dumps(body).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:  # noqa: N802
                fake.requests.append({"path": self.path, "headers": dict(self.headers), "payload": None})
                if self.path == "/api/tags":
                    self._send(200, {"models": [{"name": n} for n in fake.tags]})
                elif self.path == "/v1/models":
                    self._send(200, {"data": [{"id": n} for n in fake.tags]})
                else:
                    self._send(404, {"error": "not found"})

            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length", 0))
                payload = json.loads(self.rfile.read(length) or b"{}")
                fake.requests.append({"path": self.path, "headers": dict(self.headers), "payload": payload})
                item = fake.chat_queue.pop(0) if fake.chat_queue else "{}"
                status, content = item if isinstance(item, tuple) else (200, item)
                if status != 200:
                    self._send(status, {"error": content})
                elif self.path == "/api/chat":
                    self._send(200, {"message": {"role": "assistant", "content": content}})
                elif self.path == "/v1/chat/completions":
                    self._send(200, {"choices": [{"message": {"role": "assistant", "content": content}}]})
                else:
                    self._send(404, {"error": "not found"})

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def queue(self, *items: Any) -> None:
        self.chat_queue.extend(items)

    def chat_payloads(self) -> list[dict[str, Any]]:
        return [r["payload"] for r in self.requests if r["payload"] is not None]

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture()
def fake_llm():
    server = FakeLLM()
    yield server
    server.close()


def replay_texts(name: str) -> tuple[str, str]:
    base = DEMO_DIR / name
    return (base / "analysis.json").read_text(encoding="utf-8"), (base / "solution.json").read_text(encoding="utf-8")
