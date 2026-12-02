"""Beat gates. The engine refuses to skip a beat the player has not earned."""
from agent.storyforge import FALLBACK_STORIES, _valid_story
from game.state import WorldState
from game.story_rules import (
    advance_decision, as_beat, condition_met, default_rules, evaluate, fact_sheet,
    normalize_story,
)
from game.events import EnteredRoom, NpcTalked


def _state():
    return WorldState()


def test_condition_vocabulary():
    state = _state()
    state.flags.add("ash_hired")
    state.add_item("blood_coin", "Blood Coin", "warm")
    state.taken_items.add("guard_seal")
    state.used_items.add("scale_shard@r3_altar")
    state.reached_dialogue.add("ash_confess")
    state.counters["killed"] = 3
    state.counters["searched"] = 1
    state.visited_rooms.add(4)
    state.npcs["princess"] = {"talked": True, "talked_nodes": [], "mood": "neutral", "bond": 0}

    assert condition_met("flag:ash_hired", state)
    assert not condition_met("flag:missing", state)
    assert condition_met("has_item:blood_coin", state)
    assert condition_met("taken:guard_seal", state)
    assert condition_met("used:scale_shard@r3_altar", state)
    assert condition_met("dialogue:ash_confess", state)
    assert condition_met("killed>=3", state)
    assert not condition_met("killed>=4", state)
    assert condition_met("searched>=1", state)
    assert condition_met("visited:4", state)
    assert not condition_met("visited:5", state)
    assert condition_met("npc_talked:princess", state)
    assert not condition_met("npc_talked:dragon", state)
    assert not condition_met("made_up:thing", state)


def test_beat_gates_on_the_deeds_not_the_event_object():
    state = _state()
    beat = {
        "text": "Talk.",
        "requires": ["npc_talked:princess", "dialogue:ash_hire"],
        "on_complete": ["unlock_room"],
    }
    event = NpcTalked("princess", "Maren", 0, "Road")
    assert evaluate(event, state, beat) is False
    state.npcs["princess"] = {"talked": True, "talked_nodes": [], "mood": "neutral", "bond": 0}
    state.reached_dialogue.add("ash_hire")
    assert evaluate(EnteredRoom(0, "Road", "exterior"), state, beat) is True


def test_advance_is_refused_while_requirements_are_open():
    state = _state()
    beat = as_beat({
        "text": "Search the bones.",
        "requires": ["flag:ash_hired", "flag:searched_r1_bones"],
        "on_complete": ["unlock_room", "set_flag:ash_ambush"],
    }, 1)
    allowed, missing = advance_decision(state, beat)
    assert allowed is False
    assert "flag:ash_hired" in missing
    assert "flag:searched_r1_bones" in missing
    state.flags.update({"ash_hired", "searched_r1_bones"})
    allowed, missing = advance_decision(state, beat)
    assert allowed is True
    assert missing == []


def test_plain_string_beats_receive_real_gates():
    spec = as_beat("Maren hires the knight.", 0)
    assert spec["text"] == "Maren hires the knight."
    assert spec["requires"] == list(default_rules(0)["requires"])
    assert "unlock_room" in spec["on_complete"]


def test_invalid_model_conditions_fall_back():
    story = _valid_story({
        "title": "A Test Oath",
        "promise": "Someone is lying.",
        "payoff": "The lie breaks.",
        "theme": "castle",
        "dragon_role": "tragic",
        "beats": [
            {"text": "The gate opens.", "requires": ["win_the_game"], "on_complete": ["explode"]},
            "The hall is searched.",
            "Blood answers.",
            "A deeper room.",
            "The last fight.",
        ],
        "opening_lines": [{"speaker": "narrator", "text": "Midnight."}],
    })
    assert story is not None
    assert story["beats"][0]["requires"] == list(default_rules(0)["requires"])
    assert story["beats"][0]["text"] == "The gate opens."
    assert story["beats"][1]["requires"] == list(default_rules(1)["requires"])
    assert all(beat["requires"] for beat in story["beats"])


def test_fallback_stories_gate_on_deeds():
    generic = [list(default_rules(i)["requires"]) for i in range(5)]
    assert len(FALLBACK_STORIES) == 3
    for story in FALLBACK_STORIES:
        normalized = normalize_story(story)
        assert len(normalized["beats"]) == 5
        assert normalized["items"]
        for index, beat in enumerate(normalized["beats"]):
            assert beat["text"]
            assert beat["objective"]
            assert beat["requires"]
            assert beat["requires"] != generic[index]
            allowed, missing = advance_decision(WorldState(), beat)
            assert allowed is False
            assert missing


def test_fact_sheet_keeps_inventory_ids_and_open_gates():
    state = _state()
    state.flags.add("ash_hired")
    state.add_item("blood_coin", "Blood Coin", "from a dead man's teeth")
    state.reached_dialogue.add("ash_hire")
    story = normalize_story(FALLBACK_STORIES[0])
    sheet = fact_sheet(state, story, 1)
    assert "blood_coin" in sheet
    assert "ash_hired" in sheet
    assert "Still needed:" in sheet
    assert "ash_hire" in sheet
