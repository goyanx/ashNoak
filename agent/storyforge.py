"""Background story-outline generation on Sanderson's promise/progress/payoff.

At boot the forge fills N slots asynchronously; the story-select screen
reads slot snapshots each frame. Hand-written fallbacks guarantee the
game is playable even with no LLM at all.
"""
import asyncio
import copy
import threading

from game.story_rules import as_beat, beat_text, effects_valid, conditions_valid

from . import runtime
from .framework import extract_json
from .trace import TRACE

THEMES = ("forest", "castle", "volcano")
SPEAKERS = ("knight", "princess", "dragon", "narrator")

FALLBACK_STORIES = [
    {
        "title": "The Ashen Vow",
        "logline": "A disgraced knight escorts a princess who hired the dragon that ruined him.",
        "theme": "forest",
        "promise": "Ser Kael will learn who really burned Greyhollow — and make them answer for it.",
        "beats": [
            {
                "text": "Maren hires Kael under a false name to cross the Thornwood.",
                "objective": "Hear Maren name the road and take the hire.",
                "requires": ["npc_talked:princess", "dialogue:ash_hire"],
                "on_complete": ["unlock_room", "set_flag:ash_hired"],
                "hints": "Talk to Maren until the hire is spoken.",
            },
            {
                "text": "Raider ambushes grow too organized to be chance; someone is herding them.",
                "objective": "Search the bones and cut down the herders.",
                "requires": ["flag:ash_hired", "flag:searched_r1_bones", "flag:killed_during_beat_1"],
                "on_complete": ["unlock_room", "set_flag:ash_ambush", "spawn:cultist"],
                "hints": "In the next room, search the bones and win a fight.",
            },
            {
                "text": "A dying cultist recognizes Maren and laughs with his last breath.",
                "objective": "Kill the one who knows her face.",
                "requires": ["flag:ash_ambush", "dialogue:ash_cultist_laugh"],
                "on_complete": ["unlock_room", "set_flag:ash_recognized", "give_item:blood_coin"],
                "hints": "Kill the cultist. He will not die quietly.",
            },
            {
                "text": "Maren confesses: she paid Vexuragh to burn Greyhollow to hide her father's crime.",
                "objective": "Make Maren answer for the blood coin.",
                "requires": ["flag:ash_recognized", "has_item:blood_coin", "dialogue:ash_confess"],
                "on_complete": ["unlock_room", "set_flag:ash_confessed"],
                "hints": "Talk to Maren while you still carry the coin.",
            },
            {
                "text": "Vexuragh comes to collect the other half of the payment: Maren herself.",
                "objective": "Enter the battlements and face the collection.",
                "requires": ["flag:ash_confessed", "visited:4", "dialogue:ash_dragon_due"],
                "on_complete": ["unlock_room", "set_flag:ash_collection"],
                "hints": "Go to the far exterior. The dragon is already owed.",
            },
        ],
        "items": [
            {"id": "blood_coin", "name": "Blood Coin", "desc": "A coin from a dead man's teeth. It paid for a burning."},
        ],
        "payoff": "Kael's vengeance is standing beside him. He chooses who burns: the dragon, the princess, or the vow itself.",
        "dragon_role": "villain",
        "opening_lines": [
            {"speaker": "narrator", "text": "The Thornwood keeps its dead. Kael intends to add some."},
            {"speaker": "princess", "text": "Walk faster, knight. The wood is patient and I am not."},
            {"speaker": "knight", "text": "You're paying for my sword, not my hurry."},
        ],
    },
    {
        "title": "Crown of Cinders",
        "logline": "The princess is the usurper; the dragon is the rightful heir.",
        "theme": "castle",
        "promise": "Someone in Castle Vael is lying about the succession, and blood will out.",
        "beats": [
            {
                "text": "Kael is summoned to defend Princess Maren from 'assassins' in her own keep.",
                "objective": "Take Maren's summons at the gate.",
                "requires": ["npc_talked:princess", "dialogue:crown_summons"],
                "on_complete": ["unlock_room", "set_flag:crown_sworn"],
                "hints": "Talk to Maren.",
            },
            {
                "text": "The assassins are palace guards — men Kael trained, now dead by his hand.",
                "objective": "Search the chest and kill the men you trained.",
                "requires": ["flag:crown_sworn", "flag:searched_r1_chest", "flag:killed_during_beat_1"],
                "on_complete": ["unlock_room", "set_flag:crown_blood", "give_item:guard_seal"],
                "hints": "Search the hall chest, then win the fight.",
            },
            {
                "text": "Vexuragh lands on the throne tower and speaks: the old king's soul is in the dragon.",
                "objective": "Enter the undercroft and hear the dragon.",
                "requires": ["flag:crown_blood", "visited:2", "dialogue:crown_heir"],
                "on_complete": ["unlock_room", "set_flag:crown_heir"],
                "hints": "Go down. Vexuragh is waiting to speak.",
            },
            {
                "text": "Maren poisoned her father; the court mage bound his soul to the beast before it fled.",
                "objective": "Confront Maren with the guard's seal.",
                "requires": ["flag:crown_heir", "has_item:guard_seal", "dialogue:crown_poison"],
                "on_complete": ["unlock_room", "set_flag:crown_poison_known"],
                "hints": "Talk to Maren while you carry the seal.",
            },
            {
                "text": "Maren offers Kael the kingdom to finish the dragon and the truth with it.",
                "objective": "Hear the offer on the battlements.",
                "requires": ["flag:crown_poison_known", "visited:4", "dialogue:crown_offer"],
                "on_complete": ["unlock_room", "set_flag:crown_offer"],
                "hints": "Reach the battlements and talk to Maren there.",
            },
        ],
        "items": [
            {"id": "guard_seal", "name": "Guard Seal", "desc": "A palace seal taken off a man Kael trained."},
        ],
        "payoff": "Regicide or dragonslaying — the same sword stroke cannot be both loyal and just.",
        "dragon_role": "tragic",
        "opening_lines": [
            {"speaker": "narrator", "text": "Castle Vael, midnight. The bells are ringing for a king three days dead."},
            {"speaker": "princess", "text": "They came into my bedchamber with knives, Ser Kael. I want them dead twice."},
            {"speaker": "knight", "text": "Once is all I can promise. Stay behind me."},
        ],
    },
    {
        "title": "The Last Ember",
        "logline": "Knight and dragon must ally to pull the princess out of a cult's volcano before she becomes its god.",
        "theme": "volcano",
        "promise": "Maren went into Mount Karrach willingly. Getting her out will cost Kael his certainties.",
        "beats": [
            {
                "text": "Vexuragh, wounded and furious, offers Kael a truce: the cult stole her last egg too.",
                "objective": "Hear the dragon's truce and answer it.",
                "requires": ["npc_talked:dragon", "dialogue:ember_truce"],
                "on_complete": ["unlock_room", "set_flag:ember_truce", "give_item:scale_shard"],
                "hints": "The dragon is in the ash. Talk to Vexuragh.",
            },
            {
                "text": "Cultists throw themselves on Kael's sword smiling; the mountain is chanting.",
                "objective": "Search the chanting room and kill two cultists.",
                "requires": ["flag:ember_truce", "flag:searched_during_beat_1", "killed>=2"],
                "on_complete": ["unlock_room", "set_flag:ember_chant", "spawn:cultist"],
                "hints": "Search the place, then drop two of them.",
            },
            {
                "text": "Maren is found unchained and radiant — she is the volunteer, not the victim.",
                "objective": "Find Maren in the ossuary and hear her choice.",
                "requires": ["flag:ember_chant", "visited:2", "dialogue:ember_volunteer"],
                "on_complete": ["unlock_room", "set_flag:ember_volunteer"],
                "hints": "Enter the ossuary and talk to Maren.",
            },
            {
                "text": "The cult means to hatch the egg inside a living crown-bearer to bind a new god.",
                "objective": "Use the scale shard on the shrine altar.",
                "requires": ["flag:ember_volunteer", "used:scale_shard@r3_altar", "dialogue:ember_rite"],
                "on_complete": ["unlock_room", "set_flag:ember_rite", "give_item:ember_egg"],
                "hints": "Use the scale shard on the altar.",
            },
            {
                "text": "The eruption begins; Kael can carry the egg or the princess up, not both.",
                "objective": "On the rim, with the egg, choose who you carry.",
                "requires": ["flag:ember_rite", "has_item:ember_egg", "visited:4", "dialogue:ember_last"],
                "on_complete": ["unlock_room", "set_flag:ember_choice"],
                "hints": "Reach the caldera rim and talk to Maren.",
            },
        ],
        "items": [
            {"id": "scale_shard", "name": "Scale Shard", "desc": "A shard of Vexuragh. It remembers the egg."},
            {"id": "ember_egg", "name": "Ember Egg", "desc": "The last egg. Warm enough to be a god."},
        ],
        "payoff": "The promise breaks honestly: Kael saves what chooses to be saved, and the dragon repays her debt in fire.",
        "dragon_role": "ally",
        "opening_lines": [
            {"speaker": "narrator", "text": "Mount Karrach has been singing for nine nights. Tonight it gets an answer."},
            {"speaker": "dragon", "text": "Little knight. Sheathe that or lose the arm. I need you breathing."},
            {"speaker": "knight", "text": "Gods. It talks. And it wants a favor."},
        ],
    },
]

