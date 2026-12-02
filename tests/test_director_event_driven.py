"""The director wakes on events, batches a burst, and drops a stale scene."""
import json
import threading
import time

from agent.director import DIRECTOR_TOOLS, Director, filter_stale_calls
from agent.framework import Agent
from game.events import EnteredRoom, ItemUsed, Searched


class ScriptClient:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []
        self.last_error = None
        self.last_diag = {}
        self.preferred = "fake"
        self.started = threading.Event()
        self.release = threading.Event()
        self.hold = False

    def chat(self, messages, json_format=False, temperature=0.9, num_predict=900,
             timeout=None, tag="chat", schema=None, think=False):
        self.calls.append({"messages": messages, "temperature": temperature, "tag": tag})
        self.last_diag = {"model": "fake", "raw": "", "latency_ms": 1, "error": None}
        self.started.set()
        if self.hold:
            self.release.wait(2)
        if self.replies:
            return self.replies.pop(0)
        return "[]"


def _director(client, debounce=0.05, idle=0):
    director = Director(client, {
        "director_interval_seconds": 30,
        "director_debounce_seconds": debounce,
        "director_idle_ambient_seconds": idle,
        "director_memory_limit": 16,
        "content_directive": "",
    })
    director.agent = Agent("director", "persona", DIRECTOR_TOOLS, client, memory_limit=16)
    director.snapshot_provider = lambda: "SCENE gate"
    director.facts_provider = lambda: "FACT-SHEET blood_coin still needed: flag:ash_hired"
    return director


def _run(director):
    stop = threading.Event()
    thread = threading.Thread(target=director._run, args=(stop,), daemon=True)
    thread.start()
    return stop, thread


def _stop(director, stop, thread):
    stop.set()
    director._nudge.set()
    thread.join(1.5)


def test_a_burst_is_one_call_and_the_fact_sheet_is_in_the_prompt():
    client = ScriptClient(["[]"])
    director = _director(client, debounce=0.08)
    stop, thread = _run(director)
    try:
        director.post_batch([EnteredRoom(0, "Thornwood Road", "exterior", ("well",))], 10)
        director.post_batch([Searched("r0_well", "well", 0, "Thornwood Road", 1)], 10)
        assert client.started.wait(1.5)
        text = client.calls[0]["messages"][1]["content"]
        assert "FACT-SHEET" in text
        assert "DURABLE FACTS" in text
        assert "Thornwood Road" in text
        assert "r0_well" in text
        assert len(client.calls) == 1
    finally:
        _stop(director, stop, thread)


def test_a_high_priority_event_does_not_wait_out_the_debounce():
    client = ScriptClient(["[]"])
    director = _director(client, debounce=2.0)
    stop, thread = _run(director)
    try:
        # Let the worker block on the queue before the event arrives.
        time.sleep(0.05)
        started = time.monotonic()
        director.post_batch([ItemUsed("blood_coin", "Blood Coin", "r1_altar", "altar", 1)], 0)
        assert client.started.wait(0.6)
        assert time.monotonic() - started < 0.6
    finally:
        _stop(director, stop, thread)


def test_idle_ambient_off_does_not_call_the_model():
    client = ScriptClient(["[]"])
    director = _director(client, debounce=0.05, idle=0)
    stop, thread = _run(director)
    try:
        time.sleep(0.25)
        assert client.calls == []
    finally:
        _stop(director, stop, thread)


def test_stale_scene_calls_are_dropped_and_items_remain():
    raw = json.dumps([
        {"tool": "say", "args": {"speaker": "narrator", "text": "You are still at the gate."}},
        {"tool": "spawn_encounter", "args": {"kind": "wolf", "count": 1}},
        {"tool": "offer_choices", "args": {"prompt": "Stay?", "options": ["Yes", "No"]}},
        {"tool": "give_item", "args": {"name": "clue", "desc": "a scrap"}},
    ])
    client = ScriptClient([raw])
    client.hold = True
    director = _director(client, debounce=0.01)
    director.note_generation(0, 0, 1)
    stop, thread = _run(director)
    try:
        director.post_batch([EnteredRoom(0, "Gate", "exterior", ())], 0)
        assert client.started.wait(1.5)
        director.note_generation(2, 1, 4)
        client.release.set()
        deadline = time.monotonic() + 1.5
        queued = []
        while time.monotonic() < deadline and len(queued) < 1:
            queued.extend(director.drain())
            time.sleep(0.02)
        tools = [call["tool"] for call in queued]
        assert "give_item" in tools
        assert "say" not in tools
        assert "spawn_encounter" not in tools
        assert "offer_choices" not in tools
    finally:
        client.release.set()
        _stop(director, stop, thread)


def test_filter_keeps_a_reply_from_the_same_room_and_beat():
    calls = [
        {"tool": "say", "args": {"speaker": "knight", "text": "Here."}},
        {"tool": "give_item", "args": {"name": "key", "desc": "iron"}},
    ]
    assert filter_stale_calls(calls, (1, 2, 3), (1, 2, 9)) == calls
    dropped = filter_stale_calls(calls, (1, 2, 3), (1, 3, 4))
    assert [c["tool"] for c in dropped] == ["give_item"]
