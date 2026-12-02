"""Same-frame NPC answers. Rules, not the model, speak first.

A rule is (event type, conditions) -> (speaker, line, effects). Dialogue
nodes add a stable id the story can require. The LLM may enrich the
moment later; it does not have to be awake for the room to answer.
"""
from dataclasses import dataclass, field

from .events import (
    ChoicePicked, EnteredRoom, FoeKilled, ItemUsed, NpcTalked, Searched,
)


@dataclass
class Reaction:
    speaker: str
    line: str
    node_id: str = ""
    npc_id: str = ""
    choices: list = field(default_factory=list)
    effects: list = field(default_factory=list)


@dataclass(frozen=True)
class Rule:
    event_type: str
    speaker: str = "narrator"
    line: str = ""
    node_id: str = ""
    effects: tuple = ()
    story: str = ""
    theme: str = ""
    beat: int = -1  # -1 matches any beat
    npc_id: str = ""
    item_id: str = ""
    target_kind: str = ""
    target_id: str = ""
    room_idx: int = -1
    foe_kind: str = ""


# Dialogue nodes. choice_id / next_node / effects are engine-owned.
NODES = {
    "ash_hire": {
        "node_id": "ash_hire",
        "speaker": "princess",
        "npc_id": "princess",
        "text": "Call me Mara. Cross the Thornwood with me. Do not ask who signed the purse.",
        "choices": [
            {"choice_id": "ash_take_road", "text": "Your coin spends. I walk.",
             "next_node": "ash_hire_terms", "effects": ["set_flag:ash_took_road"]},
            {"choice_id": "ash_press_name", "text": "False names get people killed.",
             "next_node": "ash_hire_name", "effects": []},
        ],
    },
    "ash_hire_terms": {
        "node_id": "ash_hire_terms",
        "speaker": "princess",
        "npc_id": "princess",
        "text": "Then keep your sword loose. The wood has been herding men toward us.",
        "choices": [],
    },
    "ash_hire_name": {
        "node_id": "ash_hire_name",
        "speaker": "princess",
        "npc_id": "princess",
        "text": "Maren. There. Now walk, before the road decides for you.",
        "choices": [],
    },
    "ash_cultist_laugh": {
        "node_id": "ash_cultist_laugh",
        "speaker": "narrator",
        "npc_id": "",
        "text": "The dying man sees Maren and laughs through the blood. He knows her. He dies glad.",
        "choices": [],
    },
    "ash_confess": {
        "node_id": "ash_confess",
        "speaker": "princess",
        "npc_id": "princess",
        "text": "I paid Vexuragh to burn Greyhollow. My father's crime is in that coin. So is mine.",
        "choices": [
            {"choice_id": "ash_condemn", "text": "Then you burn with the hold.",
             "next_node": "", "effects": ["set_flag:ash_condemned"]},
            {"choice_id": "ash_hear_rest", "text": "Finish it. All of it.",
             "next_node": "", "effects": ["set_flag:ash_heard"]},
        ],
    },
    "ash_dragon_due": {
        "node_id": "ash_dragon_due",
        "speaker": "dragon",
        "npc_id": "dragon",
        "text": "The other half of the payment is the girl herself. Step aside, little oath.",
        "choices": [
            {"choice_id": "ash_stand", "text": "You collect nothing here.",
             "next_node": "", "effects": ["set_flag:ash_defied"]},
            {"choice_id": "ash_ask_price", "text": "Name the rest of the price.",
             "next_node": "", "effects": []},
        ],
    },
    "crown_summons": {
        "node_id": "crown_summons",
        "speaker": "princess",
        "npc_id": "princess",
        "text": "They came into my chamber with knives, Ser Kael. I want the assassins dead. Twice, if you can manage it.",
        "choices": [
            {"choice_id": "crown_swear", "text": "Once is what a sword does. I'll do it.",
             "next_node": "", "effects": ["set_flag:crown_swore"]},
            {"choice_id": "crown_doubt", "text": "Knives in a princess's room. Whose knives?",
             "next_node": "", "effects": ["set_flag:crown_doubted"]},
        ],
    },
    "crown_heir": {
        "node_id": "crown_heir",
        "speaker": "dragon",
        "npc_id": "dragon",
        "text": "The old king's soul is in this hide. Your princess poured the cup. The mage did the rest.",
        "choices": [
            {"choice_id": "crown_listen", "text": "Say that again. Slowly.",
             "next_node": "", "effects": ["set_flag:crown_listened"]},
            {"choice_id": "crown_deny", "text": "Dragons lie. Kings stay dead.",
             "next_node": "", "effects": []},
        ],
    },
    "crown_poison": {
        "node_id": "crown_poison",
        "speaker": "princess",
        "npc_id": "princess",
        "text": "Yes. I poisoned him. The court would have split, and I am better at ruling than grieving.",
        "choices": [
            {"choice_id": "crown_recoil", "text": "You made me kill my own men for that.",
             "next_node": "", "effects": ["set_flag:crown_angry"]},
            {"choice_id": "crown_why", "text": "Tell me why the dragon still has him.",
             "next_node": "", "effects": []},
        ],
    },
    "crown_offer": {
        "node_id": "crown_offer",
        "speaker": "princess",
        "npc_id": "princess",
        "text": "Finish the dragon and the truth with the same stroke. The kingdom fits your hand if you do.",
        "choices": [
            {"choice_id": "crown_refuse", "text": "I won't buy a crown with a lie.",
             "next_node": "", "effects": ["set_flag:crown_refused"]},
            {"choice_id": "crown_weigh", "text": "Let me look at the beast before I answer.",
             "next_node": "", "effects": []},
        ],
    },
    "ember_truce": {
        "node_id": "ember_truce",
        "speaker": "dragon",
        "npc_id": "dragon",
        "text": "Sheathe that, or lose the arm. The cult took my last egg, and your princess walked in after it.",
        "choices": [
            {"choice_id": "ember_truce_yes", "text": "A truce, then. Until the egg is out.",
             "next_node": "", "effects": ["set_flag:ember_agreed"]},
            {"choice_id": "ember_truce_no", "text": "I don't bargain with wyrms.",
             "next_node": "", "effects": []},
        ],
    },
    "ember_volunteer": {
        "node_id": "ember_volunteer",
        "speaker": "princess",
        "npc_id": "princess",
        "text": "Unchain me and you waste the hour. I came here to be the crown the egg hatches in.",
        "choices": [
            {"choice_id": "ember_beg", "text": "Come out. We can still leave.",
             "next_node": "", "effects": ["set_flag:ember_begged"]},
            {"choice_id": "ember_ask", "text": "What does the mountain get if you stay?",
             "next_node": "", "effects": []},
        ],
    },
    "ember_rite": {
        "node_id": "ember_rite",
        "speaker": "narrator",
        "npc_id": "",
        "text": "The scale drinks the altar's heat. The rite is plain: hatch the egg inside a living crown, and bind a god.",
        "choices": [],
    },
    "ember_last": {
        "node_id": "ember_last",
        "speaker": "princess",
        "npc_id": "princess",
        "text": "The rim is splitting. You carry the egg or you carry me. Your arms are not that long.",
        "choices": [
            {"choice_id": "ember_take_egg", "text": "The egg. The world doesn't get another god.",
             "next_node": "", "effects": ["set_flag:ember_chose_egg"]},
            {"choice_id": "ember_take_her", "text": "You. The egg can burn.",
             "next_node": "", "effects": ["set_flag:ember_chose_her"]},
        ],
    },
}