STORY_PROMPT = """You are a story architect for a 90s-style dark-fantasy side-scroller.
{content_directive}

Fixed cast (do not add main characters):
- Ser Kael, the knight (the player)
- Princess Maren (never a mere damsel; give her agency, secrets, or menace)
- Vexuragh, the dragon (may be villain, ally, or tragic figure — your choice)

Design ONE story outline using Brandon Sanderson's structure:
- PROMISE: what the opening vows the story is about (tone + stakes + a question).
- PROGRESS: exactly 5 escalating beats that visibly move toward the answer.
- PAYOFF: an ending that pays the promise, ideally with a twist that recontextualizes it.

Each beat is an object. `requires` and `on_complete` use ONLY this vocabulary
(anything else is rejected and the engine substitutes its own gates):
- requires: flag:<name> | has_item:<item_id> | taken:<item_id> |
  used:<item_id>@<target_id> | dialogue:<node_id> | killed>=<n> |
  searched>=<n> | visited:<room index 0-5> | npc_talked:princess | npc_talked:dragon
- on_complete: unlock_room | give_item:<item_id> | set_flag:<name> |
  spawn:raider | spawn:wolf | spawn:cultist | spawn:dragon
Ids are lowercase snake_case. Gate each beat on a real deed. Later beats must
require a flag set by the previous beat's on_complete. List named items in `items`.

Reply with ONLY this JSON object:
{{
  "title": "short evocative title",
  "logline": "one gripping sentence",
  "theme": "forest" | "castle" | "volcano",
  "dragon_role": "villain" | "ally" | "tragic",
  "promise": "one or two sentences",
  "payoff": "one or two sentences",
  "items": [{{"id": "snake_id", "name": "Short Name", "desc": "one line"}}],
  "beats": [
    {{"text": "one sentence", "objective": "what the player must do",
      "requires": ["npc_talked:princess"], "on_complete": ["unlock_room", "set_flag:met"],
      "hints": "short hint"}}
  ],
  "opening_lines": [{{"speaker": "narrator|knight|princess|dragon", "text": "..."}}, ... 3 lines]
}}

BE TERSE. Every beat text is ONE sentence under 22 words, no "beat N:" prefixes.
Promise, payoff and each opening line under 30 words.
{variety}"""


