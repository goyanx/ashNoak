"""The Story Director: an event-triggered agent.

Gameplay events land on a priority queue. Bursts coalesce for a short
window so one model call sees the whole beat of action; dialogue choices,
item uses, and beat advances flush immediately. A slow idle timer, off
by default, is only an ambient fallback. Replies are stamped with the
room, beat, and world version they were thinking about, and room/beat
changes drop lines that would play in the wrong place.

The render loop never waits on the model.
"""
import asyncio
import queue
import threading
import time

from . import runtime
from .framework import Agent, Tool
from .trace import TRACE
from game.story_rules import format_beat_line

DIRECTOR_TOOLS = [
    Tool("say", "Speak a line of dialogue, shown on screen and voiced by TTS.",
         {"speaker": "knight|princess|dragon|narrator, or a minor NPC's name",
          "text": "the line, under 500 chars"}),
    Tool("narrate", "Narrator prose over the scene — describe, foreshadow, react.",
         {"text": "the prose, under 500 chars"}),
    Tool("offer_choices", "Present the player 2-4 dialogue/action choices. Their pick comes back to you as an event.",
         {"prompt": "what Kael is responding to", "options": "array of 2-4 short first-person options"}),
    Tool("give_item", "Put an item in Kael's inventory. Prefer a catalog id from the story; a plain name still works.",
         {"name": "short item name", "id": "optional catalog item_id", "desc": "one-line description"}),
    Tool("take_item", "Remove an item from Kael's inventory (used up, stolen, given).",
         {"name": "item name"}),
    Tool("skill_check", "Make Kael roll a stat. The engine rolls and you learn the outcome as an event.",
         {"stat": "vigor|wit|presence", "difficulty": "2-9", "reason": "what is being attempted"}),
    Tool("set_objective", "Suggest a hint for the current beat. Authored requires stay in force; this does not skip them.",
         {"kind": "slay|search|talk|story", "value": "count for slay/search; npc name for talk; ignored for story",
          "text": "short hint, not a new gate"}),
    Tool("advance_beat", "Ask the engine to resolve the current beat. It succeeds only when that beat's requires are already true.", {}),
    Tool("spawn_encounter", "Start a fight in the current room.",
         {"kind": "raider|wolf|cultist", "count": "1-4"}),
    Tool("move_actor", "Bring a cast member into the current room, or send them away.",
         {"who": "princess|dragon", "place": "here|away"}),
    Tool("kiss", "A short kiss between Kael and a partner. The moment ends without a fade to black.",
         {"partner": "princess, or a named NPC", "text": "the narration, under 500 chars"}),
    Tool("intimate_scene", "Stage a private scene between Kael and a partner: a kiss, then the room "
         "fades to black. Your `text` narration carries the moment.",
         {"partner": "princess, or a named NPC", "text": "the narration, under 500 chars"}),
    Tool("harm", "Wound someone (story consequence).", {"target": "knight|princess", "amount": "1-4"}),
    Tool("heal", "Restore hit points.", {"target": "knight|princess", "amount": "1-5"}),
]

PERSONA = """You are the GAME MASTER of a point-and-click adult adventure game —
the investigative mood of Gabriel Knight, the heroics of Quest for Glory,
in gritty retro pixels.
{content_directive}

Cast: Ser Kael the knight (the player clicks him around), Princess Maren,
Vexuragh the dragon. You may voice minor NPCs by name with say().
You are running this story outline (Sanderson promise/progress/payoff):
TITLE: {title}
PROMISE: {promise}
BEATS: {beats}
PAYOFF: {payoff}
DRAGON ROLE: {dragon_role}

Game-mastering rules:
- The ENGINE owns game truth: flags, inventory, dialogue nodes, and beat
  progression. You narrate, react, reveal clues, and offer choices. You do
  not invent gates and you do not skip them.
- DURABLE FACTS in the observation are canonical. The recent-events log is
  only a rolling window and will wrap. Trust the fact sheet when they differ.
- Local characters may already have spoken on the same instant the player
  acted. Enrich and follow up. Do not repeat their line.
- advance_beat succeeds only when the current beat's requires are already
  true. If you call it early, the engine refuses and names what is missing.
  Do not keep calling it to force the door.
- When Kael talks to someone, answer with say() in their voice and usually
  offer_choices() so the player steers the conversation.
- When the player searches or uses things, reward curiosity: narrate what it
  MEANS, give_item clues, or call skill_check for risky acts.
- Serve the CURRENT beat; escalate pressure as beats advance.
- On the final beat, stage the payoff in the lair per the dragon's role and
  pay the promise.
- Desire is part of adult stories. When the story has EARNED it — trust built,
  a beat of stillness, both willing — you may call kiss() for a short beat or
  intimate_scene() for the kiss that fades to black. Narration register is
  your judgment per the content directive. Usually let the player opt in
  through offer_choices first. Never mid-combat, never unearned; intimacy
  that costs or reveals something serves the promise best.
- Kael: terse, dry. Maren: sharp, secretive. Vexuragh: ancient, contemptuous.
- Do not repeat lines from recent events. 2-4 tool calls is the sweet spot.
- Your entire reply is JSON tool calls. No preamble and no think-tags.
  say and narrate must carry a non-empty text."""


