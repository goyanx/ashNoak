"""Director tool-call parsing, with the LLM mocked.

No Ollama process. Replies are strings the way /api/chat would hand them
back: thinking tags, wrappers, flat arguments, and empty bodies.
"""
import json
import time

import requests

from agent.director import (
    DIRECTOR_TOOLS, Director, ItemGrace, item_use_fallback,
)
from agent.framework import (
    RETRY_TEMPERATURE, STEP_TEMPERATURE, Agent, extract_json, interpret_calls,
    visible_reply,
)
from agent.ollama_client import OllamaClient


STORY = {
    "title": "Ash",
    "promise": "Someone burned the hold.",
    "beats": ["a", "b", "c", "d", "e"],
    "payoff": "The vow breaks.",
    "dragon_role": "villain",
}


class FakeClient:
    """Records chat kwargs and pops scripted replies. None means no body."""

    def __init__(self, replies, model="fake-model"):
        self.replies = list(replies)
        self.calls = []
        self.last_error = None
        self.last_diag = {}
        self.model = model
        self.preferred = model

    def chat(self, messages, json_format=False, temperature=0.9, num_predict=900,
             timeout=None, tag="chat", schema=None, think=False):
        self.calls.append({
            "messages": messages,
            "temperature": temperature,
            "num_predict": num_predict,
            "schema": schema,
            "think": think,
            "tag": tag,
        })
        raw = self.replies.pop(0) if self.replies else None
        if raw is None:
            self.last_error = "no reply"
            text = None
            content = ""
        else:
            self.last_error = None
            text = raw
            content = raw
        self.last_diag = {
            "model": self.model,
            "raw": content,
            "thinking": "",
            "text": text or "",
            "latency_ms": 15,
            "error": self.last_error,
        }
        return text


def _calls(raw):
    return interpret_calls(raw, DIRECTOR_TOOLS)


def test_thinking_block_then_array():
    raw = (
        "<think>The gate is wet. I should narrate, not attack.</think>\n"
        '[{"tool": "narrate", "args": {"text": "Ash on the gate."}}]'
    )
    calls, outcome, rejected = _calls(raw)
    assert outcome == "ok"
    assert rejected == []
    assert calls == [{"tool": "narrate", "args": {"text": "Ash on the gate."}}]


def test_think_block_does_not_shadow_the_answer():
    raw = (
        '<think>{"tool": "harm", "args": {"target": "knight", "amount": "2"}}</think>'
        '[{"tool": "say", "args": {"speaker": "knight", "text": "Hold."}}]'
    )
    text = visible_reply(raw)
    calls, outcome, _ = interpret_calls(text, DIRECTOR_TOOLS)
    assert outcome == "ok"
    assert calls[0]["tool"] == "say"
    assert calls[0]["args"]["text"] == "Hold."


def test_unclosed_think_still_finds_json():
    raw = '<think>still writing\n[{"tool": "narrate", "args": {"text": "Rain."}}]'
    calls, outcome, _ = _calls(raw)
    assert outcome == "ok"
    assert calls[0]["args"]["text"] == "Rain."


def test_thinking_channel_when_content_is_empty():
    text = visible_reply(
        "",
        '[{"tool": "say", "args": {"speaker": "princess", "text": "Come."}}]',
    )
    calls, outcome, _ = interpret_calls(text, DIRECTOR_TOOLS)
    assert outcome == "ok"
    assert calls[0]["args"] == {"speaker": "princess", "text": "Come."}


def test_markdown_fence():
    raw = '```json\n[{"tool": "narrate", "args": {"text": "The bell."}}]\n```'
    calls, outcome, _ = _calls(raw)
    assert outcome == "ok"
    assert calls[0]["args"]["text"] == "The bell."