import re


def _valid_story(d):
    if not isinstance(d, dict):
        return None
    s = {}
    try:
        s["title"] = str(d["title"]).strip()[:48] or "Untitled"
        s["logline"] = str(d.get("logline", "")).strip()[:160]
        s["theme"] = d.get("theme") if d.get("theme") in THEMES else THEMES[hash(s["title"]) % 3]
        s["promise"] = str(d["promise"]).strip()
        beats, stray_payoff = [], None
        for raw in d.get("beats", []):
            if isinstance(raw, dict):
                text = str(raw.get("text") or raw.get("objective") or "").strip()
                text = re.sub(r"^\s*beat\s*\d+\s*[:.-]\s*", "", text, flags=re.I)
                m = re.match(r"^\s*payoff\s*[:.-]\s*(.+)", text, flags=re.I | re.S)
                if m:
                    stray_payoff = m.group(1).strip()
                    continue
                if not text:
                    continue
                spec = as_beat(dict(raw, text=text), len(beats))
                # as_beat already substitutes defaults when the vocabulary is wrong.
                if not conditions_valid(raw.get("requires")) or not effects_valid(raw.get("on_complete")):
                    spec["hints"] = spec.get("hints") or "engine gates; model conditions were rejected"
                beats.append(spec)
                continue
            b = re.sub(r"^\s*beat\s*\d+\s*[:.-]\s*", "", str(raw).strip(), flags=re.I)
            m = re.match(r"^\s*payoff\s*[:.-]\s*(.+)", b, flags=re.I | re.S)
            if m:  # some models smuggle the payoff into the beat list
                stray_payoff = m.group(1).strip()
            elif b:
                beats.append(as_beat(b, len(beats)))
        if len(beats) < 3:
            return None
        s["beats"] = (beats + beats)[:5]
        s["payoff"] = str(d.get("payoff", "") or stray_payoff or "").strip()
        if not s["payoff"]:
            return None
        s["dragon_role"] = d.get("dragon_role") if d.get("dragon_role") in ("villain", "ally", "tragic") else "villain"
        lines = []
        for ln in d.get("opening_lines", []):
            if isinstance(ln, dict) and str(ln.get("text", "")).strip():
                sp = ln.get("speaker", "narrator")
                lines.append({"speaker": sp if sp in SPEAKERS else "narrator",
                              "text": str(ln["text"]).strip()[:220]})
        s["opening_lines"] = lines[:4] or [{"speaker": "narrator", "text": s["promise"]}]
        items = []
        for raw in d.get("items") or []:
            if not isinstance(raw, dict):
                continue
            item_id = re.sub(r"[^a-z0-9]+", "_", str(raw.get("id") or raw.get("name") or "").lower()).strip("_")
            name = str(raw.get("name") or item_id).strip()[:24]
            if item_id and name:
                items.append({"id": item_id[:32], "name": name, "desc": str(raw.get("desc") or "")[:90]})
        s["items"] = items
        # Stringify is for logs. Play code reads the dict. Keep text reachable.
        s["beat_text"] = [beat_text(b) for b in s["beats"]]
        return s
    except (KeyError, TypeError):
        return None