def _node_reaction(node_id, effects=()):
    node = NODES[node_id]
    return Reaction(
        speaker=node["speaker"],
        line=node["text"],
        node_id=node["node_id"],
        npc_id=node.get("npc_id") or "",
        choices=list(node.get("choices") or []),
        effects=list(effects),
    )


# First match wins. Specific story rules sit above the generic barks.
RULES = (
    # --- The Ashen Vow -------------------------------------------------
    Rule("NpcTalked", node_id="ash_hire", story="The Ashen Vow", beat=0, npc_id="princess"),
    Rule("FoeKilled", node_id="ash_cultist_laugh", story="The Ashen Vow", beat=2),
    Rule("NpcTalked", node_id="ash_confess", story="The Ashen Vow", beat=3, npc_id="princess"),
    Rule("EnteredRoom", node_id="ash_dragon_due", story="The Ashen Vow", beat=4, room_idx=4,
         effects=("dragon_here",)),
    Rule("Searched", speaker="narrator", story="The Ashen Vow", beat=1,
         target_kind="bones",
         line="A coin is wedged in the jaw. The dead man was paid to drive you this way."),

    # --- Crown of Cinders ----------------------------------------------
    Rule("NpcTalked", node_id="crown_summons", story="Crown of Cinders", beat=0, npc_id="princess"),
    Rule("EnteredRoom", node_id="crown_heir", story="Crown of Cinders", beat=2, room_idx=2,
         effects=("dragon_here",)),
    Rule("NpcTalked", node_id="crown_poison", story="Crown of Cinders", beat=3, npc_id="princess"),
    Rule("NpcTalked", node_id="crown_offer", story="Crown of Cinders", beat=4, npc_id="princess",
         room_idx=4),
    Rule("Searched", speaker="narrator", story="Crown of Cinders", beat=1,
         target_kind="chest",
         line="Under the linen: a palace seal still warm from a guard's throat."),

    # --- The Last Ember ------------------------------------------------
    Rule("EnteredRoom", speaker="dragon", story="The Last Ember", beat=0, room_idx=0,
         effects=("dragon_here",),
         line="Little knight. Sheathe that or lose the arm. I need you breathing."),
    Rule("NpcTalked", node_id="ember_truce", story="The Last Ember", beat=0, npc_id="dragon"),
    Rule("NpcTalked", node_id="ember_volunteer", story="The Last Ember", beat=2, npc_id="princess"),
    Rule("ItemUsed", node_id="ember_rite", story="The Last Ember", beat=3,
         item_id="scale_shard", target_id="r3_altar"),
    Rule("NpcTalked", node_id="ember_last", story="The Last Ember", beat=4, npc_id="princess",
         room_idx=4),
    Rule("Searched", speaker="narrator", story="The Last Ember", beat=1,
         line="The walls are chanting through the stone. The mountain likes the blood."),

    # --- any story: talk, enter, kill, item -----------------------------
    Rule("NpcTalked", speaker="princess", npc_id="princess",
         line="Say what you came to say, knight. I am already listening."),
    Rule("NpcTalked", speaker="dragon", npc_id="dragon",
         line="You clicked a god. Speak, before I remember I am hungry."),
    Rule("FoeKilled", speaker="narrator", foe_kind="dragon",
         line="Vexuragh hits the floor hard enough to crack it. The story flinches."),
    Rule("FoeKilled", speaker="narrator",
         line="The body drops. The room keeps the blood."),
    Rule("EnteredRoom", speaker="narrator",
         line="The place notices you. It does not welcome you."),
    Rule("PlayerDied", speaker="narrator",
         line="Kael wakes with dirt in his mouth. Dying is getting expensive."),
)


