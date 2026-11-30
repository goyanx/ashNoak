"""OpenRouter client tests. requests.post is mocked; nothing is sent."""
import json

import requests

from agent.director import DIRECTOR_TOOLS, Director
from agent.dotenv import load_dotenv
from agent.framework import Agent
from agent.llm import make_client
from agent.openrouter_client import (
    DEFAULT_MODEL, MISSING_KEY, SUGGESTED_MODELS, OpenRouterClient,
)


def _cfg(model="openai/gpt-4o-mini", base="https://openrouter.ai/api/v1"):
    return {
        "llm": {"provider": "openrouter"},
        "ollama": {"host": "http://127.0.0.1:11434", "model": "local",
                   "request_timeout_seconds": 30},
        "openrouter": {"base_url": base, "model": model},
    }


class _Resp:
    def __init__(self, status, body):
        self.status_code = status
        self.text = body if isinstance(body, str) else json.dumps(body)
        self._body = body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} Client Error", response=self)

    def json(self):
        if isinstance(self._body, str):
            raise ValueError("not json")
        return self._body


def _client(monkeypatch, replies, model="openai/gpt-4o-mini", key="sk-test"):
    monkeypatch.setenv("OPENROUTER_API_KEY", key)
    client = OpenRouterClient(_cfg(model=model))
    seen = []

    def post(url, json=None, headers=None, timeout=None):
        seen.append({"url": url, "json": json, "headers": headers, "timeout": timeout})
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr("agent.openrouter_client.requests.post", post)
    return client, seen


def test_missing_key_is_an_error_and_does_not_call_network(monkeypatch):
    monkeypatch.setattr("agent.openrouter_client.load_dotenv", lambda *a, **k: None)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)

    def boom(*args, **kwargs):
        raise AssertionError("network was called without a key")

    monkeypatch.setattr("agent.openrouter_client.requests.post", boom)
    client = OpenRouterClient(_cfg())
    assert client.available() is False
    assert client.startup_error() == MISSING_KEY
    assert client.chat([{"role": "user", "content": "hi"}], schema={"type": "object"}) is None
    assert client.last_error == MISSING_KEY
    assert client.last_diag["provider"] == "openrouter"
    text, ok = client.menu_status()
    assert ok is False
    assert "no API key" in text
    hint, warn = client.picker_hint()
    assert warn is True
    assert "OPENROUTER_API_KEY" in hint


def test_chat_sends_json_schema_and_reads_openai_content(monkeypatch):
    schema = {"type": "object", "properties": {"calls": {"type": "array"}}}
    body = {"choices": [{"message": {"role": "assistant", "content": "{\"calls\": []}"}}]}
    client, seen = _client(monkeypatch, [_Resp(200, body)])
    text = client.chat(
        [{"role": "user", "content": "go"}],
        schema=schema, temperature=0.2, num_predict=400, tag="director", think=False,
    )
    assert text == "{\"calls\": []}"
    call = seen[0]
    assert call["url"] == "https://openrouter.ai/api/v1/chat/completions"
    assert call["headers"]["Authorization"] == "Bearer sk-test"
    assert "think" not in call["json"]
    assert call["json"]["model"] == "openai/gpt-4o-mini"
    assert call["json"]["max_tokens"] == 400
    assert call["json"]["temperature"] == 0.2
    fmt = call["json"]["response_format"]
    assert fmt["type"] == "json_schema"
    assert fmt["json_schema"]["schema"] == schema
    assert fmt["json_schema"]["strict"] is False
    assert client.last_diag["provider"] == "openrouter"
    assert client.last_error is None


def test_reasoning_channel_is_used_when_content_is_empty(monkeypatch):
    body = {"choices": [{"message": {
        "content": "",
        "reasoning": '[{"tool": "narrate", "args": {"text": "From reasoning."}}]',
    }}]}
    client, _seen = _client(monkeypatch, [_Resp(200, body)])
    text = client.chat([{"role": "user", "content": "go"}], schema={"type": "object"})
    assert "From reasoning." in text


def test_tool_calls_shape_is_handed_to_the_parser(monkeypatch):
    body = {"choices": [{"message": {
        "content": None,
        "tool_calls": [{
            "function": {
                "name": "say",
                "arguments": json.dumps({"speaker": "knight", "text": "Hold."}),
            }
        }],
    }}]}
    client, _seen = _client(monkeypatch, [_Resp(200, body)])
    text = client.chat([{"role": "user", "content": "go"}])
    assert "Hold." in text