# How long an item-use may sit on "you try the..." before a local line
# covers the silence. The model's own narration still plays if it arrives.
ITEM_USE_GRACE_SECONDS = 5.0


def item_use_fallback(item_name, target_kind):
    """A line the engine can show when a used item gets no model answer."""
    item = str(item_name or "thing").strip() or "thing"
    target = str(target_kind or "it").strip() or "it"
    return (f"You work the {item} against the {target}. "
            "Silence answers. The moment keeps its secret.")


class ItemGrace:
    """One-shot timer from an item use until a fallback line is due."""

    def __init__(self, seconds=ITEM_USE_GRACE_SECONDS):
        self.seconds = float(seconds)
        self.pending = None

    def arm(self, item, target):
        self.pending = {"left": self.seconds, "item": item, "target": target}

    def cancel(self):
        """The director answered; the fallback is no longer needed."""
        self.pending = None

    def tick(self, dt):
        """Return the fallback line once the grace expires, else None."""
        if not self.pending:
            return None
        self.pending["left"] -= dt
        if self.pending["left"] > 0:
            return None
        item = self.pending["item"]
        target = self.pending["target"]
        self.pending = None
        return item_use_fallback(item, target)


# Tools the engine drops when the reply belongs to an older room or beat.
# Inventory and beat requests are checked again on the game thread.
STALE_ROOM_TOOLS = frozenset({
    "say", "narrate", "offer_choices", "spawn_encounter",
    "move_actor", "kiss", "intimate_scene", "harm",
})


def filter_stale_calls(calls, stamped, current):
    """Drop scene-local calls whose room or beat no longer matches.

    `stamped` and `current` are (room_idx, beat_idx, state_version).
    A newer state_version in the same room and beat is still the same
    scene — the player kept acting — so those calls are kept.
    """
    if not stamped or not current:
        return list(calls)
    if (stamped[0], stamped[1]) == (current[0], current[1]):
        return list(calls)
    kept = []
    for call in calls:
        tool = call.get("tool") if isinstance(call, dict) else None
        if tool in STALE_ROOM_TOOLS:
            TRACE.log("stale_drop", tool=tool, stamped=list(stamped), current=list(current))
            continue
        kept.append(call)
    return kept


