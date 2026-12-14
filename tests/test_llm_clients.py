"""Clientes de LLM contra o servidor HTTP falso."""

from __future__ import annotations

import pytest

from hermes_education.config import Settings
from hermes_education.errors import LLMError
from hermes_education.llm import make_client
from hermes_education.llm.ollama import OllamaClient
from hermes_education.llm.openai_compat import OpenAICompatClient
from hermes_education.llm.replay import ReplayClient

SCHEMA = {"type": "object", "properties": {"a": {"type": "integer"}}, "required": ["a"]}
MSG = [{"role": "user", "content": "oi"}]


def test_ollama_chat_and_health(fake_llm):
    fake_llm.queue('{"a": 1}')
    client = OllamaClient("qwen3:8b", fake_llm.url, num_ctx=32768)
    assert client.chat(MSG, schema=SCHEMA) == '{"a": 1}'
    payload = fake_llm.chat_payloads()[0]
    assert payload["format"] == SCHEMA and payload["options"]["num_ctx"] == 32768 and payload["stream"] is False
    assert client.health() == {"reachable": True, "models": ["qwen3:8b"], "model_available": True}
    assert OllamaClient("outro", fake_llm.url).health()["model_available"] is False


def test_ollama_without_schema_asks_for_json(fake_llm):
    fake_llm.queue("{}")
    OllamaClient("m", fake_llm.url).chat(MSG)
    assert fake_llm.chat_payloads()[0]["format"] == "json"


def test_unreachable_server_is_llm_error():
    with pytest.raises(LLMError, match="conectar"):
        OllamaClient("m", "http://127.0.0.1:9", timeout=2).chat(MSG)


def test_openai_compat_sends_schema_and_key(fake_llm):
    fake_llm.queue('{"a": 2}')
    client = OpenAICompatClient("gpt-x", fake_llm.url + "/v1", "segredo")
    assert client.chat(MSG, schema=SCHEMA, stage="analysis") == '{"a": 2}'
    request = [r for r in fake_llm.requests if r["payload"]][0]
    assert request["path"] == "/v1/chat/completions"
    assert request["headers"]["Authorization"] == "Bearer segredo"
    assert request["payload"]["response_format"]["type"] == "json_schema"
    assert client.health()["model_available"] is True or client.health()["models"] == ["qwen3:8b"]


def test_openai_compat_falls_back_when_format_unsupported(fake_llm):
    fake_llm.queue((400, "json_schema não suportado"), (400, "json_object não suportado"), '{"a": 3}')
    client = OpenAICompatClient("m", fake_llm.url, None)
    assert client.chat(MSG, schema=SCHEMA) == '{"a": 3}'
    formats = [p.get("response_format", {}).get("type") for p in fake_llm.chat_payloads()]
    assert formats == ["json_schema", "json_object", None]


def test_openai_compat_server_error_is_not_swallowed(fake_llm):
    fake_llm.queue((500, "erro interno"))
    with pytest.raises(LLMError):
        OpenAICompatClient("m", fake_llm.url, None).chat(MSG, schema=SCHEMA)


def test_replay_client_by_stage_and_sequence():
    client = ReplayClient({"analysis": ["um", "dois"], "solution": {"k": 1}})
    assert client.chat(MSG, stage="analysis") == "um"
    assert client.chat(MSG, stage="analysis") == "dois"
    assert client.chat(MSG, stage="analysis") == "dois"      # repete a última
    assert client.chat(MSG, stage="solution") == '{"k": 1}'
    with pytest.raises(LLMError):
        client.chat(MSG, stage="outra")


def test_factory_builds_each_provider(tmp_path):
    assert isinstance(make_client(provider="ollama", model="m"), OllamaClient)
    assert isinstance(make_client(provider="openai", model="m", base_url="http://x/v1"), OpenAICompatClient)
    with pytest.raises(LLMError):
        make_client(provider="replay")
    with pytest.raises(LLMError):
        make_client(provider="nao-existe")
    with pytest.raises(LLMError):
        make_client(provider="replay", replay_dir=tmp_path)   # pasta vazia


def test_settings_from_env(monkeypatch):
    monkeypatch.setenv("HME_PROVIDER", "openai")
    monkeypatch.setenv("HME_MODEL", "abc")
    monkeypatch.setenv("HME_NUM_CTX", "4096")
    cfg = Settings.from_env()
    assert (cfg.provider, cfg.model, cfg.num_ctx) == ("openai", "abc", 4096)
