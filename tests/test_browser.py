"""Browser OpenRouter path. Fetch and localStorage are fakes. No network, no key."""
import asyncio
import json

import agent.runtime as runtime
import agent.webstore as webstore
from agent.director import DIRECTOR_TOOLS, Director
from agent.framework import Agent
from agent.llm import make_client
from agent.openrouter_client import MISSING_KEY, OpenRouterClient
from agent.openrouter_fetch import _JS
from agent.storyforge import StoryForge


def _cfg(model="openai/gpt-4o-mini"):
    return {
        "llm": {"provider": "openrouter"},
        "ollama": {"host": "http://127.0.0.1:11434", "model": "local",
                   "request_timeout_seconds": 30},
        "openrouter": {"base_url": "https://openrouter.ai/api/v1", "model": model},
        "story_count": 3,
        "story_timeout_seconds": 5,
        "content_directive": "",
        "director_interval_seconds": 30,
        "director_memory_limit": 8,
    }


def _isolate(monkeypatch, browser=False):
    monkeypatch.setattr("agent.openrouter_client.load_dotenv", lambda *a, **k: None)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    webstore.use_backend(webstore.MemoryStorage())
    if browser:
        monkeypatch.setattr(runtime, "in_browser", lambda: True)
    else:
        monkeypatch.setattr(runtime, "in_browser", lambda: False)


def _patch_fetch(monkeypatch, replies):
    seen = []

    async def post_json(url, headers, body_text, timeout):
        seen.append({
            "url": url,
            "headers": headers,
            "body": json.loads(body_text),
            "timeout": timeout,
        })
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr("agent.openrouter_fetch.post_json", post_json)
    return seen


def test_fetch_helper_calls_fetch_and_does_not_log():
    assert "fetch(" in _JS
    assert "console.log" not in _JS
    assert "Authorization" not in _JS


def test_achat_sends_schema_headers_and_downgrades(monkeypatch):
    _isolate(monkeypatch, browser=False)
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test")
    schema = {"type": "object"}
    replies = [
        (400, "response_format json_schema is not supported"),
        (200, json.dumps({"choices": [{"message": {"content": "[]"}}]})),
        (200, json.dumps({"choices": [{"message": {"content": "{}"}}]})),
    ]
    seen = _patch_fetch(monkeypatch, replies)
    client = OpenRouterClient(_cfg())

    async def run():
        first = await client.achat(
            [{"role": "user", "content": "a"}], schema=schema, temperature=0.2,
            num_predict=400, tag="director", think=False,
        )
        second = await client.achat(
            [{"role": "user", "content": "b"}], schema=schema, tag="director",
        )
        return first, second

    first, second = asyncio.run(run())
    assert first == "[]"
    assert second == "{}"
    assert seen[0]["url"] == "https://openrouter.ai/api/v1/chat/completions"
    assert seen[0]["headers"]["Authorization"] == "Bearer sk-test"
    assert seen[0]["headers"]["HTTP-Referer"] == "https://github.com/goyanx/ashNoak"
    assert seen[0]["headers"]["X-Title"] == "Ash & Oath"
    assert seen[0]["headers"]["Content-Type"] == "application/json"
    assert seen[0]["body"]["response_format"]["type"] == "json_schema"
    assert seen[0]["body"]["model"] == "openai/gpt-4o-mini"
    assert seen[0]["body"]["max_tokens"] == 400
    assert "sk-test" not in json.dumps(seen[0]["body"])
    assert seen[1]["body"]["response_format"] == {"type": "json_object"}
    assert seen[2]["body"]["response_format"] == {"type": "json_object"}
    assert len(seen) == 3


def test_achat_json_object_rejection_falls_back_to_plain(monkeypatch):
    _isolate(monkeypatch, browser=False)
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test")
    replies = [
        (400, "json_object response_format unsupported"),
        (200, json.dumps({"choices": [{"message": {"content": "{\"title\": \"Ash\"}"}}]})),
    ]
    seen = _patch_fetch(monkeypatch, replies)
    client = OpenRouterClient(_cfg())
    text = asyncio.run(client.achat(
        [{"role": "user", "content": "forge"}], json_format=True, tag="forge"))
    assert "Ash" in text
    assert seen[0]["body"]["response_format"]["type"] == "json_object"
    assert "response_format" not in seen[1]["body"]


def test_achat_scrubs_the_key_from_an_error(monkeypatch):
    _isolate(monkeypatch, browser=False)
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test-secret")
    _patch_fetch(monkeypatch, [(401, "bad key sk-test-secret")])
    client = OpenRouterClient(_cfg())
    assert asyncio.run(client.achat([{"role": "user", "content": "x"}])) is None
    assert "sk-test-secret" not in (client.last_error or "")
    assert "bad key" in (client.last_error or "")


