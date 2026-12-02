"""Deterministic beat gates. The engine advances the story; the LLM does not.

A beat is either a plain sentence (older saves, older prompts) or an object:

    {"text", "objective", "requires": [...], "on_complete": [...], "hints"}

Conditions and effects come from one fixed vocabulary so a model cannot
invent a gate the engine does not know how to test.
"""
import re

from .state import slug

# flag:name, has_item:id, taken:id, used:id@target, dialogue:node,
# killed>=n, searched>=n, visited:room, npc_talked:id
_COND = re.compile(
    r"^(?:flag:[a-z0-9_]+"
    r"|has_item:[a-z0-9_]+"
    r"|taken:[a-z0-9_]+"
    r"|used:[a-z0-9_]+@[a-z0-9_]+"
    r"|dialogue:[a-z0-9_]+"
    r"|killed>=[0-9]+"
    r"|searched>=[0-9]+"
    r"|visited:[0-9]+"
    r"|npc_talked:[a-z0-9_]+)$"
)
_EFFECT = re.compile(
    r"^(?:unlock_room"
    r"|give_item:[a-z0-9_]+"
    r"|set_flag:[a-z0-9_]+"
    r"|spawn:(?:raider|wolf|cultist|dragon))$"
)

# Used when a beat is a bare string, or the model emits a condition we
# cannot evaluate. Each gate depends on the previous beat's flag plus one
# deed that cannot already be true, so a fresh beat does not skip itself.
DEFAULT_BEAT_RULES = (
    {
        "objective": "Speak with Maren",
        "requires": ("npc_talked:princess",),
        "on_complete": ("unlock_room", "set_flag:beat0_done"),
        "hints": "Talk to Maren.",
    },
    {
        "objective": "Search this place for answers",
        "requires": ("flag:beat0_done", "flag:searched_during_beat_1"),
        "on_complete": ("unlock_room", "set_flag:beat1_done"),
        "hints": "Search something after the first beat.",
    },
    {
        "objective": "Blood has been called. Answer it",
        "requires": ("flag:beat1_done", "flag:killed_during_beat_2"),
        "on_complete": ("unlock_room", "set_flag:beat2_done", "spawn:raider"),
        "hints": "Win a fight.",
    },
    {
        "objective": "Dig deeper. Something is missing",
        "requires": ("flag:beat2_done", "visited:3"),
        "on_complete": ("unlock_room", "set_flag:beat3_done"),
        "hints": "Enter the fourth room.",
    },
    {
        "objective": "They know. They are coming",
        "requires": ("flag:beat3_done", "flag:killed_during_beat_4"),
        "on_complete": ("unlock_room", "set_flag:beat4_done"),
        "hints": "Cut down what comes.",
    },
)


def default_rules(index):
    return DEFAULT_BEAT_RULES[int(index) % len(DEFAULT_BEAT_RULES)]


def condition_valid(text):
    return isinstance(text, str) and _COND.match(text) is not None


def effect_valid(text):
    return isinstance(text, str) and _EFFECT.match(text) is not None


def conditions_valid(reqs):
    return isinstance(reqs, (list, tuple)) and len(reqs) > 0 and all(condition_valid(r) for r in reqs)


def effects_valid(effects):
    if effects is None:
        return True
    return isinstance(effects, (list, tuple)) and all(effect_valid(e) for e in effects)


def beat_text(beat):
    if isinstance(beat, str):
        return beat.strip()
    if isinstance(beat, dict):
        return str(beat.get("text") or beat.get("objective") or "").strip()
    return str(beat or "").strip()


def as_beat(beat, index=0):
    """Return a normalized beat dict, keeping authored text."""
    rules = default_rules(index)
    if isinstance(beat, str) or beat is None:
        text = str(beat or "").strip() or rules["objective"]
        return _pack(text, rules["objective"], rules["requires"], rules["on_complete"], rules["hints"])
    if not isinstance(beat, dict):
        return as_beat(str(beat), index)
    text = str(beat.get("text") or beat.get("objective") or "").strip()
    # Some models still prefix "Beat 3:".
    text = re.sub(r"^\s*beat\s*\d+\s*[:.-]\s*", "", text, flags=re.I).strip()
    requires = beat.get("requires")
    effects = beat.get("on_complete")
    if not conditions_valid(requires) or not effects_valid(effects):
        requires = rules["requires"]
        effects = rules["on_complete"]
    objective = str(beat.get("objective") or text or rules["objective"]).strip()[:80]
    hints = str(beat.get("hints") or rules["hints"]).strip()[:160]
    if not text:
        text = objective or rules["objective"]
    return _pack(text, objective, requires, effects or [], hints)


