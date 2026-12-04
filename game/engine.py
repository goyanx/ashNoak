"""Point-and-click scene machine. The engine owns the truth.

A click becomes a typed event on the bus. World state, local NPC lines,
and story gates run before the frame ends. The director is told afterwards
and may narrate — it does not get to skip a beat.
"""
import array
import asyncio
import json
import math
import os
import random
import sys

import pygame

from agent import runtime
from agent import webstore
from agent.director import Director, ItemGrace
from agent.llm import make_client
from agent.storyforge import StoryForge
from agent.trace import TRACE
from agent.tts import Speaker

from . import assets as assets_mod
from .actors import Actor, Foe, Item, Player
from .events import (
    BeatAdvanced, ChoicePicked, DialogueNodeReached, EnteredRoom, EventBus,
    FlagSet, FoeKilled, ItemGiven, ItemTaken, ItemUsed, NpcTalked, PlayerDied,
    Searched,
)
from .reactions import match_reaction
from .rooms import FLOOR_TOP, NPC_EXAMINE, Hotspot, Stage
from .settings import CONFIG, FPS, IH, IW, ROOT, SCALE
from .state import WorldState, slug, world_from_save
from .story_rules import (
    beat_text, evaluate, fact_sheet, hud_objective, normalize_story,
    props_for_beat, resolve_item, unmet, advance_decision,
)
from .spritekit import anim_duration, frame_index, impact_time
from .ui import (BAR_H, BottomBar, ChoicePanel, Console, DialogueBox, Fonts,
                 ModelSelect, StorySelect, draw_cursor, wrap)

BEATS = 5
ENEMY_KINDS = ("raider", "wolf", "cultist")
DEFAULT_OBJECTIVES = [
    ("talk", "princess", "Speak with Maren"),
    ("search", 3, "Search this place for answers"),
    ("slay", 3, "Blood has been called. Answer it"),
    ("search", 2, "Dig deeper. Something is missing"),
    ("slay", 4, "They know. They are coming"),
]
HIGH_EVENTS = {
    "ChoicePicked", "ItemUsed", "BeatAdvanced", "PlayerDied", "DialogueNodeReached",
}
STAT_NAMES = ("vigor", "wit", "presence")
SAVE_PATH = os.path.join(ROOT, "saves", "quicksave.json")

KEY_HELP = [
    ("MOUSE", ""),
    ("  left-click", "walk / search / talk / attack / exit"),
    ("  right-click", "examine what's under the cursor"),
    ("  inventory", "arm an item, then click its target"),
    ("KEYS", ""),
    ("  E", "skip the current dialogue line"),
    ("  TAB (hold)", "the story beats so far"),
    ("  ` / ~", "console — talk to the game master"),
    ("  F3", "director debug — raw reply, tools, errors"),
    ("  F5", "force the game master to act now"),
    ("  F6", "save the story (quicksave)"),
    ("  F7", "load the saved story"),
    ("  M", "mute / unmute the voices"),
    ("  ESC", "pause / resume"),
    ("  Q", "abandon the story (while paused)"),
]


def _blit_feet(surf, sprite, x, y, direction="side"):
    """Menu helper: plant a sheet on its pivot."""
    if hasattr(sprite, "frame"):
        img = sprite.frame("idle", 0, direction)
        px, py = sprite.pivot
    else:
        img = sprite.get("idle0", sprite.get("idle"))
        px, py = img.get_width() // 2, img.get_height() - 1
    surf.blit(img, (int(x - px), int(y - py)))


def _mask_key(text):
    text = str(text or "")
    if not text:
        return ""
    if len(text) <= 4:
        return "•" * len(text)
    return ("•" * (len(text) - 4)) + text[-4:]


def _desktop_clipboard():
    try:
        import pygame.scrap
        pygame.scrap.init()
        raw = pygame.scrap.get(pygame.SCRAP_TEXT)
        if not raw:
            return ""
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8", "replace")
        return str(raw).replace("\x00", "")
    except Exception:
        return ""


class _Silent:
    """Stand-in when the mixer cannot load an ogg or build a buffer."""

    def play(self, *args, **kwargs):
        return None


_SFX_SPEC = {
    "slash": (900, 300, 0.09, 0.2, False),
    "hit": (200, 80, 0.12, 0.2, True),
    "die": (400, 60, 0.4, 0.2, True),
    "beat": (520, 1040, 0.25, 0.15, False),
    "pick": (620, 940, 0.12, 0.15, False),
    "step": (160, 140, 0.03, 0.05, True),
    "check": (300, 800, 0.2, 0.12, False),
}


def load_sfx():
    """Prefer packaged .ogg files. pygbag's mixer wants ogg, not raw buffers.

    Desktop falls back to the original synthesized buffers when an ogg
    will not load. A missing mixer yields silent sounds so the game still runs.
    """
    from .settings import ASSETS
    sounds = {}
    try:
        mixer_ok = bool(pygame.mixer.get_init())
    except Exception:
        mixer_ok = False
    for name, spec in _SFX_SPEC.items():
        path = os.path.join(ASSETS, "sounds", name + ".ogg")
        sound = None
        if mixer_ok and os.path.exists(path):
            try:
                sound = pygame.mixer.Sound(path)
            except Exception as exc:
                print("[audio]", name, exc)
        if sound is None and mixer_ok and not runtime.in_browser():
            try:
                f0, f1, dur, vol, noise = spec
                sound = synth(f0, f1, dur, vol=vol, noise=noise)
            except Exception as exc:
                print("[audio] synth", name, exc)
        sounds[name] = sound or _Silent()
    return sounds


def synth(f0, f1, dur, vol=0.2, noise=False, sr=22050):
    n = int(sr * dur)
    buf = array.array("h")
    rng = random.Random(int(f0))
    for i in range(n):
        t = i / sr
        f = f0 + (f1 - f0) * (i / max(1, n))
        v = (rng.random() * 2 - 1) if noise else (1.0 if math.sin(2 * math.pi * f * t) >= 0 else -1.0)
        env = 1 - i / n
        buf.append(int(v * env * vol * 32767))
    return pygame.mixer.Sound(buffer=buf.tobytes())