def _ctx_get(ctx, key, default=""):
    if isinstance(ctx, dict):
        return ctx.get(key, default)
    return getattr(ctx, key, default)


def rule_matches(rule, event, ctx):
    if rule.event_type != type(event).__name__:
        return False
    if rule.story and rule.story != _ctx_get(ctx, "title", ""):
        return False
    if rule.theme and rule.theme != _ctx_get(ctx, "theme", ""):
        return False
    if rule.beat >= 0 and rule.beat != _ctx_get(ctx, "beat", -1):
        return False
    room = getattr(event, "room_idx", None)
    if room is None:
        room = _ctx_get(ctx, "room_idx", -1)
    if rule.room_idx >= 0 and room != rule.room_idx:
        return False
    if rule.npc_id and getattr(event, "npc_id", "") != rule.npc_id:
        return False
    if rule.item_id and getattr(event, "item_id", "") != rule.item_id:
        return False
    if rule.target_kind:
        kind = getattr(event, "target_kind", None)
        if kind is None:
            kind = getattr(event, "kind", "")
        if kind != rule.target_kind:
            return False
    if rule.target_id:
        target = getattr(event, "target_id", None) or getattr(event, "hotspot_id", "")
        if target != rule.target_id:
            return False
    if rule.foe_kind and getattr(event, "kind", "") != rule.foe_kind:
        return False
    return True