def _pack(text, objective, requires, effects, hints):
    return {
        "text": text,
        "objective": objective or text,
        "requires": [str(r) for r in requires],
        "on_complete": [str(e) for e in effects],
        "hints": hints,
    }


def normalize_story(story):
    """Copy a story so every beat is a gated object. Strings still work."""
    import copy
    story = copy.deepcopy(story) if isinstance(story, dict) else {}
    beats = []
    for i, beat in enumerate(story.get("beats") or []):
        beats.append(as_beat(beat, i))
    if len(beats) < 5 and beats:
        while len(beats) < 5:
            beats.append(as_beat(beats[-1]["text"], len(beats)))
    story["beats"] = beats[:5] or [as_beat("The story begins.", 0)]
    items = []
    for raw in story.get("items") or []:
        if not isinstance(raw, dict):
            continue
        item_id = slug(raw.get("id") or raw.get("item_id") or raw.get("name") or "")
        name = str(raw.get("name") or item_id).strip()[:24]
        if not name:
            continue
        items.append({
            "id": item_id,
            "name": name,
            "desc": str(raw.get("desc") or "")[:90],
        })
    story["items"] = items
    return story


def format_beat_line(index, beat):
    spec = beat if isinstance(beat, dict) else as_beat(beat, index)
    req = ", ".join(spec.get("requires") or []) or "open"
    return f"{index + 1}. {beat_text(spec)} (requires {req})"


def _counter(state, key):
    try:
        return int(state.counters.get(key, 0))
    except (TypeError, ValueError):
        return 0


def condition_met(cond, state):
    if not condition_valid(cond):
        return False
    if cond.startswith("flag:"):
        return cond.split(":", 1)[1] in state.flags
    if cond.startswith("has_item:"):
        return state.has_item(cond.split(":", 1)[1])
    if cond.startswith("taken:"):
        return cond.split(":", 1)[1] in state.taken_items
    if cond.startswith("used:"):
        return cond.split(":", 1)[1] in state.used_items
    if cond.startswith("dialogue:"):
        return cond.split(":", 1)[1] in state.reached_dialogue
    if cond.startswith("killed>="):
        return _counter(state, "killed") >= int(cond.split(">=", 1)[1])
    if cond.startswith("searched>="):
        return _counter(state, "searched") >= int(cond.split(">=", 1)[1])
    if cond.startswith("visited:"):
        return int(cond.split(":", 1)[1]) in state.visited_rooms
    if cond.startswith("npc_talked:"):
        npc = state.npcs.get(cond.split(":", 1)[1]) or {}
        return bool(npc.get("talked"))
    return False


def beat_requires(beat):
    if isinstance(beat, dict):
        return [str(r) for r in beat.get("requires") or []]
    return []


def unmet(state, beat):
    return [cond for cond in beat_requires(beat) if not condition_met(cond, state)]


def advance_decision(state, beat):
    """Whether advance_beat is allowed. Unmet requirements refuse the skip."""
    missing = unmet(state, beat)
    if not beat_requires(beat):
        return True, []
    return (not missing), missing


def evaluate(event, state, beat):
    """True only when every requirement on `beat` is already true.

    `event` is part of the contract so callers can pass the deed that just
    landed. The checks themselves read durable state, which the engine
    updates before it asks.
    """
    del event  # state is the source of truth; the event already updated it
    reqs = beat_requires(beat)
    if not reqs:
        return False
    return all(condition_met(cond, state) for cond in reqs)


def short_requirement(cond):
    """One short HUD phrase for a still-open gate."""
    if cond.startswith("flag:searched_"):
        tail = cond.split("searched_", 1)[-1].replace("_", " ")
        return f"search {tail}"
    if cond.startswith("flag:killed_during_beat_"):
        return "win a fight"
    if cond.startswith("flag:searched_during_beat_"):
        return "search here"
    if cond.startswith("flag:"):
        return cond.split(":", 1)[1].replace("_", " ")
    if cond.startswith("has_item:"):
        return "carry " + cond.split(":", 1)[1].replace("_", " ")
    if cond.startswith("taken:"):
        return "take " + cond.split(":", 1)[1].replace("_", " ")
    if cond.startswith("used:"):
        return "use " + cond.split(":", 1)[1].replace("_", " ").replace("@", " on ")
    if cond.startswith("dialogue:"):
        return "reach " + cond.split(":", 1)[1].replace("_", " ")
    if cond.startswith("killed>="):
        return f"kills {cond.split('>=', 1)[1]}"
    if cond.startswith("searched>="):
        return f"searches {cond.split('>=', 1)[1]}"
    if cond.startswith("visited:"):
        return "enter room " + cond.split(":", 1)[1]
    if cond.startswith("npc_talked:"):
        who = cond.split(":", 1)[1]
        names = {"princess": "Maren", "dragon": "Vexuragh"}
        return "talk to " + names.get(who, who)
    return cond