def test_schema_rejection_falls_back_to_json_object_then_sticks(monkeypatch):
    schema = {"type": "object"}
    replies = [
        _Resp(400, "response_format json_schema is not supported"),
        _Resp(200, {"choices": [{"message": {"content": "[]"}}]}),
        _Resp(200, {"choices": [{"message": {"content": "{}"}}]}),
    ]
    client, seen = _client(monkeypatch, replies)
    assert client.chat([{"role": "user", "content": "a"}], schema=schema) == "[]"
    assert seen[0]["json"]["response_format"]["type"] == "json_schema"
    assert seen[1]["json"]["response_format"] == {"type": "json_object"}
    assert client.chat([{"role": "user", "content": "b"}], schema=schema) == "{}"
    assert len(seen) == 3
    assert seen[2]["json"]["response_format"] == {"type": "json_object"}


def test_json_object_rejection_falls_back_to_plain(monkeypatch):
    replies = [
        _Resp(400, "json_object response_format unsupported"),
        _Resp(200, {"choices": [{"message": {"content": "{\"title\": \"Ash\"}"}}]}),
    ]
    client, seen = _client(monkeypatch, replies)
    text = client.chat([{"role": "user", "content": "forge"}], json_format=True, tag="forge")
    assert "Ash" in text
    assert seen[0]["json"]["response_format"]["type"] == "json_object"
    assert "response_format" not in seen[1]["json"]


def test_plain_console_call_sends_no_response_format(monkeypatch):
    body = {"choices": [{"message": {"content": "As you wish."}}]}
    client, seen = _client(monkeypatch, [_Resp(200, body)])
    assert client.chat([{"role": "user", "content": "hello"}], tag="console") == "As you wish."
    assert "response_format" not in seen[0]["json"]


def test_error_body_does_not_keep_the_api_key(monkeypatch):
    replies = [_Resp(401, "bad key sk-test-secret")]
    client, _seen = _client(monkeypatch, replies, key="sk-test-secret")
    assert client.chat([{"role": "user", "content": "x"}]) is None
    assert "sk-test-secret" not in (client.last_error or "")
    assert "bad key" in client.last_error


def test_picker_lists_suggestions_and_the_configured_model(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test")
    client = OpenRouterClient(_cfg(model="anthropic/claude-3.5-haiku"))
    names = client.chat_models()
    assert names[0] == "anthropic/claude-3.5-haiku"
    for suggested in SUGGESTED_MODELS:
        assert suggested in names
    client.set_model("qwen/qwen-2.5-7b-instruct")
    assert client.resolve_model() == "qwen/qwen-2.5-7b-instruct"
    assert client.config_section == "openrouter"


def test_make_client_selects_provider():
    ollama = make_client({"ollama": {
        "host": "http://127.0.0.1:11434",
        "model": "qwen2.5:7b-instruct",
        "fallback_to_any_model": False,
    }})
    assert ollama.provider == "ollama"
    assert ollama.config_section == "ollama"
    routed = make_client(_cfg())
    assert routed.provider == "openrouter"
    assert routed.preferred == DEFAULT_MODEL
    unknown = make_client({"llm": {"provider": "somewhere"}, "ollama": {
        "host": "http://127.0.0.1:11434", "model": "mistral",
    }})
    assert unknown.provider == "ollama"


def test_dotenv_does_not_override_existing(tmp_path, monkeypatch):
    path = tmp_path / ".env"
    path.write_text(
        '# comment\n'
        'export OPENROUTER_API_KEY="from-file"\n'
        'OTHER=kept\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("OPENROUTER_API_KEY", "already")
    monkeypatch.delenv("OTHER", raising=False)
    assert load_dotenv(str(path)) is True
    assert __import__("os").environ["OPENROUTER_API_KEY"] == "already"
    assert __import__("os").environ["OTHER"] == "kept"


def test_director_lamp_is_error_when_the_key_is_missing(monkeypatch):
    monkeypatch.setattr("agent.openrouter_client.load_dotenv", lambda *a, **k: None)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    client = OpenRouterClient(_cfg())
    director = Director(client, {"director_interval_seconds": 30})
    director.agent = Agent("director", "persona", DIRECTOR_TOOLS, client)
    director.snapshot_provider = lambda: "Kael at the gate."
    director._tick()
    assert director.status == "error"
    snap = director.debug_snapshot()
    assert snap["provider"] == "openrouter"
    assert snap["model"] == "openai/gpt-4o-mini"
    assert snap["error"] == MISSING_KEY
    assert snap["outcome"] == "error"
    assert director.out.empty()


def test_default_model_is_the_cheap_json_one():
    assert DEFAULT_MODEL == "openai/gpt-4o-mini"
    assert DEFAULT_MODEL in SUGGESTED_MODELS