class Game:
    def __init__(self):
        # The browser pygame build often has no mixer until an audio
        # context exists, and sometimes no mixer at all. Skip it rather
        # than refusing to open the window.
        try:
            if hasattr(pygame, "mixer"):
                pygame.mixer.pre_init(22050, -16, 1, 512)
        except Exception as exc:
            print("[audio] pre_init", exc)
        pygame.init()
        pygame.display.set_caption("Ash & Oath — knight / princess / dragon")
        self.window = pygame.display.set_mode((IW * SCALE, IH * SCALE))
        self.screen = pygame.Surface((IW, IH))
        self.clock = pygame.time.Clock()
        pygame.mouse.set_visible(False)
        pygame.key.set_repeat(320, 45)  # held keys repeat (console typing)
        self.fonts = Fonts()
        self.art = assets_mod.load_all()
        TRACE.start(ROOT, CONFIG.get("trace_log", True))

        self.sfx = load_sfx()

        self.speaker = Speaker(CONFIG)
        self.client = make_client(CONFIG)
        self.forge = StoryForge(self.client, CONFIG)
        self.forge.start()
        self.director = Director(self.client, CONFIG)
        self.item_grace = ItemGrace()
        self.bus = EventBus()
        self.world = WorldState()
        self._director_batch = []
        self._reaction_handled = False
        self.fact_text = ""
        self.dialogue_node = ""
        self.director_hint = ""
        self._advancing = False
        self.bus.subscribe(self._on_world)
        self.bus.subscribe(self._on_reaction)
        self.bus.subscribe(self._on_rules)
        self.bus.subscribe(self._on_director_event)
        self.director.facts_provider = lambda: self.fact_text
        self.strikes = []
        self.blood_hits = []
        self._swing = 0
        self.debug_open = False
        self._seen_director_status = None
        self.select = StorySelect(self.fonts)
        self.models = ModelSelect(self.fonts)
        self.console = Console(self.fonts)
        self.console.log("Director console. Type to speak with the game master; "
                         "/help for commands.", (140, 145, 165))

        self.state = "menu"
        self.paused = False
        self.snapshot_text = "The story has not started."
        self.director.snapshot_provider = lambda: self.snapshot_text
        self.story = None
        self.api_input = ""
        self.key_note = ""
        self._paste_promise = None
        self._key_buttons = {}
        self._key_hit = None
        self._running = True

    # ================================================================ loop

    async def run(self):
        self._running = True
        while self._running:
            # clock.tick(fps) sleeps. That blocks the browser's only thread,
            # so the WASM build measures the frame and yields instead.
            if runtime.in_browser():
                dt = min(0.05, self.clock.tick(0) / 1000.0)
            else:
                dt = min(0.05, self.clock.tick(FPS) / 1000.0)
            await self._service_paste()
            click = rclick = False
            for ev in pygame.event.get():
                if ev.type == pygame.QUIT:
                    self.quit()
                elif ev.type == pygame.KEYDOWN:
                    self.keydown(ev)
                elif ev.type == pygame.MOUSEBUTTONDOWN:
                    if ev.button == 1:
                        click = True
                    elif ev.button == 3:
                        rclick = True
            self.mouse = (pygame.mouse.get_pos()[0] // SCALE,
                          pygame.mouse.get_pos()[1] // SCALE)
            self.console.pump()
            if self.console.open:
                pass  # the console owns input; the world holds its breath
            elif self.state == "play" and not self.paused:
                self.update_play(dt, click, rclick)
            elif click:
                self.menu_click()
            self.draw()
            pygame.transform.scale(self.screen, self.window.get_size(), self.window)
            pygame.display.flip()
            await asyncio.sleep(0)

    def quit(self):
        TRACE.log("session_end")
        self.director.stop()
        self._running = False
        if runtime.in_browser():
            return
        pygame.quit()
        sys.exit(0)

    def keydown(self, ev):
        key = ev.key
        if key == pygame.K_BACKQUOTE or ev.unicode in ("`", "~"):
            self.console.toggle()
            return
        if self.console.open:
            text = self.console.key(ev)
            if text:
                self.console.log("] " + text, (235, 225, 200))
                self.console_command(text)
            return
        if self.state == "key":
            self.key_screen_key(ev)
            return
        if key == pygame.K_m:
            self.speaker.toggle_mute()
        if self.state == "menu":
            if key in (pygame.K_RETURN, pygame.K_SPACE):
                self.state = "select"
            elif key == pygame.K_l:
                self.open_models()
            elif key == pygame.K_k:
                self.open_key_screen()
            elif key in (pygame.K_c, pygame.K_F7):
                self.load_game()
            elif key == pygame.K_ESCAPE:
                self.quit()
        elif self.state == "models":
            if key in (pygame.K_UP, pygame.K_w):
                self.models.move(-1)
            elif key in (pygame.K_DOWN, pygame.K_s):
                self.models.move(1)
            elif key == pygame.K_r:
                self.open_models()
            elif key in (pygame.K_RETURN, pygame.K_SPACE):
                self.choose_model(self.models.selected())
            elif key == pygame.K_ESCAPE:
                self.state = "menu"
        elif self.state == "select":
            if key in (pygame.K_UP, pygame.K_w):
                self.select.index = (self.select.index - 1) % 3
            elif key in (pygame.K_DOWN, pygame.K_s):
                self.select.index = (self.select.index + 1) % 3
            elif key == pygame.K_r:
                self.forge.start()
            elif key in (pygame.K_RETURN, pygame.K_SPACE):
                slot = self.forge.snapshot()[self.select.index]
                if slot["story"]:
                    self.start_story(slot["story"])
            elif key == pygame.K_ESCAPE:
                self.state = "menu"
        elif self.state == "play":
            if key == pygame.K_ESCAPE:
                self.paused = not self.paused
            elif self.paused and key == pygame.K_q:
                self.director.stop()
                self.paused = False
                self.state = "menu"
            elif key == pygame.K_F6:
                self.save_game()
                self.paused = False
            elif key == pygame.K_F7:
                self.load_game()
            elif key == pygame.K_e:
                self.dialogue.skip()
            elif key == pygame.K_F3:
                self.debug_open = not self.debug_open
                state = "on" if self.debug_open else "off"
                self.console.log(f"* F3 — director debug {state}", (140, 145, 165))
            elif key == pygame.K_F5:
                self.director.request_tick("the player demands the story move", force=True)
                self.console.log("* F5 — director tick requested", (140, 145, 165))
        elif self.state == "epilogue":
            if key in (pygame.K_RETURN, pygame.K_SPACE, pygame.K_ESCAPE):
                self.state = "menu"

    def console_command(self, text):
        low = text.lower().strip()
        if low in ("/help", "help", "?"):
            self.console.log("Type anything — it goes to the director LLM, which "
                             "answers here and folds instructions into the story.")
            self.console.log("/events  what the director remembers (its rolling memory)")
            self.console.log("/state   the game-state snapshot it sees every tick")
            self.console.log("/beats   story beats (same as holding TAB)")
            return
        if low == "/events":
            events = self.director.agent.memory.snapshot() if self.director.agent else []
            self.console.log(f"-- director memory ({len(events)} events) --", (216, 168, 50))
            for e in events or ["(nothing yet)"]:
                self.console.log("  " + str(e), (150, 155, 175))
            return
        if low == "/state":
            self.console.log("-- snapshot sent to the LLM each tick --", (216, 168, 50))
            if self.fact_text:
                self.console.log(self.fact_text, (150, 155, 175))
            self.console.log(self.snapshot_text, (150, 155, 175))
            return
        if low == "/beats":
            if self.story is None:
                self.console.log("(no story is running)", (200, 120, 80))
                return
            for i, b in enumerate(self.story["beats"]):
                mark = "DONE" if i < self.beat else ("NOW " if i == self.beat else "... ")
                shown = beat_text(b) if i <= self.beat else "(not yet revealed)"
                self.console.log(f"{mark} {i + 1}. {shown}",
                                 (110, 160, 110) if i < self.beat else (150, 155, 175))
            return
        if self.director.agent is None:
            self.console.log("(no story is running — start one first)", (200, 120, 80))
            return
        self.console.log("(the director considers...)", (140, 145, 165))
        self.director.converse(
            text, lambda reply: self.console.post("DIRECTOR: " + reply, (216, 168, 50)))

    def menu_click(self):
        if self.state == "menu":
            if self._key_hit is not None and self._key_hit.collidepoint(self.mouse):
                self.open_key_screen()
            elif pygame.Rect(0, IH - 24, IW, 24).collidepoint(self.mouse):
                self.open_models()
            else:
                self.state = "select"
        elif self.state == "key":
            for name, rect in self._key_buttons.items():
                if rect.collidepoint(self.mouse):
                    if name == "paste":
                        self._request_paste()
                    elif name == "save":
                        self._commit_api_key()
                    elif name == "clear":
                        self._clear_stored_key()
                    elif name == "back":
                        self.state = "menu"
                    return
        elif self.state == "models":
            chosen = self.models.mouse(self.mouse, True)
            if chosen:
                self.choose_model(chosen)
        elif self.state == "select":
            for i in range(3):
                if pygame.Rect(12, 28 + i * 47, IW - 24, 44).collidepoint(self.mouse):
                    if self.select.index == i:
                        slot = self.forge.snapshot()[i]
                        if slot["story"]:
                            self.start_story(slot["story"])
                    else:
                        self.select.index = i
        elif self.state == "epilogue":
            self.state = "menu"

    # ================================================================ model picker

    def open_models(self):
        """Show the model picker. Ollama queries installed models (a deliberate
        menu pause). OpenRouter uses a short built-in list and does not send
        the API key anywhere but the later chat call."""
        hint = getattr(self.client, "picker_hint", None)
        subtitle, warn = hint() if callable(hint) else (None, False)
        self.models.load(self.client.chat_models(), self.client.resolve_model(),
                         subtitle=subtitle, warn=warn)
        self.state = "models"

    def choose_model(self, name):
        if not name:
            return
        self.client.set_model(name)
        self.persist_model(name)
        self.models.active = name
        self.forge.start()  # re-forge the outlines with the new game master
        self.state = "select"

    def persist_model(self, name):
        """Write the choice back to config.json so it survives a restart.

        The browser package is not a place to rewrite config. The model
        name (never the key) goes to localStorage instead.
        """
        if runtime.in_browser():
            webstore.set_model(name)
            section = getattr(self.client, "config_section", None) or "openrouter"
            CONFIG.setdefault(section, {})["model"] = name
            return
        path = os.path.join(ROOT, "config.json")
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            section = getattr(self.client, "config_section", None) or "ollama"
            data.setdefault(section, {})["model"] = name
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
                f.write("\n")
            CONFIG.setdefault(section, {})["model"] = name
        except (OSError, ValueError) as e:
            print("[config] could not persist model:", e)

    # ================================================================ story setup

    def start_story(self, story, announce=True):
        self.story = normalize_story(story)
        TRACE.log("story_start", story=self.story)
        spr = self.art["sprites"]
        self.stage = Stage(story["theme"], self.art, seed=hash(story["title"]) & 0xFFFF)
        self.player = Player(spr["knight"], 60, FLOOR_TOP + 28)
        self.player.combat = spr.get("knight_combat")
        self.princess = Actor(spr["princess"], 90, FLOOR_TOP + 24)
        self.princess_room = 0
        self.dragon_actor = Actor(spr["dragon"], IW - 90, FLOOR_TOP + 30)
        self.dragon_room = None  # None = away
        self.foes = {}           # room index -> [Foe]
        self.particles = []
        self.embers = []
        self.strikes = []
        self.blood_hits = []
        self._swing = 0
        self.scene = None        # intimacy: kiss, then optional bed_scene
        self.bond = 0
        self.beat = 0
        self.deaths = 0
        self.beat_kills = 0
        self.beat_searches = 0
        self.talked_this_beat = set()
        self.payoff_done = False
        self.payoff_talk_t = None
        self.pending = None      # deferred click action, runs on arrival
        self.selected_item = None
        self.hover_label = ""
        self.dialogue = DialogueBox(self.fonts, self.speaker)
        self.choices = ChoicePanel(self.fonts)
        self.bar = BottomBar(self.fonts, self.art)
        self.objective = None
        self.director_hint = ""
        self.dialogue_node = ""
        self._advancing = False
        self.world = WorldState()
        self._seed_hotspots()
        self.set_default_objective()
        for line in self.story["opening_lines"]:
            self.dialogue.push(line["speaker"], line["text"])
        self.item_grace.cancel()
        self.director.facts_provider = lambda: self.fact_text
        self.director.start(self.story)
        if announce:
            self._emit_room(self.stage.room)
        self._refresh_facts()
        self.state = "play"
        self.paused = False

    # ================================================================ save / load

    def save_game(self):
        if self.state != "play" or self.story is None:
            return
        data = {
            "version": 1,
            "story": self.story,
            "beat": self.beat,
            "objective": self.objective,
            "current": self.stage.current,
            "unlocked": self.stage.unlocked,
            "player": {"x": self.player.x, "y": self.player.y, "hp": self.player.hp,
                       "kills": self.player.kills, "stats": self.player.stats,
                       "inventory": [{"name": i.name, "desc": i.desc, "item_id": i.item_id}
                                     for i in self.player.inventory]},
            "princess": {"hp": self.princess.hp, "room": self.princess_room},
            "dragon_room": self.dragon_room,
            "dragon_villain_pending": getattr(self, "dragon_villain_pending", False),
            "bond": self.bond,
            "deaths": self.deaths,
            "beat_kills": self.beat_kills,
            "beat_searches": self.beat_searches,
            "talked": sorted(self.talked_this_beat),
            "payoff_talked": self.payoff_talk_t is not None,
            "foes": {str(idx): [{"kind": f.kind, "hp": f.hp, "x": f.x, "y": f.y}
                                for f in lst if not f.dead]
                     for idx, lst in self.foes.items()},
            "hotspot_uses": {str(i): [h.uses for h in room.hotspots]
                             for i, room in enumerate(self.stage.rooms)},
            "director_memory": list(self.director.agent.memory.events)
                               if self.director.agent else [],
            "world": self.world.to_dict(),
        }
        try:
            if runtime.in_browser():
                webstore.set_save(json.dumps(data))
            else:
                os.makedirs(os.path.dirname(SAVE_PATH), exist_ok=True)
                with open(SAVE_PATH, "w", encoding="utf-8") as f:
                    json.dump(data, f, indent=1)
            self.dialogue.push("narrator", "Saved. The ink dries.")
            TRACE.log("save", beat=self.beat, room=self.stage.room.name)
        except (OSError, TypeError, ValueError) as e:
            self.dialogue.push("narrator", f"The scribe's hand failed: {e}")

    def _has_save(self):
        if runtime.in_browser():
            return webstore.has_save()
        return os.path.exists(SAVE_PATH)

    def _read_save(self):
        if runtime.in_browser():
            raw = webstore.get_save()
            if not raw:
                raise OSError("no browser save")
            return json.loads(raw)
        with open(SAVE_PATH, encoding="utf-8") as f:
            return json.load(f)

    def load_game(self):
        try:
            data = self._read_save()
        except (OSError, ValueError):
            if self.state == "play":
                self.dialogue.push("narrator", "No saved story to return to.")
            return False
        # start_story rebuilds the stage/actors/director for this outline,
        # then the saved state is laid over the top
        self.start_story(data["story"], announce=False)
        self.dialogue.queue.clear()
        self.dialogue.current = None
        self.beat = int(data["beat"])
        self.objective = data["objective"]
        self.stage.current = int(data["current"])
        self.stage.unlocked = int(data["unlocked"])
        p = data["player"]
        self.player.x, self.player.y = float(p["x"]), float(p["y"])
        self.player.stop()
        self.player.hp = int(p["hp"])
        self.player.kills = int(p["kills"])
        self.player.stats = {k: int(v) for k, v in p["stats"].items()}
        self.player.inventory = [
            Item(i["name"], i.get("desc", ""), i.get("item_id") or "")
            for i in p.get("inventory") or []
        ]
        self.princess.hp = int(data["princess"]["hp"])
        self.princess_room = data["princess"]["room"]
        if self.princess_room == self.stage.current:
            self.princess.x, self.princess.y = self.player.x + 30, self.player.y
            self.princess.stop()
        self.dragon_room = data["dragon_room"]
        self.dragon_villain_pending = bool(data.get("dragon_villain_pending"))
        self.bond = int(data.get("bond", 0))
        self.deaths = int(data.get("deaths", 0))
        self.beat_kills = int(data.get("beat_kills", 0))
        self.beat_searches = int(data.get("beat_searches", 0))
        self.talked_this_beat = set(data.get("talked", []))
        self.payoff_talk_t = pygame.time.get_ticks() if data.get("payoff_talked") else None
        spr = self.art["sprites"]
        self.foes = {}
        for idx, lst in data.get("foes", {}).items():
            self.foes[int(idx)] = [
                self._restore_foe(spr, f) for f in lst]
        for idx, uses in data.get("hotspot_uses", {}).items():
            for h, u in zip(self.stage.rooms[int(idx)].hotspots, uses):
                h.uses = int(u)
        # give the director back its memory of the run so far
        if self.director.agent:
            for event in data.get("director_memory", []):
                self.director.agent.memory.add(event)
            self.director.remember("The player resumed this story from a saved game. "
                                   "Pick up the thread; do not restart the tale.")
        self.world = world_from_save(data)
        self._seed_hotspots()
        for spot_id, spot in self.world.hotspots.items():
            for room in self.stage.rooms:
                for hotspot in room.hotspots:
                    if hotspot.id == spot_id:
                        hotspot.locked = bool(spot.get("locked"))
        self._refresh_facts()
        self.state = "play"
        self.paused = False
        self.dialogue.push("narrator",
                           f"The story takes you back. {self.stage.room.name}.")
        TRACE.log("load", beat=self.beat, room=self.stage.room.name)
        return True

    def _restore_foe(self, spr, f):
        foe = Foe(spr[f["kind"]] if f["kind"] != "dragon" else spr["dragon"],
                  f["kind"], float(f["x"]), float(f["y"]))
        foe.hp = int(f["hp"])
        return foe

    # ================================================================ objectives & beats

    def set_default_objective(self):
        self.beat_kills = 0
        self.beat_searches = 0
        self.talked_this_beat = set()
        self.director_hint = ""
        if self.beat >= BEATS:
            if self.story["dragon_role"] == "villain":
                self.objective = {"kind": "slay_dragon", "value": 1,
                                  "text": "Vexuragh waits in the lair. End it."}
            else:
                self.objective = {"kind": "talk_dragon", "value": 1,
                                  "text": "Face Vexuragh. Hear the truth."}
            return
        spec = self.beat_spec()
        if spec and spec.get("requires"):
            self.objective = {"kind": "story", "value": 0,
                              "text": spec.get("objective") or beat_text(spec)}
            reqs = " ".join(spec["requires"])
            if "killed" in reqs:
                self.ensure_foes(2)
            self._ensure_story_props()
            return
        kind, value, text = DEFAULT_OBJECTIVES[self.beat % len(DEFAULT_OBJECTIVES)]
        self.objective = {"kind": kind, "value": value, "text": text}
        if kind == "slay":
            self.ensure_foes(value)

    def ensure_foes(self, want):
        cur = self.foes.setdefault(self.stage.current, [])
        alive = [f for f in cur if not f.dead]
        for _ in range(min(4, want) - len(alive)):
            self.spawn_foe(random.choice(ENEMY_KINDS))

    def spawn_foe(self, kind):
        spr = self.art["sprites"]
        edge = random.choice((14, IW - 14))
        f = Foe(spr[kind] if kind != "dragon" else spr["dragon"], kind,
                edge, random.randrange(FLOOR_TOP + 8, IH - 20))
        self.foes.setdefault(self.stage.current, []).append(f)
        return f

    def objective_complete(self):
        spec = self.beat_spec() if self.story else None
        if spec and spec.get("requires"):
            return False
        o = self.objective
        if o is None:
            return False
        if o["kind"] == "slay":
            return self.beat_kills >= o["value"]
        if o["kind"] == "search":
            return self.beat_searches >= o["value"]
        if o["kind"] == "talk":
            return str(o["value"]).lower() in self.talked_this_beat
        if o["kind"] == "slay_dragon":
            return any(f.kind == "dragon" and f.dead
                       for fl in self.foes.values() for f in fl)
        if o["kind"] == "talk_dragon":
            # give the Director room to stage the scene after the talk
            return (self.payoff_talk_t is not None
                    and pygame.time.get_ticks() - self.payoff_talk_t > 25000)
        return False  # "story": only advance_beat resolves it

    def complete_beat(self, via_director=False, via_rules=False):
        self.sfx["beat"].play()
        if self.beat < BEATS:
            if via_director:
                via = "director"
            elif via_rules:
                via = "rules"
            else:
                via = "objective"
            text = beat_text(self.story["beats"][self.beat])
            done = self.beat
            self.beat += 1
            self.stage.unlocked = min(len(self.stage.rooms), self.beat + 1)
            self.set_default_objective()
            if self.beat >= BEATS:
                self.enter_payoff()
            else:
                self.dialogue.push("narrator", "The way forward is open.")
            self.bus.emit(BeatAdvanced(done, text, via))
        elif not self.payoff_done:
            self.finish_payoff()

    def enter_payoff(self):
        self.stage.unlocked = len(self.stage.rooms)
        self.world.set_flag("payoff")
        self.dragon_room = len(self.stage.rooms) - 1
        if self.story["dragon_role"] == "villain":
            self.dragon_villain_pending = True
        self.dialogue.push("narrator", "The last door is open. Something old is waiting behind it.")

    def finish_payoff(self):
        self.payoff_done = True
        self.director.remember("The payoff was delivered. The story is over.")
        self.state = "epilogue"
        self.director.stop()
        self.speaker.say("narrator", self.story["payoff"])

    # ================================================================ events

    def beat_spec(self):
        beats = (self.story or {}).get("beats") or []
        if 0 <= self.beat < len(beats) and isinstance(beats[self.beat], dict):
            return beats[self.beat]
        if 0 <= self.beat < len(beats):
            return {"text": beat_text(beats[self.beat]), "requires": [], "on_complete": []}
        return None

    def _reaction_ctx(self):
        return {
            "title": (self.story or {}).get("title", ""),
            "theme": (self.story or {}).get("theme", ""),
            "beat": self.beat,
            "room_idx": self.stage.current if getattr(self, "stage", None) else -1,
        }

    def _emit(self, event):
        self._reaction_handled = False
        self.bus.emit(event)
        return self._reaction_handled

    def _on_world(self, event):
        self.world.apply_event(event)
        if isinstance(event, Searched):
            self.world.set_flag(f"searched_during_beat_{self.beat}")
            if event.hotspot_id:
                self.world.set_flag(f"searched_{event.hotspot_id}")
        elif isinstance(event, FoeKilled):
            self.world.set_flag(f"killed_during_beat_{self.beat}")

    def _on_reaction(self, event):
        if not getattr(self, "dialogue", None) or self.story is None:
            return
        reaction = match_reaction(event, self._reaction_ctx())
        if reaction is None:
            return
        if reaction.node_id and reaction.node_id in self.world.reached_dialogue:
            return
        self._reaction_handled = True
        self._apply_effects(reaction.effects)
        if reaction.line:
            self.dialogue.push(reaction.speaker, reaction.line)
        if reaction.choices:
            self.choices.set(
                reaction.line or "Choose.",
                [c.get("text", "") for c in reaction.choices],
                ids=[c.get("choice_id") for c in reaction.choices],
            )
        if reaction.node_id:
            self.dialogue_node = reaction.node_id
            self.bus.emit(DialogueNodeReached(
                reaction.node_id, reaction.speaker, reaction.npc_id,
            ))

    def _on_rules(self, event):
        if self._advancing or isinstance(event, BeatAdvanced):
            return
        if self.story is None or self.beat >= BEATS:
            return
        spec = self.beat_spec()
        if not spec or not spec.get("requires"):
            return
        if not evaluate(event, self.world, spec):
            return
        self._advancing = True
        try:
            self._apply_effects(spec.get("on_complete") or [])
            self.complete_beat(via_rules=True)
        finally:
            self._advancing = False

    def _on_director_event(self, event):
        self._director_batch.append(event)
        if self.bus.depth != 1:
            return
        batch = self._director_batch
        self._director_batch = []
        high = any(
            type(ev).__name__ in HIGH_EVENTS or (
                isinstance(ev, FoeKilled) and ev.kind == "dragon")
            for ev in batch
        )
        for ev in batch:
            if hasattr(ev, "to_log_line"):
                self.director.remember(ev.to_log_line())
        self.director.post_batch(batch, 0 if high else 10)
        self._note_gen()
        self._refresh_facts()

    def _apply_effects(self, effects):
        for effect in effects or []:
            effect = str(effect)
            if effect == "unlock_room":
                self.stage.unlocked = min(
                    len(self.stage.rooms), max(self.stage.unlocked, self.beat + 2))
            elif effect == "dragon_here":
                self.dragon_room = self.stage.current
                self.dragon_actor.x = min(IW - 40, self.player.x + 46)
                self.dragon_actor.y = self.player.y
                self.dragon_actor.stop()
            elif effect == "princess_here":
                self.princess_room = self.stage.current
            elif effect.startswith("set_flag:"):
                name = effect.split(":", 1)[1]
                if name and name not in self.world.flags:
                    self.bus.emit(FlagSet(name))
            elif effect.startswith("give_item:"):
                self._grant_catalog(effect.split(":", 1)[1])
            elif effect.startswith("spawn:"):
                kind = effect.split(":", 1)[1]
                if kind in ENEMY_KINDS or kind == "dragon":
                    self.spawn_foe(kind)

    def _grant_catalog(self, item_id):
        for it in (self.story or {}).get("items") or []:
            if it.get("id") == item_id:
                return self._grant_item(it["id"], it["name"], it.get("desc") or "")
        return self._grant_item(item_id, item_id.replace("_", " ").title(), "")

    def _grant_item(self, item_id, name, desc):
        item_id = slug(item_id)
        name = str(name or item_id)[:24]
        if not name:
            return False
        if self.player.has_item(name) or self.player.has_item(item_id):
            return False
        if len(self.player.inventory) >= 8:
            return False
        self.player.inventory.append(Item(name, str(desc or "")[:90], item_id))
        self.bus.emit(ItemGiven(item_id, name, str(desc or "")[:90]))
        self.dialogue.push("narrator", f"Taken: {name}.")
        self.sfx["pick"].play()
        return True

    def _director_advance(self):
        spec = self.beat_spec()
        if self.beat >= BEATS:
            self.complete_beat(via_director=True)
            return
        if spec and spec.get("requires"):
            allowed, missing = advance_decision(self.world, spec)
            if not allowed:
                note = "Still needed: " + ", ".join(missing)
                self.dialogue.push("narrator", note[:180])
                self.director.remember(f"advance_beat refused. {note}")
                self.console.log("* advance_beat refused", (180, 140, 80))
                return
            self._apply_effects(spec.get("on_complete") or [])
        self.complete_beat(via_director=True)

    def _set_objective(self, args):
        kind = args.get("kind")
        if kind not in ("slay", "search", "talk", "story") or self.beat >= BEATS:
            self.director.remember(f"set_objective ignored: kind {kind}.")
            return
        spec = self.beat_spec()
        hint = str(args.get("text") or "").strip()[:80]
        if spec and spec.get("requires"):
            if hint:
                self.director_hint = hint
                self.director.remember(
                    f"Director hint: {hint}. The beat still gates on "
                    + ", ".join(spec["requires"]) + ".")
            return
        value = args.get("value", 3)
        if kind in ("slay", "search"):
            try:
                value = max(1, min(8, int(float(value or 3))))
            except (TypeError, ValueError):
                value = 3
        self.objective = {"kind": kind, "value": value, "text": hint or "New purpose"}
        self.beat_kills = self.beat_searches = 0
        self.talked_this_beat = set()
        if kind == "slay":
            self.ensure_foes(value)

    def _stale_call(self, call):
        gen = call.get("generation")
        if not gen or not getattr(self, "stage", None):
            return False
        from agent.director import STALE_ROOM_TOOLS
        try:
            room, beat = int(gen[0]), int(gen[1])
        except (TypeError, ValueError, IndexError):
            return False
        if (room, beat) == (self.stage.current, self.beat):
            return False
        return call.get("tool") in STALE_ROOM_TOOLS

    def _seed_hotspots(self):
        if not getattr(self, "stage", None):
            return
        for room in self.stage.rooms:
            for spot in room.hotspots:
                if not spot.id:
                    spot.id = f"r{room.index}_{spot.kind}"
                self.world.note_hotspot(spot.id, spot.kind, room.index, locked=spot.locked)

    def _ensure_story_props(self):
        title = (self.story or {}).get("title", "")
        for room_index, kind in props_for_beat(title, self.beat):
            self._ensure_hotspot(room_index, kind)

    def _ensure_hotspot(self, room_index, kind):
        if not (0 <= room_index < len(self.stage.rooms)):
            return None
        room = self.stage.rooms[room_index]
        for spot in room.hotspots:
            if spot.kind == kind:
                if not spot.id:
                    spot.id = f"r{room_index}_{kind}"
                self.world.note_hotspot(spot.id, kind, room_index, locked=spot.locked)
                return spot
        img = self.art["sprites"]["props"][kind]
        spot = Hotspot(kind, img, 200, 140)
        spot.id = f"r{room_index}_{kind}"
        room.hotspots.append(spot)
        self.world.note_hotspot(spot.id, kind, room_index, locked=False)
        return spot

    def _emit_room(self, room):
        props = tuple(h.kind for h in room.hotspots)
        self._emit(EnteredRoom(room.index, room.name, room.style, props))
        spec = self.beat_spec()
        reqs = " ".join((spec or {}).get("requires") or [])
        if "killed" in reqs or "cultist" in reqs:
            alive = [f for f in self.foes.get(room.index, []) if not f.dead]
            if not alive:
                kind = "cultist" if "cultist" in reqs else "raider"
                self.spawn_foe(kind)

    def _note_gen(self):
        if not getattr(self, "stage", None) or not getattr(self, "world", None):
            return
        self.director.note_generation(self.stage.current, self.beat, self.world.state_version)

    def _refresh_facts(self):
        if not getattr(self, "world", None) or not self.story:
            self.fact_text = ""
            return
        self.fact_text = fact_sheet(self.world, self.story, self.beat)

    def hud_text(self):
        spec = self.beat_spec()
        if spec and spec.get("requires") and self.beat < BEATS:
            line = hud_objective(spec, self.world)
            if self.director_hint and "—" not in line:
                line = f"{line} — {self.director_hint}"
            return line[:78]
        if self.objective:
            return self.objective.get("text") or ""
        return ""

    # ================================================================ director dispatch

    def dispatch(self, call):
        tool, a = call["tool"], call["args"]
        if self._stale_call(call):
            self.console.log(f"* dropped stale {tool}", (140, 120, 90))
            TRACE.log("stale_dispatch", tool=tool, args=a)
            return
        # Any real call is an answer to a pending item use.
        self.item_grace.cancel()
        if tool in ("say", "narrate"):
            gist = f'{a.get("speaker", "narrator")}: {str(a.get("text", ""))[:90]}'
        else:
            gist = " ".join(f"{k}={v}" for k, v in a.items())[:90]
        self.console.log(f"* {tool} {gist}", (110, 120, 150))
        TRACE.log("dispatch", tool=tool, args=a, beat=self.beat,
                  room=self.stage.room.name)
        try:
            if tool == "say":
                text = str(a.get("text", "")).strip()
                if text:
                    self.dialogue.push(str(a.get("speaker", "narrator")).lower()[:16],
                                       text[:600])
            elif tool == "narrate":
                text = str(a.get("text", "")).strip()
                if text:
                    self.dialogue.push("narrator", text[:600])
            elif tool == "offer_choices":
                opts = a.get("options", [])
                if isinstance(opts, str):
                    opts = [o.strip() for o in opts.split("|") if o.strip()]
                if opts:
                    self.choices.set(str(a.get("prompt", ""))[:120], opts)
            elif tool == "give_item":
                granted = resolve_item(self.story, a)
                if not granted:
                    self.director.remember("give_item refused: empty name.")
                    return
                self._grant_item(granted["id"], granted["name"], granted["desc"])
            elif tool == "take_item":
                name = str(a.get("name") or a.get("id") or "")
                removed = None
                for item in list(self.player.inventory):
                    if item.name.lower() == name.lower() or item.item_id == slug(name):
                        removed = item
                        break
                if removed and self.player.remove_item(removed.item_id):
                    self.selected_item = None
                    self.bus.emit(ItemTaken(removed.item_id, removed.name))
            elif tool == "skill_check":
                self.do_skill_check(a)
            elif tool == "set_objective":
                self._set_objective(a)
            elif tool == "advance_beat":
                self._director_advance()
            elif tool == "spawn_encounter":
                kind = a.get("kind") if a.get("kind") in ENEMY_KINDS else "raider"
                for _ in range(max(1, min(4, int(float(a.get("count", 2)))))):
                    self.spawn_foe(kind)
                self.dialogue.push("narrator", "Steel out. You are not alone.")
            elif tool == "kiss":
                self.start_intimacy(a, kiss_only=True)
            elif tool == "intimate_scene":
                self.start_intimacy(a)
            elif tool == "move_actor":
                who, place = a.get("who"), a.get("place", "here")
                if who == "princess":
                    self.princess_room = self.stage.current if place == "here" else None
                    if place == "here":
                        self.princess.x, self.princess.y = self.player.x + 40, self.player.y
                elif who == "dragon":
                    self.dragon_room = self.stage.current if place == "here" else None
            elif tool in ("harm", "heal"):
                target = self.player if a.get("target") != "princess" else self.princess
                amount = max(1, min(5, int(float(a.get("amount", 2)))))
                if tool == "heal":
                    target.hp = min(target.max_hp, target.hp + amount)
                else:
                    target.hp = max(1, target.hp - amount)
                    target.hurt_t = 0.8
                    self.blood_burst(target.x, target.y - 10, 6)
        except (ValueError, TypeError) as e:
            print("[dispatch] bad args for", tool, a, e)
            TRACE.log("dispatch_error", tool=tool, args=a, error=str(e))

    def start_intimacy(self, a, kiss_only=False):
        alive = [f for f in self.foes.get(self.stage.current, []) if not f.dead]
        if alive or self.scene:
            self.director.remember("intimate_scene refused: blades are out or a scene is playing.")
            return
        partner = str(a.get("partner", "princess")).strip()[:16] or "princess"
        if partner.lower() in ("princess", "maren"):
            partner = "princess"
            self.princess_room = self.stage.current
        kiss = self.art["sprites"].get("kiss")
        bed = self.art["sprites"].get("bed_scene")
        if kiss is not None and hasattr(kiss, "has") and kiss.has("play"):
            kiss_len = anim_duration(kiss.spec("play"))
            bed_len = 0.0
            if not kiss_only and bed is not None and bed.has("play"):
                bed_len = anim_duration(bed.spec("play"))
            self.scene = {
                "t": 0.0, "dur": kiss_len + bed_len, "partner": partner,
                "kiss_only": kiss_only or bed_len <= 0, "legacy": False,
                "kiss_len": kiss_len, "bed_len": bed_len, "act": "kiss", "showing": "kiss",
            }
        else:
            self.scene = {
                "t": 0.0, "dur": 11.0, "partner": partner,
                "kiss_only": True, "legacy": True,
                "kiss_len": 11.0, "bed_len": 0.0, "act": "kiss", "showing": "embrace",
            }
        self.choices.open = False
        self.pending = None
        self.player.stop()
        self.princess.stop()
        text = str(a.get("text", ""))[:600]
        if text:
            self.dialogue.push("narrator", text)

    def end_intimacy(self):
        scene, self.scene = self.scene, None
        self.bond += 1
        self.player.hp = min(self.player.max_hp, self.player.hp + 2)
        self.princess.hp = min(self.princess.max_hp, self.princess.hp + 2)
        self.embers.clear()
        who = "Maren" if scene["partner"] == "princess" else scene["partner"]
        npc = self.world._npc("princess" if scene["partner"] == "princess" else slug(who))
        npc["bond"] = self.bond
        npc["mood"] = "close"
        self.world.touch()
        if scene.get("kiss_only"):
            self.director.remember(
                f"Kael and {who} kissed in {self.stage.room.name} (bond is now "
                f"{self.bond}). Let what follows carry the weight of it.")
        else:
            self.director.remember(
                f"Kael and {who} were alone together in {self.stage.room.name}; the "
                f"moment faded to black (bond is now {self.bond}). Let the morning "
                "after carry consequences or tenderness.")
        self.dialogue.push("narrator", "After, the quiet is a different kind of quiet.")

    def update_intimacy(self, dt):
        self.scene["t"] += dt
        if random.random() < 0.3:
            self.embers.append([self.player.x + random.uniform(-24, 24),
                                self.player.y - random.uniform(0, 20),
                                random.uniform(8, 22), random.uniform(1.2, 2.6)])
        for e in self.embers:
            e[1] -= e[2] * dt
            e[3] -= dt
        self.embers = [e for e in self.embers if e[3] > 0]
        if not self.scene.get("legacy") and not self.scene.get("kiss_only"):
            self.scene["act"] = "bed" if self.scene["t"] >= self.scene["kiss_len"] else "kiss"
        self.dialogue.update(dt)
        self.drain_director()
        if self.scene["t"] >= self.scene["dur"] and not self.dialogue.queue:
            self.end_intimacy()

    def do_skill_check(self, a):
        stat = a.get("stat") if a.get("stat") in STAT_NAMES else "vigor"
        try:
            dc = max(2, min(9, int(float(a.get("difficulty", 5)))))
        except (ValueError, TypeError):
            dc = 5
        reason = str(a.get("reason", "the attempt"))[:80]
        roll = self.player.stats[stat] + random.randint(1, 6)
        ok = roll >= dc + 3
        self.sfx["check"].play()
        self.dialogue.push("narrator",
                           f"[{stat.upper()} {roll} vs {dc + 3}] " +
                           (f"Kael's {stat} holds." if ok else f"Kael's {stat} betrays him."))
        if not ok and stat == "vigor":
            self.player.hurt(1)
            self.blood_burst(self.player.x, self.player.y - 12, 5)
        self.director.remember(
            f"SKILL CHECK {'SUCCEEDED' if ok else 'FAILED'}: {stat} vs {reason}. "
            "Continue the story from that result.")
        self.director.request_tick("a skill check resolved", force=True)

    # ================================================================ play update

    def update_play(self, dt, click, rclick):
        # Answers that arrived since the last frame cancel the item-use
        # fallback before its timer can speak over them.
        self.drain_director()
        self._note_director_status()
        self._sync_talk()
        fallback = self.item_grace.tick(dt)
        if fallback and getattr(self, "dialogue", None):
            self.dialogue.push("narrator", fallback)
        # an intimate scene owns the screen until it resolves
        if self.scene:
            self.update_intimacy(dt)
            return
        # choice panel eats input and pauses the world
        if self.choices.open:
            picked = self.choices.mouse(self.mouse, click)
            if picked:
                self.dialogue.push("knight", picked)
                choice_id = self.choices.last_id or slug(picked)
                self._emit(ChoicePicked(choice_id, picked, self.dialogue_node or ""))
            self.dialogue.update(dt)
            self.drain_director()
            return

        self.hover_label, hover_target = self.resolve_hover()
        if click:
            self.handle_click(hover_target)
        if rclick:
            self.handle_examine(hover_target)

        self.player.update(dt)
        self._resolve_strikes(dt)
        self._advance_blood_hits(dt)
        if self.pending and not self.player.moving:
            act = self.pending
            self.pending = None
            self.execute(act)

        # companions
        if self.princess_room == self.stage.current:
            if random.random() < 0.004:
                self.princess.set_target(self.player.x + random.randrange(-60, 60),
                                         self.player.y + random.randrange(-10, 10))
            self.princess.update(dt)

        # combat
        room_foes = [f for f in self.foes.get(self.stage.current, []) if not f.dead]
        for f in room_foes:
            if f.think(dt, self.player):
                if self.player.hurt(f.dmg):
                    self.sfx["hit"].play()
                    self.blood_burst(self.player.x, self.player.y - 12, 7)
            f.update(dt)
        if self.player.hp <= 0:
            self.player_died()

        self.update_particles(dt)
        self.dialogue.update(dt)

        if self.objective_complete():
            self.complete_beat()
        self.drain_director()
        self.update_snapshot(room_foes)

    def _sync_talk(self):
        """The body on screen gestures while its line is up."""
        speaker = ""
        if getattr(self, "dialogue", None) and self.dialogue.current:
            speaker = self.dialogue.current[0]
        if getattr(self, "player", None):
            self.player.talking = speaker == "knight"
        if getattr(self, "princess", None):
            self.princess.talking = speaker == "princess"
        if getattr(self, "dragon_actor", None):
            self.dragon_actor.talking = speaker == "dragon"

    def drain_director(self):
        for call in self.director.drain():
            self.dispatch(call)

    def _note_director_status(self):
        """Log a bad turn once, so a green lamp is not the only signal."""
        status = self.director.status
        if status == self._seen_director_status:
            return
        self._seen_director_status = status
        if status == "parse_failed":
            self.console.log("* game master reply could not be read — F3 for the raw text",
                             (210, 80, 170))
        elif status == "error":
            err = (self.director.debug or {}).get("error") or "no reply"
            self.console.log(f"* game master error: {err}", (200, 70, 60))

    # ------------------------------------------------------------ mouse

    def resolve_hover(self):
        """Returns (label, target descriptor) for whatever is under the cursor."""
        m = self.mouse
        slot = self.bar.slot_at(m)
        if slot is not None:
            if slot < len(self.player.inventory):
                it = self.player.inventory[slot]
                return f"{it.name}: {it.desc}"[:44], ("slot", slot)
            return "", ("slot", slot)
        if m[1] >= IH - BAR_H:
            return "", None
        for f in self.foes.get(self.stage.current, []):
            if not f.dead and f.rect.collidepoint(m):
                return ("Vexuragh" if f.kind == "dragon" else f.kind), ("foe", f)
        if self.dragon_room == self.stage.current and self.dragon_actor.rect.collidepoint(m) \
                and not any(f.kind == "dragon" for f in self.foes.get(self.stage.current, [])):
            return "Vexuragh", ("npc", "dragon")
        if self.princess_room == self.stage.current and self.princess.rect.collidepoint(m):
            return "Maren", ("npc", "princess")
        h = self.stage.room.hotspot_at(m)
        if h:
            return h.kind, ("hotspot", h)
        for d in (-1, 1):
            if self.stage.exit_zone(d).collidepoint(m):
                ok, nxt = self.stage.can_go(d)
                if nxt is None:
                    return "", None
                name = self.stage.rooms[nxt].name if ok else "the way is shut"
                return name, ("exit", d)
        return "", ("walk", m)

    def handle_click(self, target):
        if target is None:
            return
        kind = target[0]
        if kind == "slot":
            i = target[1]
            if i < len(self.player.inventory):
                self.selected_item = None if self.selected_item == i else i
            return
        if kind == "walk":
            self.selected_item = None if self.selected_item is None else self.selected_item
            self.player.set_target(*target[1])
            self.pending = None
            return
        # walk toward the thing, act on arrival
        if kind == "foe":
            f = target[1]
            self.player.set_target(f.x - 14 * (1 if f.x > self.player.x else -1), f.y)
        elif kind == "hotspot":
            h = target[1]
            self.player.set_target(h.x + h.image.get_width() // 2 + 6,
                                   min(max(h.y, FLOOR_TOP + 4), IH - 12))
        elif kind == "npc":
            a = self.dragon_actor if target[1] == "dragon" else self.princess
            self.player.set_target(a.x - 20 * (1 if a.x > self.player.x else -1), a.y)
        elif kind == "exit":
            z = self.stage.exit_zone(target[1])
            self.player.set_target(z.centerx, self.player.y)
        self.pending = target

    def handle_examine(self, target):
        if not target:
            return
        kind = target[0]
        if kind == "hotspot":
            h = target[1]
            self.dialogue.push("narrator", h.examine_line())
            self.director.remember(f"Kael examined the {h.kind} in {self.stage.room.name}.")
        elif kind == "npc":
            self.dialogue.push("narrator", NPC_EXAMINE[target[1]])
        elif kind == "foe":
            f = target[1]
            self.dialogue.push("narrator", f"A {f.kind}. It means to kill you.")

    # ------------------------------------------------------------ arrival actions

    def execute(self, target):
        kind = target[0]
        room = self.stage.room
        if kind == "hotspot":
            h = target[1]
            h.uses += 1
            if self.selected_item is not None and self.selected_item < len(self.player.inventory):
                item = self.player.inventory[self.selected_item]
                self.selected_item = None
                self.dialogue.push("narrator", f"You try the {item.name} on the {h.kind}...")
                self.item_grace.cancel()
                handled = self._emit(ItemUsed(
                    item.item_id, item.name, h.id or h.kind, h.kind, room.index))
                if not handled:
                    self.item_grace.arm(item.name, h.kind)
            else:
                self.beat_searches += 1
                self.dialogue.push("narrator", h.examine_line())
                self._emit(Searched(
                    h.id or f"r{room.index}_{h.kind}", h.kind, room.index, room.name, h.uses))
        elif kind == "npc":
            who = target[1]
            self.talked_this_beat.add(who)
            if who == "dragon" and self.beat >= BEATS and self.payoff_talk_t is None:
                self.payoff_talk_t = pygame.time.get_ticks()
            pretty = "Maren" if who == "princess" else "Vexuragh"
            handled = self._emit(NpcTalked(who, pretty, room.index, room.name))
            if not handled:
                self.dialogue.push("narrator", f"{pretty} turns to you.")
        elif kind == "foe":
            f = target[1]
            if not f.dead and self.player.dist_to(f) < f.reach + 10:
                self.attack(f)
        elif kind == "exit":
            self.try_exit(target[1])

    def attack(self, f):
        # A swing already in the air finishes before the next one starts,
        # otherwise the impact frame never arrives.
        if self.player.attack_t > 0.02:
            self.pending = ("foe", f)
            return
        kind = None
        combat = getattr(self.player, "combat", None)
        if combat is not None and combat.has("slash") and combat.has("stab"):
            kind = "stab" if self._swing % 2 else "slash"
            self._swing += 1
        self.player.begin_attack(kind)
        self.player.facing = 1 if f.x > self.player.x else -1
        self.player.direction = "side"
        self.sfx["slash"].play()
        dmg = 2 + (1 if random.random() < self.player.stats["vigor"] * 0.06 else 0)
        delay = 0.0
        if kind and combat is not None:
            delay = impact_time(combat.spec(kind))
        self.strikes.append({
            "foe": f, "left": delay, "kind": kind or "slash",
            "facing": self.player.facing, "dmg": dmg,
        })
        if not f.dead:
            self.pending = ("foe", f)

    def _resolve_strikes(self, dt):
        keep = []
        for hit in self.strikes:
            hit["left"] -= dt
            if hit["left"] > 0:
                keep.append(hit)
            else:
                self._land_strike(hit)
        self.strikes = keep

    def _land_strike(self, hit):
        f = hit["foe"]
        if f.dead:
            return
        self.sfx["hit"].play()
        self.blood_burst(f.x, f.y - 10, 9)
        self._spawn_blood_hit(f, hit["kind"], hit["facing"])
        if f.hurt(hit["dmg"]):
            if f.dead:
                self.sfx["die"].play()
                self.blood_pool(f.x, f.y, big=(f.kind == "dragon"))
                self.player.kills += 1
                self.beat_kills += 1
                label = "Vexuragh" if f.kind == "dragon" else f"a {f.kind}"
                self._emit(FoeKilled(f.kind, self.stage.current, label))
                if self.pending == ("foe", f):
                    self.pending = None

    def _spawn_blood_hit(self, foe, kind, facing):
        sheet = self.art["sprites"].get("blood_hit")
        if sheet is None or not hasattr(sheet, "has"):
            return
        anim = kind if sheet.has(kind) else ("slash" if sheet.has("slash") else None)
        if not anim:
            return
        self.blood_hits.append({
            "t": 0.0,
            "dur": anim_duration(sheet.spec(anim)),
            "kind": anim,
            "x": foe.x,
            "y": foe.y - 18,
            "flip": facing < 0,
        })

    def _advance_blood_hits(self, dt):
        for hit in self.blood_hits:
            hit["t"] += dt
        self.blood_hits = [h for h in self.blood_hits if h["t"] < h["dur"]]

    def _draw_blood_hits(self, s):
        sheet = self.art["sprites"].get("blood_hit")
        if sheet is None:
            return
        for hit in self.blood_hits:
            spec = sheet.spec(hit["kind"])
            idx = frame_index(hit["t"], spec["frames"], spec["fps"],
                              spec.get("durations"), loop=False)
            img = sheet.frame(hit["kind"], idx, "side")
            px, py = sheet.pivot
            if hit["flip"] and sheet.flip_side:
                img = pygame.transform.flip(img, True, False)
                px = img.get_width() - px
            s.blit(img, (int(hit["x"] - px), int(hit["y"] - py)))

    def try_exit(self, direction):
        ok, nxt = self.stage.can_go(direction)
        if nxt is None:
            return
        if not ok:
            self.dialogue.push("narrator", "The way is shut. This story is not done with this place.")
            self.director.remember("Kael tried to leave for a locked area; the beat is not resolved.")
            return
        alive = [f for f in self.foes.get(self.stage.current, []) if not f.dead]
        if alive:
            self.director.remember(f"Kael FLED a fight, leaving {len(alive)} foes behind.")
        self.stage.current = nxt
        room = self.stage.room
        self.player.x = 20 if direction > 0 else IW - 20
        self.player.y = FLOOR_TOP + 26
        self.player.stop()
        self.pending = None
        if self.princess_room is not None:
            self.princess_room = nxt  # she keeps pace between rooms
            self.princess.x = self.player.x + (24 if direction > 0 else -24)
            self.princess.y = self.player.y + 4
            self.princess.stop()
        # dragon boss materializes on first entry to the lair
        if self.beat >= BEATS and nxt == len(self.stage.rooms) - 1 \
                and self.story["dragon_role"] == "villain" \
                and getattr(self, "dragon_villain_pending", False):
            self.dragon_villain_pending = False
            self.dragon_room = None
            f = self.spawn_foe("dragon")
            f.x, f.y = IW - 60, FLOOR_TOP + 34
        self._emit_room(room)

    def player_died(self):
        died_in = self.stage.current
        self.deaths += 1
        self.sfx["die"].play()
        self.blood_pool(self.player.x, self.player.y)
        self.player.hp = self.player.max_hp
        self.player.hurt_t = 2.0
        self.player.dead = False
        self.foes[self.stage.current] = []  # the field is cleared, the cost is remembered
        if self.stage.current > 0:
            self.stage.current -= 1
            self.player.x, self.player.y = IW - 30, FLOOR_TOP + 26
        self.player.stop()
        self.pending = None
        self._emit(PlayerDied(self.deaths, died_in))
        if self.stage.current != died_in:
            self._emit_room(self.stage.room)

    # ------------------------------------------------------------ gore

    def blood_burst(self, x, y, n):
        for _ in range(n):
            self.particles.append([x, y, random.uniform(-40, 40), random.uniform(-70, -10),
                                   random.uniform(0.4, 0.9)])

    def blood_pool(self, x, y, big=False):
        w, h = (30, 10) if big else (18, 6)
        blood = self.stage.room.blood
        pygame.draw.ellipse(blood, (110, 16, 20, 230),
                            (int(x) - w // 2, int(y) - h // 2, w, h))
        for _ in range(24 if big else 12):  # spatter
            blood.set_at(
                (max(0, min(IW - 1, int(x) + random.randrange(-w, w + 1))),
                 max(0, min(IH - 1, int(y) + random.randrange(-h, h + 1)))),
                (90, 12, 16, 220))
        for _ in range(3):  # drag streaks
            sx = int(x) + random.randrange(-w // 2, w // 2)
            pygame.draw.line(blood, (100, 14, 18, 210), (sx, int(y)),
                             (sx + random.randrange(-10, 11), int(y) + random.randrange(2, 6)))
        if big:  # what the dragon leaves of you, or you of it
            for _ in range(6):
                blood.set_at(
                    (max(0, min(IW - 1, int(x) + random.randrange(-w, w + 1))),
                     max(0, min(IH - 1, int(y) + random.randrange(-h, h + 1)))),
                    (226, 222, 204, 230))

    def update_particles(self, dt):
        for p in self.particles:
            p[0] += p[2] * dt
            p[1] += p[3] * dt
            p[3] += 260 * dt
            p[4] -= dt
            if p[4] <= 0 or p[1] > IH - 10:
                if p[1] > FLOOR_TOP:
                    self.stage.room.blood.set_at(
                        (max(0, min(IW - 1, int(p[0]))), max(0, min(IH - 1, int(p[1])))),
                        (120, 18, 22, 220))
        self.particles = [p for p in self.particles if p[4] > 0 and p[1] <= IH - 10]

    # ------------------------------------------------------------ snapshot

    def update_snapshot(self, room_foes):
        o = self.objective or {}
        room = self.stage.room
        if self.beat < BEATS:
            beat_txt = beat_text(self.story["beats"][self.beat])
            beat_lab = f"{self.beat + 1}/{BEATS}"
        else:
            beat_txt = "PAYOFF PHASE: " + self.story["payoff"]
            beat_lab = "payoff"
        spec = self.beat_spec()
        if spec and spec.get("requires") and self.beat < BEATS:
            missing = unmet(self.world, spec)
            prog = ", ".join(missing) if missing else "ready"
            obj_text = spec.get("objective") or beat_text(spec)
        else:
            prog = {"slay": f"{self.beat_kills}/{o.get('value')}",
                    "search": f"{self.beat_searches}/{o.get('value')}",
                    "talk": f"spoken to: {', '.join(self.talked_this_beat) or 'no one'}",
                    }.get(o.get("kind"), "-")
            obj_text = o.get("text")
        cast = []
        if self.princess_room == self.stage.current:
            cast.append("Maren")
        if self.dragon_room == self.stage.current or any(f.kind == "dragon" for f in room_foes):
            cast.append("Vexuragh")
        inv = ", ".join(i.name for i in self.player.inventory) or "empty"
        self.snapshot_text = (
            f"Beat {beat_lab}: {beat_txt}\n"
            f"Objective: {o.get('kind')} ({obj_text}), progress {prog}\n"
            f"Location: {room.name} ({room.style}), props: "
            f"{', '.join(h.kind for h in room.hotspots)}\n"
            f"Present: {', '.join(cast) or 'Kael alone'}. Foes here: "
            f"{', '.join(f.kind for f in room_foes) or 'none'}\n"
            f"Kael: HP {self.player.hp}/{self.player.max_hp}, deaths {self.deaths}, "
            f"kills {self.player.kills}, stats VIG {self.player.stats['vigor']} "
            f"WIT {self.player.stats['wit']} PRE {self.player.stats['presence']}\n"
            f"Inventory: {inv}\n"
            f"Bond with Maren: {self.bond}\n"
            f"Rooms unlocked: {self.stage.unlocked}/{len(self.stage.rooms)}")
        self._refresh_facts()
        self._note_gen()

    # ================================================================ openrouter key

    def open_key_screen(self):
        if getattr(self.client, "provider", "") != "openrouter":
            return
        getter = getattr(self.client, "api_key", None)
        current = getter() if callable(getter) else ""
        self.api_input = webstore.clean_api_key(current)
        self.key_note = ""
        self.state = "key"

    def key_screen_key(self, ev):
        key = ev.key
        mods = pygame.key.get_mods()
        if key == pygame.K_ESCAPE:
            self.state = "menu"
            return
        if key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            self._commit_api_key()
            return
        if key == pygame.K_DELETE or (key == pygame.K_BACKSPACE and mods & pygame.KMOD_CTRL):
            self._clear_stored_key()
            return
        if key == pygame.K_BACKSPACE:
            self.api_input = self.api_input[:-1]
            return
        if key == pygame.K_v and (mods & (pygame.KMOD_CTRL | pygame.KMOD_META)):
            self._request_paste()
            return
        chunk = ev.unicode or ""
        if chunk and (len(chunk) > 1 or (chunk.isprintable() and not chunk.isspace())):
            self.api_input = webstore.clean_api_key(self.api_input + chunk)

    def _request_paste(self):
        """Start a clipboard read during the click or key, which is the user gesture."""
        if runtime.in_browser():
            try:
                import platform
                self._paste_promise = platform.window.navigator.clipboard.readText()
            except Exception:
                self._paste_promise = None
                self.key_note = "Clipboard blocked. Type the key."
            return
        self._paste_promise = "desktop"

    async def _service_paste(self):
        promise = self._paste_promise
        if promise is None:
            return
        self._paste_promise = None
        try:
            if promise == "desktop":
                text = _desktop_clipboard()
            else:
                text = await runtime.await_js(promise)
        except Exception as exc:
            print("[clipboard]", type(exc).__name__)
            self.key_note = "Clipboard blocked. Type the key, or allow paste."
            return
        if self.state != "key" or not text:
            return
        self.api_input = webstore.clean_api_key(text)
        if runtime.in_browser():
            self.key_note = "Pasted. ENTER stores it in this browser only."
        else:
            self.key_note = "Pasted. ENTER keeps it for this session."

    def _commit_api_key(self):
        key = webstore.clean_api_key(self.api_input)
        if not key:
            self.key_note = "No key yet. Paste one, or ESC to play the reserve stories."
            return
        if runtime.in_browser():
            webstore.set_api_key(key)
        else:
            os.environ["OPENROUTER_API_KEY"] = key
        self.api_input = key
        self.key_note = ""
        self._refresh_client_after_key()
        self.state = "menu"

    def _clear_stored_key(self):
        if runtime.in_browser():
            webstore.clear_api_key()
        else:
            os.environ.pop("OPENROUTER_API_KEY", None)
        self.api_input = ""
        self.key_note = "Key cleared. Reserve stories, no live director."
        self._refresh_client_after_key()

    def _refresh_client_after_key(self):
        self.client.last_error = None
        if hasattr(self.client, "last_diag"):
            self.client.last_diag = {}
        # Outlines forged before the key existed are the scribe's reserve.
        self.forge.start()

    def draw_key(self, s):
        s.fill((14, 12, 28))
        s.blit(self.fonts.text("OPENROUTER KEY", (216, 168, 50), big=True), (78, 8))
        if runtime.in_browser():
            note = ("Stored only in this browser's localStorage. Not written into the game. "
                    "Sent only to OpenRouter. Use a spending-limited key.")
        else:
            note = ("This session only. Not written to config.json or the repo. "
                    "A .env file is how a desktop key survives a restart.")
        y = 28
        for line in wrap(self.fonts.small, note, IW - 16)[:3]:
            s.blit(self.fonts.text(line, (170, 175, 195)), (8, y))
            y += 10
        box = pygame.Rect(8, 62, IW - 16, 16)
        pygame.draw.rect(s, (24, 22, 40), box)
        pygame.draw.rect(s, (216, 168, 50), box, 1)
        shown = _mask_key(self.api_input) or "paste or type — the key is not shown in full"
        s.blit(self.fonts.text(shown[-42:], (230, 225, 210)), (12, 66))
        if self.key_note:
            s.blit(self.fonts.text(self.key_note[:52], (200, 160, 90)), (8, 84))
        s.blit(self.fonts.text("ENTER save   CTRL+V paste   DELETE clear   ESC back",
                               (140, 145, 165)), (8, 100))
        labels = (("paste", "PASTE"), ("save", "SAVE"), ("clear", "CLEAR"), ("back", "BACK"))
        self._key_buttons = {}
        x = 8
        for name, label in labels:
            rect = pygame.Rect(x, 128, 72, 16)
            self._key_buttons[name] = rect
            pygame.draw.rect(s, (34, 32, 58), rect)
            pygame.draw.rect(s, (216, 168, 50), rect, 1)
            s.blit(self.fonts.text(label, (230, 225, 210)), (rect.x + 14, rect.y + 4))
            x += 78

    # ================================================================ drawing

    def draw(self):
        s = self.screen
        if self.state == "menu":
            self.draw_menu(s)
        elif self.state == "key":
            self.draw_key(s)
        elif self.state == "models":
            self.models.draw(s)
        elif self.state == "select":
            self.select.draw(s, self.forge.snapshot())
        elif self.state == "play":
            self.draw_play(s)
        elif self.state == "epilogue":
            self.draw_epilogue(s)
        if self.state != "play":
            draw_cursor(s, getattr(self, "mouse", (0, 0)), "normal", self.fonts)
        self.console.draw(s)

    def draw_menu(self, s):
        s.fill((14, 12, 28))
        t = pygame.time.get_ticks() / 1000
        status_of = getattr(self.client, "menu_status", None)
        if callable(status_of):
            status, online = status_of()
        else:
            model = self.client.resolve_model()
            online = bool(model)
            status = f"LLM: {model.split(':')[0][:34]}" if model else "LLM offline — scribe's reserve stories"
        openrouter = getattr(self.client, "provider", "") == "openrouter"
        self._key_hit = None
        if openrouter and not online:
            s.blit(self.fonts.text("ASH & OATH", (216, 168, 50), big=True), (118, 8))
            s.blit(self.fonts.text("a story directed by a machine that dreams", (140, 145, 165)), (62, 26))
            if runtime.in_browser():
                note = ("No API key in this browser. Scribe's reserve still plays. "
                        "There is no live director until you press K and paste a spending-limited key.")
            else:
                note = ("No API key. Scribe's reserve still plays, with no live director. "
                        "Set OPENROUTER_API_KEY, or press K for this session.")
            y = 40
            lines = wrap(self.fonts.small, note, IW - 16)[:3]
            for line in lines:
                s.blit(self.fonts.text(line, (200, 120, 80)), (8, y))
                y += 10
            self._key_hit = pygame.Rect(8, 40, IW - 16, max(10, y - 40))
            feet = 118
        else:
            s.blit(self.fonts.text("ASH & OATH", (216, 168, 50), big=True), (118, 30))
            s.blit(self.fonts.text("a story directed by a machine that dreams", (140, 145, 165)), (62, 50))
            feet = 132
        spr = self.art["sprites"]
        bobby = int(math.sin(t * 3) * 2)
        _blit_feet(s, spr["knight"], 70, feet + bobby)
        _blit_feet(s, spr["princess"], 128, feet - bobby, direction="front")
        _blit_feet(s, spr["dragon"], 236, feet + 2 + bobby)
        s.blit(self.fonts.text(status, (110, 160, 110) if online else (200, 120, 80)), (8, IH - 22))
        hint_text = "L model  ·  K key" if openrouter else "L — change model"
        hint = self.fonts.text(hint_text, (150, 150, 175))
        s.blit(hint, (IW - hint.get_width() - 6, IH - 22))
        blink_y = 148 if (openrouter and not online) else 150
        if int(t * 2) % 2:
            s.blit(self.fonts.text("CLICK OR PRESS ENTER", (230, 225, 210)), (108, blink_y))
        if self._has_save():
            s.blit(self.fonts.text("C — continue the saved story", (216, 168, 50)), (108, blink_y - 14))

    def draw_intimacy(self, s):
        room = self.stage.room
        s.blit(room.bg, (0, 0))
        s.blit(room.blood, (0, 0))
        for h in room.hotspots:
            h.draw(s)
        # night falls on the room
        veil = pygame.Surface((IW, IH), pygame.SRCALPHA)
        veil.fill((8, 4, 12, 165))
        s.blit(veil, (0, 0))
        cx, cy = int(self.player.x), int(self.player.y)
        glow = pygame.Surface((120, 70), pygame.SRCALPHA)
        pygame.draw.ellipse(glow, (250, 150, 60, 34), glow.get_rect())
        s.blit(glow, (cx - 60, cy - 50))
        self._draw_intimacy_act(s)
        for e in self.embers:
            col = (250, 200, 90) if int(e[0] + e[1]) % 2 else (240, 140, 50)
            s.set_at((max(0, min(IW - 1, int(e[0]))), max(0, min(IH - 1, int(e[1])))), col)
        self.dialogue.draw(s)
        beat_lab = f"BEAT {min(self.beat + 1, BEATS)}/{BEATS}" if self.beat < BEATS else "PAYOFF"
        self.bar.draw(s, self.player, beat_lab, "", self.director.status, None, "")
        if self.debug_open:
            self.draw_debug(s)

    def _draw_intimacy_act(self, s):
        """Act 1 plants the kiss on the couple's feet. Act 2 centers the bed."""
        scene = self.scene
        if scene.get("legacy"):
            frames = self.art["sprites"]["embrace"]
            img = frames[int(scene["t"] * 1.5) % len(frames)]
            scene["showing"] = "embrace"
            r = img.get_rect(midbottom=(int(self.player.x), int(self.player.y)))
            s.blit(img, r.topleft)
            return
        act = "kiss" if scene.get("kiss_only") or scene["t"] < scene["kiss_len"] else "bed"
        scene["act"] = act
        scene["showing"] = act
        if act == "kiss":
            sheet = self.art["sprites"].get("kiss")
            elapsed = scene["t"]
            anchor = self._couple_feet()
            self._blit_cutscene(s, sheet, elapsed, anchor, centered=False)
        else:
            sheet = self.art["sprites"].get("bed_scene")
            elapsed = scene["t"] - scene["kiss_len"]
            self._blit_cutscene(s, sheet, elapsed, (IW // 2, IH // 2), centered=True)

    def _couple_feet(self):
        if self.scene.get("partner") == "princess":
            return ((self.player.x + self.princess.x) / 2,
                    max(self.player.y, self.princess.y))
        return (self.player.x, self.player.y)

    def _blit_cutscene(self, s, sheet, elapsed, anchor, centered):
        if sheet is None or not sheet.has("play"):
            return
        spec = sheet.spec("play")
        idx = frame_index(elapsed, spec["frames"], spec["fps"], spec.get("durations"), loop=False)
        img = sheet.frame("play", idx, "side")
        if centered:
            s.blit(img, ((IW - img.get_width()) // 2, (IH - img.get_height()) // 2))
            return
        px, py = sheet.pivot
        s.blit(img, (int(anchor[0] - px), int(anchor[1] - py)))

    def draw_debug(self, s):
        """F3 overlay: what the last director turn actually returned."""
        snap = self.director.debug_snapshot()
        model = str(snap.get("model") or "?")
        provider = str(snap.get("provider") or "").strip()
        who = f"{provider} {model}".strip() if provider else model
        if len(who) > 36:
            who = who[:35] + "…"
        ms = snap.get("latency_ms")
        ms_s = f"{int(ms)}ms" if isinstance(ms, (int, float)) else "?"
        tools = [t for t in (snap.get("tools") or []) if t]
        err = " ".join(str(snap.get("error") or "-").split())
        raw = " ".join(str(snap.get("raw") or "-").split())
        lines = [
            f"GM DEBUG  {who}  {ms_s}",
            f"{snap.get('status') or self.director.status}  parse {snap.get('outcome') or '-'}",
            "tools " + (", ".join(tools) if tools else "-"),
            f"err {err}",
            f"raw {raw}",
        ]
        wrapped = []
        for line in lines:
            parts = wrap(self.fonts.small, line, IW - 16) or [line]
            limit = 3 if line.startswith("raw") else 2
            wrapped.extend(parts[:limit])
        wrapped = wrapped[:8]
        h = 6 + len(wrapped) * 9
        panel = pygame.Surface((IW - 8, h), pygame.SRCALPHA)
        panel.fill((8, 10, 18, 230))
        pygame.draw.rect(panel, (210, 80, 170), panel.get_rect(), 1)
        y = 3
        for line in wrapped:
            panel.blit(self.fonts.text(line, (220, 215, 200)), (4, y))
            y += 9
        s.blit(panel, (4, 4))

    def draw_play(self, s):
        if self.scene:
            self.draw_intimacy(s)
            return
        room = self.stage.room
        s.blit(room.bg, (0, 0))
        s.blit(room.blood, (0, 0))
        # exit chevrons
        for d in (-1, 1):
            ok, nxt = self.stage.can_go(d)
            if nxt is None:
                continue
            col = (216, 168, 50) if ok else (70, 66, 80)
            x = 6 if d < 0 else IW - 6
            for i in range(3):
                y = 128 + i * 10
                pygame.draw.polygon(s, col, [(x - 3 * d, y), (x + 2 * d, y + 3), (x - 3 * d, y + 6)])
        # y-sorted drawables
        drawables = [(h.y, "prop", h) for h in room.hotspots]
        if self.princess_room == self.stage.current:
            drawables.append((self.princess.y, "actor", self.princess))
        if self.dragon_room == self.stage.current and not any(
                f.kind == "dragon" for f in self.foes.get(self.stage.current, [])):
            drawables.append((self.dragon_actor.y, "actor", self.dragon_actor))
        for f in self.foes.get(self.stage.current, []):
            if not f.dead:
                drawables.append((f.y, "actor", f))
        drawables.append((self.player.y, "actor", self.player))
        for _, kind, obj in sorted(drawables, key=lambda d: d[0]):
            obj.draw(s)
        self._draw_blood_hits(s)
        # blood spray
        for p in self.particles:
            s.set_at((max(0, min(IW - 1, int(p[0]))), max(0, min(IH - 1, int(p[1])))),
                     (200, 30, 34))
        # room name
        s.blit(self.fonts.text(room.name.upper(), (150, 155, 175)),
               (IW - self.fonts.small.size(room.name.upper())[0] - 6, IH - BAR_H - 12))
        # UI
        beat_lab = f"BEAT {min(self.beat + 1, BEATS)}/{BEATS}" if self.beat < BEATS else "PAYOFF"
        sel = self.selected_item if (self.selected_item is not None
                                     and self.selected_item < len(self.player.inventory)) else None
        self.bar.draw(s, self.player, beat_lab,
                      self.hud_text(),
                      self.director.status, sel, self.hover_label)
        self.dialogue.draw(s)
        self.choices.draw(s)
        if self.paused:
            veil = pygame.Surface((IW, IH), pygame.SRCALPHA)
            veil.fill((8, 8, 16, 215))
            s.blit(veil, (0, 0))
            s.blit(self.fonts.text("PAUSED — THE STORY WAITS", (216, 168, 50), big=True), (66, 8))
            y = 24
            for key, desc in KEY_HELP:
                if not desc:  # section header
                    s.blit(self.fonts.text(key, (140, 145, 165)), (24, y))
                else:
                    s.blit(self.fonts.text(key.strip().upper().ljust(12), (216, 168, 50)), (32, y))
                    s.blit(self.fonts.text(desc, (210, 210, 200)), (110, y))
                y += 9
            saved = "quicksave present" if self._has_save() else "no save yet"
            s.blit(self.fonts.text(saved, (110, 120, 150)), (24, y + 2))
        if not self.console.open and pygame.key.get_pressed()[pygame.K_TAB]:
            self.draw_beats(s)
        if self.debug_open:
            self.draw_debug(s)
        mode = "item" if sel is not None else ("hot" if self.hover_label else "normal")
        item_name = self.player.inventory[sel].name if sel is not None else None
        draw_cursor(s, self.mouse, mode, self.fonts, item_name)

    def draw_beats(self, s):
        """Held-TAB overlay: the story's beats, achieved / current / unrevealed."""
        veil = pygame.Surface((IW, IH), pygame.SRCALPHA)
        veil.fill((8, 8, 16, 210))
        s.blit(veil, (0, 0))
        s.blit(self.fonts.text("THE STORY SO FAR", (216, 168, 50), big=True), (20, 6))
        y = 26
        for i, beat in enumerate(self.story["beats"]):
            if i < self.beat:
                mark, col = "DONE", (110, 160, 110)
            elif i == self.beat:
                mark, col = "NOW", (216, 168, 50)
            else:
                mark, col = "...", (80, 86, 110)
            text = beat_text(beat) if i <= self.beat else "(not yet revealed)"
            s.blit(self.fonts.text(mark, col), (20, y))
            for line in wrap(self.fonts.small, f"{i + 1}. {text}", IW - 78)[:2]:
                s.blit(self.fonts.text(line, col), (52, y))
                y += 10
            y += 3
        if self.beat >= BEATS:
            col = (110, 160, 110) if self.payoff_done else (230, 220, 190)
            for line in wrap(self.fonts.small, "PAYOFF: " + self.story["payoff"], IW - 78)[:2]:
                s.blit(self.fonts.text(line, col), (52, y))
                y += 10
        else:
            s.blit(self.fonts.text("PAYOFF: ...", (80, 86, 110)), (52, y))

    def draw_epilogue(self, s):
        s.fill((10, 10, 20))
        story = self.story
        s.blit(self.fonts.text(story["title"].upper(), (216, 168, 50), big=True), (20, 18))
        y = 44
        s.blit(self.fonts.text("THE PROMISE", (140, 145, 165)), (20, y)); y += 11
        for line in wrap(self.fonts.small, story["promise"], IW - 40)[:3]:
            s.blit(self.fonts.text(line, (210, 210, 200)), (20, y)); y += 10
        y += 8
        s.blit(self.fonts.text("THE PAYOFF", (140, 145, 165)), (20, y)); y += 11
        for line in wrap(self.fonts.small, story["payoff"], IW - 40)[:4]:
            s.blit(self.fonts.text(line, (230, 220, 190)), (20, y)); y += 10
        y += 10
        s.blit(self.fonts.text(f"deaths: {self.deaths}   kills: {self.player.kills}",
                               (150, 150, 170)), (20, y))
        s.blit(self.fonts.text("ENTER — back to the fire", (230, 225, 210)), (20, IH - 20))