def hud_objective(beat, state, limit=78):
    if not isinstance(beat, dict):
        return beat_text(beat)[:limit]
    text = str(beat.get("objective") or beat_text(beat))
    missing = unmet(state, beat)
    if not missing:
        return text[:limit]
    line = f"{text} — {short_requirement(missing[0])}"
    if len(missing) > 1:
        line += f" (+{len(missing) - 1})"
    return line[:limit]


def fact_sheet(world, story, beat_index):
    """Compact durable facts. Survives the director's rolling 48-line log."""
    beats = (story or {}).get("beats") or []
    done = []
    for i, beat in enumerate(beats):
        if i < beat_index:
            done.append(f"{i + 1}. {beat_text(beat)}")
    current = beats[beat_index] if 0 <= beat_index < len(beats) else None
    if isinstance(current, dict):
        remaining = unmet(world, current)
        objective = current.get("objective") or beat_text(current)
    else:
        remaining = []
        objective = beat_text(current) if current else "(payoff)"
    flags = ", ".join(sorted(world.flags)) or "none"
    if world.inventory:
        inv = "; ".join(
            f"{i['item_id']} ({i['name']}: {i['desc']})" if i.get("desc")
            else f"{i['item_id']} ({i['name']})"
            for i in world.inventory
        )
    else:
        inv = "empty"
    npc_bits = []
    for npc_id, npc in sorted(world.npcs.items()):
        nodes = ",".join(npc.get("talked_nodes") or []) or "-"
        talked = "talked" if npc.get("talked") else "unmet"
        npc_bits.append(
            f"{npc_id} {talked} mood={npc.get('mood', 'neutral')} "
            f"bond={npc.get('bond', 0)} nodes={nodes}"
        )
    dialogue = ", ".join(sorted(world.reached_dialogue)) or "none"
    used = ", ".join(sorted(world.used_items)) or "none"
    visited = ",".join(str(i) for i in sorted(world.visited_rooms)) or "none"
    needs = ", ".join(remaining) or "ready"
    return (
        f"Flags: {flags}\n"
        f"Inventory: {inv}\n"
        f"Completed beats: {'; '.join(done) or 'none'}\n"
        f"Current objective: {objective}\n"
        f"Still needed: {needs}\n"
        f"NPCs: {'; '.join(npc_bits) or 'none'}\n"
        f"Dialogue reached: {dialogue}\n"
        f"Kills: {world.counters.get('killed', 0)}  "
        f"Searches: {world.counters.get('searched', 0)}  "
        f"Deaths: {world.counters.get('deaths', 0)}\n"
        f"Visited rooms: {visited}\n"
        f"Used items: {used}\n"
        f"State version: {world.state_version}"
    )


def resolve_item(story, args):
    """Map a give_item call onto the story catalog, or a freeform item.

    Blank names are refused. A known catalog id wins over a paraphrase.
    Unknown names are still granted so ordinary play is not stuck waiting
    on a perfect id.
    """
    args = args or {}
    catalog = []
    for raw in (story or {}).get("items") or []:
        if isinstance(raw, dict) and raw.get("id"):
            catalog.append(raw)
    by_id = {it["id"]: it for it in catalog}
    by_name = {str(it.get("name", "")).lower(): it for it in catalog}
    requested_id = slug(args.get("id") or args.get("item_id") or "") if (args.get("id") or args.get("item_id")) else ""
    name = str(args.get("name") or "").strip()
    desc = str(args.get("desc") or "").strip()[:90]
    if requested_id and requested_id in by_id and requested_id != "item":
        it = by_id[requested_id]
        return {"id": it["id"], "name": it["name"], "desc": it.get("desc") or desc, "catalog": True}
    if name.lower() in by_name:
        it = by_name[name.lower()]
        return {"id": it["id"], "name": it["name"], "desc": it.get("desc") or desc, "catalog": True}
    if not name and requested_id and requested_id != "item":
        name = requested_id.replace("_", " ")
    if not name:
        return None
    return {
        "id": requested_id if requested_id and requested_id != "item" else slug(name),
        "name": name[:24],
        "desc": desc,
        "catalog": False,
    }


def props_for_beat(title, beat_index):
    """Props a hand-authored beat searches. Ensured so the gate can be met."""
    table = {
        "The Ashen Vow": {1: (1, "bones")},
        "Crown of Cinders": {1: (1, "chest")},
        "The Last Ember": {3: (3, "altar")},
    }
    spec = table.get(title, {}).get(beat_index)
    if not spec:
        return []
    return [spec]