def test_achat_without_a_key_does_not_fetch(monkeypatch):
    _isolate(monkeypatch, browser=True)
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-v1-baked-into-the-shell")

    async def boom(*args, **kwargs):
        raise AssertionError("fetch was called")

    monkeypatch.setattr("agent.openrouter_fetch.post_json", boom)
    client = OpenRouterClient(_cfg())
    text = asyncio.run(client.achat(
        [{"role": "user", "content": "hi"}], schema={"type": "object"}))
    assert text is None
    assert client.api_key() == ""
    assert client.available() is False
    assert client.startup_error() == MISSING_KEY
    assert "baked" not in (client.last_error or "")
    webstore.set_api_key("  sk-or-v1-typed  ")
    assert client.api_key() == "sk-or-v1-typed"
    webstore.clear_api_key()
    assert client.api_key() == ""
    assert client.available() is False


def test_no_key_forge_uses_the_scribe_reserve(monkeypatch):
    _isolate(monkeypatch, browser=True)
    client = OpenRouterClient(_cfg())
    forge = StoryForge(client, _cfg())
    asyncio.run(forge._run_async(forge._gen))
    slots = forge.snapshot()
    assert len(slots) == 3
    assert all(slot["status"] == "fallback" for slot in slots)
    assert all(slot["story"]["title"] for slot in slots)

    forge.start()  # no running loop: still fills the reserve instead of hanging
    slots = forge.snapshot()
    assert all(slot["status"] == "fallback" for slot in slots)


def test_localstorage_shim_holds_the_key_and_the_save(monkeypatch):
    _isolate(monkeypatch, browser=True)

    class FakeStorage:
        def __init__(self):
            self.data = {}

        def getItem(self, key):
            return self.data.get(key)

        def setItem(self, key, value):
            self.data[key] = str(value)

        def removeItem(self, key):
            self.data.pop(key, None)

    fake = FakeStorage()
    webstore.use_backend(webstore.JsLocalStorage(fake))
    assert webstore.get_api_key() is None
    assert webstore.set_api_key(' "sk-local" ') == "sk-local"
    assert fake.getItem(webstore.API_KEY) == "sk-local"
    assert webstore.get_api_key() == "sk-local"

    payload = json.dumps({"beat": 2, "story": {"title": "Ash"}})
    webstore.set_save(payload)
    assert webstore.has_save()
    assert json.loads(webstore.get_save())["beat"] == 2
    assert "sk-local" not in webstore.get_save()

    webstore.set_model("openai/gpt-4o-mini")
    assert webstore.get_model() == "openai/gpt-4o-mini"

    webstore.clear_api_key()
    assert webstore.get_api_key() is None
    assert webstore.API_KEY not in fake.data
    webstore.clear_save()
    assert webstore.has_save() is False

    fake.setItem("ashoath.openrouter_api_key", "null")
    assert webstore.get_api_key() is None


def test_clean_api_key_drops_whitespace():
    assert webstore.clean_api_key("  sk-or-v1-abc\n") == "sk-or-v1-abc"
    assert webstore.clean_api_key("'sk-or-v1-abc'") == "sk-or-v1-abc"
    assert webstore.clean_api_key("") == ""


def test_browser_forces_openrouter(monkeypatch):
    _isolate(monkeypatch, browser=True)
    client = make_client({
        "llm": {"provider": "ollama"},
        "ollama": {"host": "http://127.0.0.1:11434", "model": "local",
                   "fallback_to_any_model": False},
        "openrouter": {"model": "openai/gpt-4o-mini"},
    })
    assert client.provider == "openrouter"


def test_async_director_tick_uses_achat(monkeypatch):
    _isolate(monkeypatch, browser=True)

    class Client:
        provider = "openrouter"
        preferred = "openai/gpt-4o-mini"
        last_error = None
        last_diag = {}

        def startup_error(self):
            return None

        def chat(self, *args, **kwargs):
            raise AssertionError("sync chat on the browser tick")

        async def achat(self, messages, **kwargs):
            self.messages = messages
            self.last_diag = {
                "provider": "openrouter", "model": "fake", "raw": "[]",
                "thinking": "", "text": "[]", "latency_ms": 3, "error": None,
            }
            return "[]"

    client = Client()
    director = Director(client, _cfg())
    director.agent = Agent("director", "persona", DIRECTOR_TOOLS, client)
    director.snapshot_provider = lambda: "gate"
    director.facts_provider = lambda: "FACTS"
    asyncio.run(director._tick_async([]))
    assert "FACTS" in client.messages[1]["content"]
    assert director.status == "idle"
    assert director.out.empty()