class Director:
    def __init__(self, client, cfg):
        self.client = client
        self.cfg = cfg
        # Kept so a story-open still looks immediate to older callers.
        # The worker does not poll on this interval.
        self.interval = max(10, int(cfg.get("director_interval_seconds", 60)))
        self.idle_ambient = max(0, int(cfg.get("director_idle_ambient_seconds", 0) or 0))
        self.debounce = max(0.0, float(cfg.get("director_debounce_seconds", 0.6) or 0.6))
        self.out = queue.Queue()
        self.agent = None
        self.snapshot_provider = None  # set by the game: () -> str
        self.facts_provider = None     # set by the game: () -> durable fact sheet
        self._nudge = threading.Event()
        self._stop = threading.Event()
        self._thread = None
        self._task = None
        self._last_tick = 0.0
        self._busy = False
        self.status = "idle"
        self.debug = {}
        self._queue = []
        self._seq = 0
        self._q_lock = threading.Lock()
        self._lock = threading.Lock()
        self._generation = (0, 0, 0)

    # ------------------------------------------------------------ lifecycle

    def start(self, story):
        self.stop()
        beats = story.get("beats") or []
        persona = PERSONA.format(
            content_directive=self.cfg.get("content_directive", ""),
            title=story["title"], promise=story["promise"],
            beats=" | ".join(format_beat_line(i, b) for i, b in enumerate(beats)),
            payoff=story["payoff"], dragon_role=story["dragon_role"])
        self.agent = Agent("director", persona, DIRECTOR_TOOLS, self.client,
                           memory_limit=int(self.cfg.get("director_memory_limit", 48)))
        self._stop = threading.Event()
        stop = self._stop
        self._nudge.clear()
        with self._q_lock:
            self._queue.clear()
            self._seq = 0
        # Back-date so anything still measuring "time since a tick" sees
        # the opening as already due. The worker itself waits on events.
        self._last_tick = time.monotonic() - self.interval
        self.status = "summoned"
        if runtime.in_browser():
            self._thread = None
            self._task = runtime.schedule(self._run_async(stop))
        else:
            self._task = None
            self._thread = threading.Thread(target=lambda: self._run(stop), daemon=True)
            self._thread.start()

    def stop(self):
        self._stop.set()
        self._nudge.set()
        task = self._task
        self._task = None
        self._thread = None
        if task is not None and not task.done():
            task.cancel()

    # ------------------------------------------------------------ game-side API

    def remember(self, event_text):
        """Feed a gameplay event into the agent's memory (game thread)."""
        if self.agent:
            self.agent.memory.add(event_text)
            TRACE.log("event", text=event_text)

    def request_tick(self, reason, force=False):
        """Queue a director look. `force` flushes immediately (F5, death).

        Ordinary nudges share the coalesce window with gameplay events.
        """
        if self.agent:
            self.agent.memory.add(f"URGENT: {reason}")
        self.post_batch([{"reason": str(reason), "force": bool(force)}],
                        priority=0 if force else 10)

    def post_batch(self, events, priority=10):
        """Queue events for the next model call. Lower priority runs first."""
        now = time.monotonic()
        with self._q_lock:
            for ev in events or []:
                self._seq += 1
                self._queue.append((int(priority), self._seq, now, ev))
        if not self._busy:
            self.status = "summoned"
        self._nudge.set()

    def note_generation(self, room_idx, beat_idx, state_version):
        with self._lock:
            self._generation = (int(room_idx), int(beat_idx), int(state_version))

    def _gen_snapshot(self):
        with self._lock:
            return self._generation

    def converse(self, text, callback):
        """Out-of-character console chat with the director. Runs on its own
        thread; `callback(reply_text)` fires when the LLM answers. The
        message also enters the agent's memory so the next tick can act."""
        if not self.agent:
            callback("(no story is running)")
            return
        self.agent.memory.add(
            f'CONSOLE: the player spoke to you directly, out of character: "{text}"')

        if runtime.in_browser():
            task = runtime.schedule(self._converse_async(text, callback))
            if task is None:
                callback("(the director cannot answer right now)")
            return

        def work():
            reply = self.client.chat(self._console_messages(text), temperature=0.7,
                                     num_predict=300, tag="console")
            callback((reply or "").strip() or "(silence — the LLM did not answer)")
            self._nudge.set()  # let any instruction reach the story promptly

        threading.Thread(target=work, daemon=True).start()

    def _console_messages(self, text):
        return [
            {"role": "system", "content":
                self.agent.persona + "\n\nThe player has opened a debug console "
                "to talk to YOU, the game master, out of character. Answer in "
                "plain text (no JSON, no tool calls), under 100 words. If they "
                "give an instruction, acknowledge it and carry it into the "
                "story on your next turn."},
            {"role": "user", "content":
                f"RECENT EVENTS:\n{self.agent.memory.render()}\n\n"
                "CURRENT GAME STATE:\n"
                f"{self.snapshot_provider() if self.snapshot_provider else '?'}\n\n"
                f"PLAYER (console): {text}"},
        ]

    async def _converse_async(self, text, callback):
        try:
            startup = getattr(self.client, "startup_error", None)
            blocked = startup() if callable(startup) else None
            if blocked:
                callback("(no live director — " + blocked + ")")
                return
            achat = getattr(self.client, "achat", None)
            if achat is None:
                reply = self.client.chat(self._console_messages(text), temperature=0.7,
                                         num_predict=300, tag="console")
            else:
                reply = await achat(self._console_messages(text), temperature=0.7,
                                    num_predict=300, tag="console")
            callback((reply or "").strip() or "(silence — the LLM did not answer)")
            self._nudge.set()
        except asyncio.CancelledError:
            return

    def drain(self):
        """Game thread: pop all pending tool calls."""
        calls = []
        while True:
            try:
                calls.append(self.out.get_nowait())
            except queue.Empty:
                return calls

    def debug_snapshot(self):
        """Game thread: last turn, for the F3 overlay. Status is live."""
        snap = dict(self.debug)
        snap["status"] = self.status
        return snap

    # ------------------------------------------------------------ worker

    def _run(self, stop):
        while not stop.is_set():
            timeout = self.idle_ambient if self.idle_ambient > 0 else None
            signaled = self._nudge.wait(timeout)
            if stop.is_set():
                return
            if not signaled:
                self._tick([])
                continue
            batch = self._coalesce(stop)
            if stop.is_set():
                return
            self._tick(batch)

    async def _wait_nudge(self, stop, timeout):
        """Poll the nudge without blocking the browser's only thread."""
        start = time.monotonic()
        while not stop.is_set():
            if self._nudge.is_set():
                return True
            if timeout is not None and (time.monotonic() - start) >= timeout:
                return False
            remaining = 0.05
            if timeout is not None:
                remaining = min(0.05, max(0.0, timeout - (time.monotonic() - start)))
            await asyncio.sleep(remaining)
        return False

    async def _run_async(self, stop):
        try:
            while not stop.is_set():
                timeout = self.idle_ambient if self.idle_ambient > 0 else None
                signaled = await self._wait_nudge(stop, timeout)
                if stop.is_set():
                    return
                if not signaled:
                    await self._tick_async([])
                    continue
                batch = await self._coalesce_async(stop)
                if stop.is_set():
                    return
                await self._tick_async(batch)
        except asyncio.CancelledError:
            return

    async def _coalesce_async(self, stop):
        self._nudge.clear()
        held = self._pull()
        if not held:
            return []
        while not stop.is_set():
            priority = min(item[0] for item in held)
            if priority <= 0:
                return [item[3] for item in held]
            oldest = min(item[2] for item in held)
            remain = self.debounce - (time.monotonic() - oldest)
            if remain <= 0:
                return [item[3] for item in held]
            await self._wait_nudge(stop, remain)
            if stop.is_set():
                return [item[3] for item in held]
            self._nudge.clear()
            more = self._pull()
            if more:
                held.extend(more)
                continue
            return [item[3] for item in held]
        return [item[3] for item in held]

    def _pull(self):
        with self._q_lock:
            items = list(self._queue)
            self._queue.clear()
            return items

    def _coalesce(self, stop):
        """Fold a burst into one batch.

        Priority 0 (choice, item use, beat advance, forced tick) flushes
        immediately. Anything else waits out the debounce window so a
        room entry and the line it provoked ride together.
        """
        self._nudge.clear()
        held = self._pull()
        if not held:
            return []
        while not stop.is_set():
            priority = min(item[0] for item in held)
            if priority <= 0:
                return [item[3] for item in held]
            oldest = min(item[2] for item in held)
            remain = self.debounce - (time.monotonic() - oldest)
            if remain <= 0:
                return [item[3] for item in held]
            self._nudge.wait(remain)
            if stop.is_set():
                return [item[3] for item in held]
            self._nudge.clear()
            more = self._pull()
            if more:
                held.extend(more)
                continue
            return [item[3] for item in held]
        return [item[3] for item in held]

    def _observation(self, batch):
        base = ""
        if self.snapshot_provider:
            try:
                base = self.snapshot_provider() or ""
            except Exception:
                base = ""
        lines = []
        for ev in batch or []:
            if hasattr(ev, "to_log_line"):
                lines.append(ev.to_log_line())
            elif isinstance(ev, dict) and ev.get("reason"):
                lines.append(f"URGENT: {ev['reason']}")
            else:
                lines.append(str(ev))
        if not lines:
            return base
        body = "\n".join(f"- {line}" for line in lines)
        return f"{base}\n\nEVENTS THIS TURN:\n{body}"

    def _prepare_tick(self, batch):
        """Return (observation, facts, generation), or None if the tick is done.

        A missing key lands here: red lamp, no request, and the caller does
        not mark the director busy.
        """
        if not (self.agent and self.snapshot_provider):
            return None
        startup = getattr(self.client, "startup_error", None)
        blocked = startup() if callable(startup) else None
        if blocked:
            self.status = "error"
            self._last_tick = time.monotonic()
            self.agent.last_outcome = "error"
            self.agent.last_calls = []
            self._publish_debug(error=blocked)
            if getattr(self, "_startup_logged", None) != blocked:
                print("[director]", blocked)
                self._startup_logged = blocked
            return None
        self._busy = True
        self.status = "thinking"
        self._last_tick = time.monotonic()
        generation = self._gen_snapshot()
        observation = self._observation(batch)
        facts = ""
        if self.facts_provider:
            try:
                facts = self.facts_provider() or ""
            except Exception:
                facts = ""
        return observation, facts, generation

    def _accept_tick(self, calls, generation):
        calls = filter_stale_calls(calls, generation, self._gen_snapshot())
        for c in calls:
            queued = dict(c)
            queued["generation"] = generation
            self.out.put(queued)
            if c["tool"] in ("say", "narrate"):
                who = c["args"].get("speaker", "narrator")
                self.agent.memory.add(f'{who} said: "{c["args"].get("text", "")}"')
            else:
                self.agent.memory.add(f"director did {c['tool']} {c['args']}")
        outcome = getattr(self.agent, "last_outcome", "idle")
        if calls:
            self.status = f"acted ({len(calls)} calls)"
        elif outcome == "error":
            self.status = "error"
            print("[director] tick failed:", self._diag_error() or "no reply")
        elif outcome == "parse_failed":
            self.status = "parse_failed"
            print("[director] reply was not usable tool calls")
        else:
            self.status = "idle"
        self._publish_debug()

    def _fail_tick(self, exc):
        print("[director] tick failed:", exc)
        TRACE.log("director_error", error=str(exc))
        self.status = "error"
        self._publish_debug(error=str(exc))

    def _finish_tick(self):
        self._last_tick = time.monotonic()
        self._busy = False

    def _tick(self, batch=None):
        prepared = self._prepare_tick(batch)
        if prepared is None:
            return
        observation, facts, generation = prepared
        try:
            calls = self.agent.step(observation, facts=facts)
            self._accept_tick(calls, generation)
        except Exception as e:  # never let the director kill the game
            self._fail_tick(e)
        finally:
            self._finish_tick()

    async def _tick_async(self, batch=None):
        prepared = self._prepare_tick(batch)
        if prepared is None:
            return
        observation, facts, generation = prepared
        try:
            calls = await self.agent.astep(observation, facts=facts)
            self._accept_tick(calls, generation)
        except Exception as e:
            self._fail_tick(e)
        finally:
            self._finish_tick()

    def _diag_error(self):
        diag = getattr(self.agent, "last_diag", None) or {}
        return diag.get("error") or getattr(self.client, "last_error", None)

    def _publish_debug(self, error=None):
        agent = self.agent
        diag = getattr(agent, "last_diag", None) or getattr(self.client, "last_diag", None) or {}
        calls = list(getattr(agent, "last_calls", None) or [])
        self.debug = {
            "provider": diag.get("provider") or getattr(self.client, "provider", "") or "",
            "model": diag.get("model") or getattr(self.client, "preferred", "") or "",
            "raw": getattr(agent, "last_raw", "") or diag.get("raw") or "",
            "outcome": getattr(agent, "last_outcome", "") or "",
            "tools": [c.get("tool") for c in calls if isinstance(c, dict)],
            "latency_ms": diag.get("latency_ms"),
            "error": error if error is not None else (diag.get("error") or ""),
        }
