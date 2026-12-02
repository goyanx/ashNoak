"""Local lines fire on the same call as the player's deed. No model."""
from game.events import (
    ChoicePicked, DialogueNodeReached, EnteredRoom, EventBus, FoeKilled,
    ItemUsed, NpcTalked,
)
from game.reactions import NODES, follow_choice, match_reaction
from game.state import WorldState


def _ctx(title, beat, room=0, theme="forest"):
    return {"title": title, "theme": theme, "beat": beat, "room_idx": room}


def test_talking_to_maren_reaches_the_hire_node_immediately():
    bus = EventBus()
    world = WorldState()
    spoken = []

    def on_world(event):
        world.apply_event(event)

    def on_react(event):
        reaction = match_reaction(event, _ctx("The Ashen Vow", 0))
        if reaction is None or not reaction.node_id:
            return
        spoken.append((reaction.speaker, reaction.line))
        if reaction.node_id not in world.reached_dialogue:
            bus.emit(DialogueNodeReached(reaction.node_id, reaction.speaker, reaction.npc_id))

    bus.subscribe(on_world)
    bus.subscribe(on_react)
    bus.emit(NpcTalked("princess", "Maren", 0, "Thornwood Road"))
    assert spoken and spoken[0][0] == "princess"
    assert "ash_hire" in world.reached_dialogue
    assert world.npcs["princess"]["talked"] is True
    assert NODES["ash_hire"]["choices"]


def test_item_use_on_the_altar_reaches_the_rite():
    reaction = match_reaction(
        ItemUsed("scale_shard", "Scale Shard", "r3_altar", "altar", 3),
        _ctx("The Last Ember", 3, room=3, theme="volcano"),
    )
    assert reaction is not None
    assert reaction.node_id == "ember_rite"
    assert "egg" in reaction.line.lower() or "altar" in reaction.line.lower() or "rite" in reaction.line.lower()
    missed = match_reaction(
        ItemUsed("scale_shard", "Scale Shard", "r2_altar", "altar", 2),
        _ctx("The Last Ember", 3, room=2, theme="volcano"),
    )
    assert missed is None or missed.node_id != "ember_rite"


def test_a_kill_and_a_room_entry_speak_at_once():
    kill = match_reaction(
        FoeKilled("cultist", 2, "a cultist"),
        _ctx("The Ashen Vow", 2, room=2),
    )
    assert kill.node_id == "ash_cultist_laugh"
    room = match_reaction(
        EnteredRoom(4, "Blackmere Clearing", "exterior", ()),
        _ctx("The Ashen Vow", 4, room=4),
    )
    assert room.node_id == "ash_dragon_due"
    assert "dragon_here" in room.effects
    generic = match_reaction(
        FoeKilled("wolf", 0, "a wolf"),
        _ctx("Crown of Cinders", 0, room=0, theme="castle"),
    )
    assert generic.line
    assert generic.node_id == ""


def test_a_choice_opens_the_next_node():
    event = ChoicePicked("ash_take_road", "Your coin spends. I walk.", "ash_hire")
    reaction = follow_choice(event)
    assert reaction.node_id == "ash_hire_terms"
    assert reaction.line
    assert "set_flag:ash_took_road" in reaction.effects
    world = WorldState()
    world.apply_event(DialogueNodeReached(reaction.node_id, reaction.speaker, reaction.npc_id))
    assert "ash_hire_terms" in world.reached_dialogue