def match_reaction(event, ctx):
    """First matching rule, or None. Choice follow-up is separate."""
    if isinstance(event, ChoicePicked):
        return follow_choice(event)
    for rule in RULES:
        if rule_matches(rule, event, ctx):
            if rule.node_id:
                return _node_reaction(rule.node_id, rule.effects)
            return Reaction(
                speaker=rule.speaker,
                line=rule.line,
                effects=list(rule.effects),
                npc_id=rule.npc_id,
            )
    return None


def follow_choice(event):
    """Resolve a picked choice into the next line, node, and effects."""
    node = NODES.get(getattr(event, "node_id", "") or "")
    if not node:
        return None
    chosen = None
    for choice in node.get("choices") or []:
        if choice.get("choice_id") == event.choice_id:
            chosen = choice
            break
    if chosen is None:
        # A director-authored option has no id. Still let the engine log it.
        return None
    effects = list(chosen.get("effects") or [])
    nxt = chosen.get("next_node") or ""
    if nxt and nxt in NODES:
        reaction = _node_reaction(nxt)
        reaction.effects = effects + list(reaction.effects)
        return reaction
    speaker = node.get("speaker") or "narrator"
    reply = {
        "ash_condemn": "Maren's mouth goes thin. She does not argue.",
        "ash_hear_rest": "Then hear it standing. I will not kneel for you.",
        "ash_defied": "Vexuragh's laugh is a stove door opening.",
        "ash_ask_price": "Everything you still call a vow.",
        "crown_swear": "Good. Start with the men who taught you the gate.",
        "crown_doubt": "Mine, if you must know. They were supposed to miss.",
        "crown_listen": "The dragon does not repeat itself. The stones do.",
        "crown_deny": "Then swing. The soul in me will still be wearing the crown.",
        "crown_recoil": "They were already dead the night they chose her.",
        "crown_why": "Because the mage loved him, and I was faster.",
        "crown_refuse": "Then be poor and correct. The tower will not care.",
        "crown_weigh": "Look fast. Beasts get impatient when they are kings.",
        "ember_truce_yes": "Wise. Hold the scale. It remembers the egg.",
        "ember_truce_no": "Then die curious. The cult will not offer twice.",
        "ember_beg": "I am not lost, Kael. I am busy.",
        "ember_ask": "A god that answers. We are short on those.",
        "ember_take_egg": "Then don't look back. I knew which one you'd pick.",
        "ember_take_her": "Sentimental. The mountain will punish you for it.",
    }.get(chosen["choice_id"], "")
    if not reply:
        return Reaction(speaker=speaker, line="", effects=effects, npc_id=node.get("npc_id") or "")
    return Reaction(
        speaker=speaker, line=reply, effects=effects, npc_id=node.get("npc_id") or "",
    )


def reaction_handled(reaction):
    return bool(reaction and (reaction.line or reaction.node_id or reaction.choices))