def test_tool_calls_wrapper_and_function_arguments_string():
    raw = json.dumps({
        "tool_calls": [{
            "type": "function",
            "function": {
                "name": "say",
                "arguments": json.dumps({"speaker": "knight", "text": "Hold."}),
            },
        }]
    })
    calls, outcome, _ = _calls(raw)
    assert outcome == "ok"
    assert calls == [{"tool": "say", "args": {"speaker": "knight", "text": "Hold."}}]


def test_actions_wrapper_and_parameters_key():
    raw = json.dumps({
        "actions": [{
            "name": "narrate",
            "parameters": {"text": "Wind through the portcullis."},
        }]
    })
    calls, outcome, _ = _calls(raw)
    assert outcome == "ok"
    assert calls[0]["tool"] == "narrate"
    assert "portcullis" in calls[0]["args"]["text"]


def test_calls_wrapper():
    raw = json.dumps({
        "calls": [{"tool": "advance_beat", "args": {}}]
    })
    calls, outcome, _ = _calls(raw)
    assert outcome == "ok"
    assert calls == [{"tool": "advance_beat", "args": {}}]


def test_flat_args_say():
    raw = json.dumps({"tool": "say", "speaker": "knight", "text": "Hold fast."})
    calls, outcome, _ = _calls(raw)
    assert outcome == "ok"
    assert calls[0]["args"]["speaker"] == "knight"
    assert calls[0]["args"]["text"] == "Hold fast."


def test_flat_give_item_keeps_item_name():
    raw = json.dumps({
        "tool": "give_item",
        "name": "iron key",
        "desc": "cold to the touch",
    })
    calls, outcome, _ = _calls(raw)
    assert outcome == "ok"
    assert calls[0]["args"]["name"] == "iron key"
    assert calls[0]["args"]["desc"] == "cold to the touch"


def test_empty_args_filled_from_sibling_text():
    raw = json.dumps({
        "tool": "say",
        "args": {"speaker": "knight"},
        "text": "On your guard.",
    })
    calls, outcome, _ = _calls(raw)
    assert outcome == "ok"
    assert calls[0]["args"]["text"] == "On your guard."


def test_empty_say_is_rejected():
    raw = json.dumps([
        {"tool": "say", "args": {"speaker": "knight", "text": "  "}},
        {"tool": "narrate", "args": {"text": "The torch gutters."}},
    ])
    calls, outcome, rejected = _calls(raw)
    assert outcome == "ok"
    assert len(rejected) == 1
    assert calls == [{"tool": "narrate", "args": {"text": "The torch gutters."}}]


def test_only_empty_say_is_parse_failed():
    raw = json.dumps({"tool": "narrate", "args": {"text": ""}})
    calls, outcome, _ = _calls(raw)
    assert calls == []
    assert outcome == "parse_failed"


def test_empty_choices_and_item_are_rejected():
    raw = json.dumps([
        {"tool": "offer_choices", "args": {"prompt": "Well?", "options": []}},
        {"tool": "give_item", "args": {"name": "  ", "desc": "nothing"}},
    ])
    calls, outcome, _ = _calls(raw)
    assert calls == []
    assert outcome == "parse_failed"


def test_incidental_empty_array_does_not_hide_a_call():
    raw = 'Do not answer []. {"tool": "narrate", "args": {"text": "The ash settles."}}'
    calls, outcome, _ = _calls(raw)
    assert outcome == "ok"
    assert calls[0]["args"]["text"] == "The ash settles."


def test_concatenated_objects():
    raw = (
        '{"tool": "narrate", "args": {"text": "One."}}\n'
        '{"tool": "say", "args": {"speaker": "knight", "text": "Two."}}'
    )
    calls, outcome, _ = _calls(raw)
    assert outcome == "ok"
    assert [c["tool"] for c in calls] == ["narrate", "say"]


def test_double_encoded_array():
    inner = json.dumps([{"tool": "narrate", "args": {"text": "Packed."}}])
    calls, outcome, _ = _calls(json.dumps(inner))
    assert outcome == "ok"
    assert calls[0]["args"]["text"] == "Packed."


