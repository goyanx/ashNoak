"""Headless play: room, talk, dialogue, item, fight, beat. No live model."""
import json
import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame

from agent.storyforge import FALLBACK_STORIES
from game.engine import SAVE_PATH, Game
from game.events import ChoicePicked


class _Quiet:
    """Director client that never leaves the machine."""

    def __init__(self):
        self.calls = []
        self.last_error = None
        self.last_diag = {}
        self.preferred = "quiet"
        self._model = "quiet"

    def chat(self, messages, **kwargs):
        self.calls.append(messages)
        self.last_diag = {"model": "quiet", "raw": "[]", "latency_ms": 1, "error": None}
        return "[]"

    def available(self):
        return False

    def resolve_model(self):
        return None

    def startup_error(self):
        return None


def _hotspot(game, kind):
    for spot in game.stage.room.hotspots:
        if spot.kind == kind:
            return spot
    raise AssertionError(kind)


def test_headless_story_walks_the_ashen_vow():
    game = Game()
    quiet = _Quiet()
    game.client = quiet
    game.director.client = quiet
    try:
        game.start_story(FALLBACK_STORIES[0])
        assert 0 in game.world.visited_rooms
        assert game.beat == 0

        game.dispatch({"tool": "advance_beat", "args": {}})
        assert game.beat == 0
        blob = " ".join(line[1] for line in ([game.dialogue.current] if game.dialogue.current else []))
        blob += " ".join(item[1] for item in game.dialogue.queue)
        assert "Still needed" in blob

        game.execute(("npc", "princess"))
        assert "ash_hire" in game.world.reached_dialogue
        assert game.beat == 1
        assert game.choices.open
        assert game.choices.last_id is None
        picked = game.choices.options[0]
        game.choices.last_id = game.choices.ids[0]
        game.choices.open = False
        game._emit(ChoicePicked(game.choices.last_id, picked, "ash_hire"))
        assert "ash_hire_terms" in game.world.reached_dialogue or "ash_took_road" in game.world.flags

        assert game.stage.unlocked >= 2
        game.try_exit(1)
        assert game.stage.current == 1
        bones = _hotspot(game, "bones")
        game.execute(("hotspot", bones))
        assert "searched_r1_bones" in game.world.flags

        foe = game.spawn_foe("raider")
        foe.hp = 1
        game._land_strike({"foe": foe, "kind": "slash", "facing": 1, "dmg": 5})
        assert foe.dead
        assert game.beat == 2
        assert game.world.counters["killed"] >= 1

        cultist = game.spawn_foe("cultist")
        cultist.hp = 1
        game._land_strike({"foe": cultist, "kind": "slash", "facing": 1, "dmg": 5})
        assert "ash_cultist_laugh" in game.world.reached_dialogue
        assert game.beat == 3
        assert game.player.has_item("blood_coin")

        game.selected_item = 0
        other = next(h for h in game.stage.room.hotspots if h.kind != "altar")
        game.item_grace.cancel()
        game.execute(("hotspot", other))
        assert game.item_grace.pending is not None
        assert any(item.startswith("blood_coin@") for item in game.world.used_items)

        game.execute(("npc", "princess"))
        assert "ash_confess" in game.world.reached_dialogue
        assert game.beat == 4

        for _ in range(6):
            if game.stage.current >= 4:
                break
            before = game.stage.current
            game.try_exit(1)
            if game.stage.current == before:
                break
        assert game.stage.current == 4
        assert "ash_dragon_due" in game.world.reached_dialogue
        assert game.beat == 5
        assert game.dragon_room == 4 or game.objective["kind"] in ("slay_dragon", "talk_dragon")

        game.mouse = (10, 10)
        game.update_play(0.016, False, False)
        game.update_snapshot([])
        assert "Still needed" in game.fact_text or "Current objective" in game.fact_text
        assert "Flags:" in game.fact_text

        game.save_game()
        with open(SAVE_PATH, encoding="utf-8") as handle:
            saved = json.load(handle)
        assert "world" in saved
        assert saved["world"]["state_version"] >= 1
        assert game.load_game() is True
        assert "ash_confess" in game.world.reached_dialogue
    finally:
        game.director.stop()
        pygame.display.quit()