class StoryForge:
    def __init__(self, client, cfg):
        self.client = client
        self.count = max(3, int(cfg.get("story_count", 3)))
        self.timeout = cfg.get("story_timeout_seconds", 90)
        self.directive = cfg.get("content_directive", "")
        self._lock = threading.Lock()
        self.slots = [{"status": "forging", "story": None} for _ in range(self.count)]
        self._gen = 0
        self._thread = None
        self._task = None

    def snapshot(self):
        with self._lock:
            return copy.deepcopy(self.slots)

    def start(self):
        with self._lock:
            self._gen += 1
            gen = self._gen
            for s in self.slots:
                s["status"], s["story"] = "forging", None
        task = self._task
        if task is not None and not task.done():
            task.cancel()
        if runtime.in_browser():
            self._thread = None
            self._task = runtime.schedule(self._run_async(gen))
            if self._task is None:
                # No loop yet (or the schedule was dropped). Still playable.
                self._fill_all_fallback(gen)
        else:
            self._task = None
            self._thread = threading.Thread(target=self._run, args=(gen,), daemon=True)
            self._thread.start()

    def _run(self, gen):
        if not self.client.available():
            print("[forge] LLM unavailable — using fallback stories")
            self._fill_all_fallback(gen)
            return
        used_titles = []
        for i in range(self.count):
            if self._stale(gen):
                return
            story = self._forge_one(i, used_titles)
            if story is None:
                story = dict(copy.deepcopy(FALLBACK_STORIES[i % len(FALLBACK_STORIES)]), fallback=True)
                status = "fallback"
            else:
                status = "ready"
            used_titles.append(story["title"])
            with self._lock:
                if self._gen == gen:
                    self.slots[i] = {"status": status, "story": story}
            print(f"[forge] slot {i}: {status} — {story['title']}")
            TRACE.log("forge_slot", slot=i, status=status, title=story["title"])

    async def _run_async(self, gen):
        try:
            if not self.client.available():
                print("[forge] LLM unavailable — using fallback stories")
                self._fill_all_fallback(gen)
                return
            used_titles = []
            for i in range(self.count):
                if self._stale(gen):
                    return
                story = await self._forge_one_async(i, used_titles)
                if story is None:
                    story = dict(copy.deepcopy(FALLBACK_STORIES[i % len(FALLBACK_STORIES)]), fallback=True)
                    status = "fallback"
                else:
                    status = "ready"
                used_titles.append(story["title"])
                with self._lock:
                    if self._gen == gen:
                        self.slots[i] = {"status": status, "story": story}
                print(f"[forge] slot {i}: {status} — {story['title']}")
                TRACE.log("forge_slot", slot=i, status=status, title=story["title"])
        except asyncio.CancelledError:
            return

    def _prompt(self, used_titles):
        variety = ""
        if used_titles:
            variety = ("\nAlready used (make this one clearly different in theme and premise): "
                       + "; ".join(used_titles))
        return STORY_PROMPT.format(content_directive=self.directive, variety=variety)

    def _forge_one(self, i, used_titles):
        prompt = self._prompt(used_titles)
        for _attempt in range(2):
            raw = self.client.chat(
                [{"role": "user", "content": prompt}],
                json_format=True, temperature=1.0, num_predict=1200,
                timeout=self.timeout, tag="forge")
            story = _valid_story(extract_json(raw))
            if story:
                return story
        return None

    async def _forge_one_async(self, i, used_titles):
        prompt = self._prompt(used_titles)
        achat = getattr(self.client, "achat", None)
        for _attempt in range(2):
            if achat is None:
                raw = self.client.chat(
                    [{"role": "user", "content": prompt}],
                    json_format=True, temperature=1.0, num_predict=1200,
                    timeout=self.timeout, tag="forge")
            else:
                raw = await achat(
                    [{"role": "user", "content": prompt}],
                    json_format=True, temperature=1.0, num_predict=1200,
                    timeout=self.timeout, tag="forge")
            story = _valid_story(extract_json(raw))
            if story:
                return story
        return None

    def _fill_all_fallback(self, gen):
        with self._lock:
            if self._gen != gen:
                return
            for i in range(self.count):
                st = dict(copy.deepcopy(FALLBACK_STORIES[i % len(FALLBACK_STORIES)]), fallback=True)
                self.slots[i] = {"status": "fallback", "story": st}

    def _stale(self, gen):
        with self._lock:
            return self._gen != gen