def test_empty_array_is_idle_not_failure():
    calls, outcome, _ = _calls("[]")
    assert calls == []
    assert outcome == "idle"
    calls, outcome, _ = _calls('{"calls": []}')
    assert outcome == "idle"


def test_none_is_transport_error():
    calls, outcome, _ = _calls(None)
    assert calls == []
    assert outcome == "error"


def test_extract_json_still_returns_a_story_object():
    raw = """```json
    {"title": "Ash", "beats": ["one", "two", "three"], "promise": "x"}
    ```"""
    data = extract_json(raw)
    assert data["title"] == "Ash"
    assert data["beats"] == ["one", "two", "three"]


def test_extract_json_skips_a_think_block():
    raw = '<think>{"title": "Draft"}</think>{"title": "Ash", "beats": []}'
    assert extract_json(raw)["title"] == "Ash"


def test_step_retries_once_on_garbage_then_accepts_json():
    good = json.dumps({"calls": [
        {"tool": "narrate", "args": {"text": "The gate holds."}}
    ]})
    client = FakeClient(["sure, I'll just chat", good])
    agent = Agent("director", "You are the game master.", DIRECTOR_TOOLS, client)
    calls = agent.step("Kael stands at the gate.")
    assert len(client.calls) == 2
    assert client.calls[0]["temperature"] == STEP_TEMPERATURE
    assert client.calls[0]["think"] is False
    assert client.calls[0]["schema"]["type"] == "object"
    assert "calls" in client.calls[0]["schema"]["properties"]
    assert client.calls[1]["temperature"] == RETRY_TEMPERATURE
    assert "ONLY JSON" in client.calls[1]["messages"][-1]["content"]
    assert calls[0]["args"]["text"] == "The gate holds."
    assert agent.last_outcome == "ok"


def test_step_does_not_retry_a_real_empty_list_or_a_transport_failure():
    client = FakeClient(["[]", None])
    agent = Agent("director", "persona", DIRECTOR_TOOLS, client)
    assert agent.step("obs") == []
    assert agent.last_outcome == "idle"
    assert agent.step("obs") == []
    assert agent.last_outcome == "error"
    assert len(client.calls) == 2
    assert all(c["temperature"] == STEP_TEMPERATURE for c in client.calls)


def test_step_empty_reply_is_parse_failed_and_retries():
    client = FakeClient(["", "   "])
    agent = Agent("director", "persona", DIRECTOR_TOOLS, client)
    assert agent.step("obs") == []
    assert agent.last_outcome == "parse_failed"
    assert len(client.calls) == 2
    assert client.calls[1]["temperature"] == RETRY_TEMPERATURE


def test_tick_reports_parse_failed_not_idle():
    client = FakeClient(["nope", "still nope"])
    director = Director(client, {"director_interval_seconds": 30})
    director.agent = Agent("director", "persona", DIRECTOR_TOOLS, client)
    director.snapshot_provider = lambda: "Kael is at the gate."
    director._tick()
    assert director.status == "parse_failed"
    assert director.out.empty()
    snap = director.debug_snapshot()
    assert snap["outcome"] == "parse_failed"
    assert snap["status"] == "parse_failed"
    assert "nope" in snap["raw"]
    assert snap["model"] == "fake-model"
    assert snap["latency_ms"] == 15
    assert len(client.calls) == 2


def test_tick_queues_flat_and_wrapped_calls():
    raw = json.dumps({"tool_calls": [
        {"name": "say", "arguments": {"speaker": "narrator", "text": "Listen."}},
        {"tool": "give_item", "name": "locket", "desc": "warm"},
    ]})
    client = FakeClient([raw])
    director = Director(client, {"director_interval_seconds": 30})
    director.agent = Agent("director", "persona", DIRECTOR_TOOLS, client)
    director.snapshot_provider = lambda: "room"
    director._tick()
    assert director.status == "acted (2 calls)"
    queued = []
    while not director.out.empty():
        queued.append(director.out.get_nowait())
    assert queued[0]["args"]["text"] == "Listen."
    assert queued[1]["args"]["name"] == "locket"
    assert director.debug_snapshot()["tools"] == ["say", "give_item"]


