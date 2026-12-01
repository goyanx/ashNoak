"""Romance, combat, and room-override sheets. No network."""
import os
import random

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame

pygame.init()

from agent.storyforge import FALLBACK_STORIES
from game.actors import Player
from game.assets import load_cutscene, prop_image_path, room_background_path
from game.engine import Game
from game.rooms import layout_props
from game.settings import ASSETS
from game.spritekit import anim_duration, impact_time


def _black(surface):
    for y in range(surface.get_height()):
        for x in range(surface.get_width()):
            color = surface.get_at((x, y))
            if (color.r, color.g, color.b, color.a) != (0, 0, 0, 255):
                return False
    return True


def test_romance_sheets_load_and_bed_ends_black():
    kiss = load_cutscene("kiss", ASSETS)
    bed = load_cutscene("bed_scene", ASSETS)
    assert kiss.frame_w == 64 and kiss.frame_h == 64
    assert kiss.pivot == (32, 63)
    assert kiss.spec("play")["frames"] == 8
    assert kiss.spec("play")["loop"] is False
    assert abs(anim_duration(kiss.spec("play")) - 4.15) < 0.02
    assert bed.frame_w == 192 and bed.frame_h == 120
    assert bed.pivot == (96, 119)
    assert bed.spec("play")["frames"] == 10
    last = bed.frame("play", 9, "side")
    assert _black(last)


def test_combat_sheets_fit_and_mark_impact():
    combat = load_cutscene("knight_combat", ASSETS)
    blood = load_cutscene("blood_hit", ASSETS)
    assert combat.frame_w == 64 and combat.frame_h == 48
    assert combat.pivot == (32, 47)
    assert combat.flip_side is True
    for name in ("slash", "stab"):
        spec = combat.spec(name)
        assert spec["frames"] == 8
        assert spec["impact_frame"] == 4
        assert impact_time(spec) == sum(spec["durations"][:4])
        frame = combat.frame(name, 0, "side")
        assert frame.get_width() == 64 and frame.get_height() == 48
    assert blood.frame_w == 32 and blood.frame_h == 32
    assert blood.pivot == (14, 18)
    assert blood.spec("slash")["frames"] == 6
    assert blood.spec("stab")["frames"] == 6
    # the grid is wide enough for every frame of both rows
    slash = combat.frame("slash", 7, "side")
    stab = combat.frame("stab", 7, "side")
    assert slash.get_bounding_rect().width > 8
    assert stab.get_bounding_rect().width > 8


def test_player_slash_uses_combat_sheet_timing():
    from game.spritekit import load_sprite, resolve_sheet
    png, meta = resolve_sheet("knight", ASSETS)
    body = load_sprite(png, meta)
    combat = load_cutscene("knight_combat", ASSETS)
    player = Player(body, 80, 140)
    player.combat = combat
    player.begin_attack("slash")
    assert abs(player.attack_total - anim_duration(combat.spec("slash"))) < 1e-6
    frame = player.current_frame()
    assert frame.get_size() == (64, 48)
    player.facing = -1
    player.direction = "side"
    img, flipped = player._blit_image()
    assert flipped
    assert img.get_size() == (64, 48)


def test_background_and_prop_overrides_and_spacing():
    bg = room_background_path("forest", 0, ASSETS)
    assert bg.endswith(os.path.join("backgrounds", "overrides", "rooms", "forest_0.png"))
    assert os.path.exists(bg)
    assert room_background_path("castle", 5, ASSETS).endswith("castle_5.png")
    assert room_background_path("volcano", 3, ASSETS).endswith(
        os.path.join("overrides", "rooms", "volcano_3.png"))
    prop = prop_image_path("bookshelf", ASSETS)
    assert prop.endswith(os.path.join("overrides", "props", "bookshelf.png"))
    assert os.path.exists(prop)
    missing = room_background_path("forest", 0, os.path.join(ASSETS, "no-such-root"))
    assert missing.endswith(os.path.join("backgrounds", "rooms", "forest_0.png"))

    class Img:
        def __init__(self, w):
            self._w = w

        def get_width(self):
            return self._w

    images = {"bed": Img(54), "door": Img(35), "huge": Img(400), "bones": Img(26)}
    placed = layout_props(
        ["bed", "door", "huge", "bones"], images, random.Random(1))
    kinds = [kind for kind, _x, _y in placed]
    assert kinds == ["bed", "door", "bones"]
    assert placed[0][1] == 40 + 54 // 2
    # door starts after bed's width plus the 8px gap, and stands at the wall
    assert placed[1][1] == 40 + 54 + 8 + 35 // 2
    assert 124 <= placed[1][2] <= 132
    assert 128 <= placed[2][2] <= 152
    rights = []
    left = 40
    for kind, center, _y in placed:
        w = images[kind].get_width()
        assert center == left + w // 2
        assert left >= 40 and left + w <= 280
        rights.append(left + w)
        left = left + w + 8


def test_intimacy_refused_in_combat_then_two_acts():
    game = Game()
    try:
        game.start_story(FALLBACK_STORIES[0])
        game.director.stop()
        game.spawn_foe("raider")
        game.start_intimacy({"partner": "princess", "text": ""})
        assert game.scene is None
        game.foes[game.stage.current] = []
        game.start_intimacy({"partner": "maren"})
        assert game.scene is not None
        assert game.scene["showing"] == "kiss"
        assert game.scene["kiss_only"] is False
        game.draw_intimacy(game.screen)
        assert game.scene["showing"] == "kiss"
        game.update_intimacy(game.scene["kiss_len"] + 0.05)
        assert game.scene["act"] == "bed"
        game.draw_intimacy(game.screen)
        assert game.scene["showing"] == "bed"
        game.dialogue.queue.clear()
        game.dialogue.current = None
        game.update_intimacy(game.scene["bed_len"] + 0.05)
        assert game.scene is None
        assert game.bond == 1
        assert game.player.hp == min(game.player.max_hp, 10 + 2)
    finally:
        game.director.stop()
        pygame.display.quit()
