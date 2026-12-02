"""Event bus, world truth, and save compatibility. No pygame, no model."""
from game.events import (
    ChoicePicked, EnteredRoom, EventBus, FlagSet, FoeKilled, ItemGiven,
    ItemTaken, ItemUsed, NpcTalked, DialogueNodeReached, Searched,
)
from game.state import WorldState, world_from_save


def test_bus_runs_subscribers_in_order():
    bus = EventBus()
    seen = []
    bus.subscribe(lambda ev: seen.append(("a", ev.room_idx)))
    bus.subscribe(lambda ev: seen.append(("b", ev.room_name)))
    bus.emit(EnteredRoom(2, "Crypt", "crypt", ("altar",)))
    assert seen == [("a", 2), ("b", "Crypt")]
    assert "altar" in EnteredRoom(2, "Crypt", "crypt", ("altar",)).to_log_line()


def test_nested_emit_finishes_before_the_outer_subscriber_continues():
    bus = EventBus()
    order = []

    def outer(ev):
        order.append("outer-before")
        if isinstance(ev, EnteredRoom):
            bus.emit(FlagSet("inside"))
        order.append(("depth", bus.depth, type(ev).__name__))

    bus.subscribe(outer)
    bus.emit(EnteredRoom(0, "Road", "exterior"))
    assert order == [
        "outer-before",
        "outer-before",
        ("depth", 2, "FlagSet"),
        ("depth", 1, "EnteredRoom"),
    ]


def test_world_tracks_deeds_and_version():
    world = WorldState()
    assert world.state_version == 0
    world.apply_event(EnteredRoom(1, "Hall", "hall", ()))
    world.apply_event(Searched("r1_bones", "bones", 1, "Hall", 1))
    world.apply_event(ItemGiven("blood_coin", "Blood Coin", "warm"))
    world.apply_event(ItemUsed("blood_coin", "Blood Coin", "r1_altar", "altar", 1))
    world.apply_event(NpcTalked("princess", "Maren", 1, "Hall"))
    world.apply_event(DialogueNodeReached("ash_hire", "princess", "princess"))
    world.apply_event(ChoicePicked("ash_take_road", "I walk.", "ash_hire"))
    world.apply_event(FoeKilled("cultist", 1, "a cultist"))
    world.apply_event(FlagSet("ash_hired"))
    world.apply_event(ItemTaken("blood_coin", "Blood Coin"))

    assert 1 in world.visited_rooms
    assert world.counters["searched"] == 1
    assert world.counters["killed"] == 1
    assert world.hotspots["r1_bones"]["searched"] is True
    assert world.has_item("blood_coin") is False
    assert "blood_coin" in world.taken_items
    assert "blood_coin@r1_altar" in world.used_items
    assert world.npcs["princess"]["talked"] is True
    assert "ash_hire" in world.npcs["princess"]["talked_nodes"]
    assert "ash_hire" in world.reached_dialogue
    assert "ash_hired" in world.flags
    assert world.state_version > 0


def test_save_round_trip():
    world = WorldState()
    world.apply_event(EnteredRoom(3, "Tower", "hall", ()))
    world.apply_event(ItemGiven("guard_seal", "Guard Seal", "still warm"))
    world.set_flag("crown_sworn")
    world.npcs["princess"] = {
        "talked": True, "talked_nodes": ["crown_summons"], "mood": "sharp", "bond": 1,
    }
    restored = WorldState.from_dict(world.to_dict())
    assert restored.to_dict() == world.to_dict()


def test_legacy_save_without_a_world_block():
    legacy = {
        "current": 2,
        "deaths": 1,
        "bond": 2,
        "talked": ["princess"],
        "player": {
            "kills": 4,
            "inventory": [{"name": "Locket", "desc": "warm metal"}],
        },
        "hotspot_uses": {"0": [1, 0], "1": [2]},
    }
    world = world_from_save(legacy)
    assert world.has_item("locket")
    assert world.inventory[0]["name"] == "Locket"
    assert world.counters["killed"] == 4
    assert world.counters["searched"] == 3
    assert 2 in world.visited_rooms
    assert world.npcs["princess"]["talked"] is True
    assert world.npcs["princess"]["bond"] == 2
    assert world.counters["deaths"] == 1
    assert world.state_version == 0


def test_modern_save_prefers_the_world_block():
    payload = {"world": {"flags": ["hired"], "state_version": 7, "visited_rooms": [0, 1]}}
    world = world_from_save(payload)
    assert "hired" in world.flags
    assert world.state_version == 7
    assert world.visited_rooms == {0, 1}


def test_log_lines_name_the_deed():
    line = ItemUsed("scale_shard", "Scale Shard", "r3_altar", "altar", 3).to_log_line()
    assert "scale_shard" in line and "r3_altar" in line
    assert "Dialogue" in DialogueNodeReached("ash_confess", "princess", "princess").to_log_line()
    assert ChoicePicked("ash_hear_rest", "Finish it.", "ash_confess").to_log_line().startswith("Kael chose")