def test_tick_transport_failure_is_error():
    client = FakeClient([None])
    director = Director(client, {"director_interval_seconds": 30})
    director.agent = Agent("director", "persona", DIRECTOR_TOOLS, client)
    director.snapshot_provider = lambda: "room"
    director._tick()
    assert director.status == "error"
    assert len(client.calls) == 1
    assert director.debug_snapshot()["error"] == "no reply"


def test_story_open_schedules_a_turn_immediately(monkeypatch):
    class DummyThread:
        def __init__(self, target=None, daemon=None):
            self.target = target

        def start(self):
            pass

    monkeypatch.setattr("agent.director.threading.Thread", DummyThread)
    director = Director(FakeClient([]), {
        "director_interval_seconds": 60,
        "content_directive": "",
        "director_memory_limit": 8,
    })
    director.start(STORY)
    assert director.status == "summoned"
    timeout = max(0.5, director.interval - (time.monotonic() - director._last_tick))
    assert timeout < 2


def test_item_grace_speaks_once_after_a_few_seconds():
    grace = ItemGrace(seconds=5)
    grace.arm("locket", "altar")
    assert grace.tick(4.9) is None
    line = grace.tick(0.2)
    assert line == item_use_fallback("locket", "altar")
    assert "locket" in line and "altar" in line
    assert grace.tick(3) is None


def test_item_grace_cancel_on_answer():
    grace = ItemGrace(seconds=5)
    grace.arm("key", "door")
    grace.tick(4)
    grace.cancel()
    assert grace.tick(2) is None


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


def test_chat_sends_think_false_schema_and_salvages_thinking(monkeypatch):
    client = OllamaClient({"ollama": {
        "host": "http://127.0.0.1:11434",
        "model": "huihui_ai/qwen3-abliterated:14b",
    }})
    client._model = "huihui_ai/qwen3-abliterated:14b"
    seen = []

    def post(url, json=None, timeout=None):
        seen.append(json)
        return _Resp(200, {"message": {
            "content": "",
            "thinking": '[{"tool": "narrate", "args": {"text": "From the channel."}}]',
        }})

    monkeypatch.setattr("agent.ollama_client.requests.post", post)
    text = client.chat(
        [{"role": "user", "content": "go"}],
        schema={"type": "object", "properties": {}},
        tag="director",
    )
    assert seen[0]["think"] is False
    assert seen[0]["format"]["type"] == "object"
    assert "From the channel." in text
    assert client.last_error is None
    assert client.last_diag["raw"] == ""
    assert "channel" in client.last_diag["thinking"]


def test_schema_rejection_falls_back_to_json_format(monkeypatch):
    client = OllamaClient({"ollama": {
        "host": "http://127.0.0.1:11434",
        "model": "qwen",
    }})
    client._model = "qwen"
    seen = []
    script = [
        _Resp(400, "unsupported format: schema"),
        _Resp(200, {"message": {"content": "[]"}}),
        _Resp(200, {"message": {"content": "[]"}}),
    ]

    def post(url, json=None, timeout=None):
        seen.append(json)
        return script.pop(0)

    monkeypatch.setattr("agent.ollama_client.requests.post", post)
    schema = {"type": "object", "properties": {"calls": {}}}
    assert client.chat([{"role": "user", "content": "a"}], schema=schema) == "[]"
    assert seen[0]["format"] == schema
    assert seen[1]["format"] == "json"
    assert client._schema_supported is False
    assert client.chat([{"role": "user", "content": "b"}], schema=schema) == "[]"
    assert seen[2]["format"] == "json"
    assert len(seen) == 3
