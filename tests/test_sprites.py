"""Sheet layouts and animation timing. No Ollama, no full game window."""
import json
import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import pygame
import pytest

pygame.init()

from game.actors import Actor
from game.spritekit import (
    facing_from_delta, frame_index, load_sprite, parse_layout, resolve_sheet,
    slice_sheet, walk_frame,
)


def _layout(**overrides):
    data = {
        "name": "test",
        "frame_w": 4,
        "frame_h": 4,
        "pivot": [2, 3],
        "directions": ["side", "front"],
        "flip_side": True,
        "animations": {
            "idle": {"frames": 2, "fps": 4, "rows": {"side": 0, "front": 1},
                     "durations": [0.5, 0.25]},
            "walk": {"frames": 2, "fps": 8, "stride": 10, "rows": {"side": 2}},
            "attack": {"frames": 2, "fps": 10, "rows": {"side": 3}, "loop": False},
        },
    }
    data.update(overrides)
    return data


def _paint(layout):
    """Unique color per cell so a slice can be identified."""
    fw, fh = layout["frame_w"], layout["frame_h"]
    cols, rows = 4, 4
    surf = pygame.Surface((fw * cols, fh * rows), pygame.SRCALPHA)
    for r in range(rows):
        for c in range(cols):
            color = (20 + c * 40, 30 + r * 40, 80, 255)
            pygame.draw.rect(surf, color, (c * fw, r * fh, fw, fh))
    return surf


def test_parse_layout_normalizes_and_rejects_bad_input():
    layout = parse_layout(_layout())
    assert layout["frame_w"] == 4
    assert layout["animations"]["walk"]["stride"] == 10
    assert layout["animations"]["idle"]["durations"] == [0.5, 0.25]
    assert layout["animations"]["attack"]["loop"] is False
    with pytest.raises(ValueError):
        parse_layout({})
    with pytest.raises(ValueError):
        parse_layout(_layout(animations={"idle": {"frames": 2, "fps": 4, "rows": {}}}))
    with pytest.raises(ValueError):
        bad = _layout()
        bad["animations"]["idle"]["durations"] = [0.1]
        parse_layout(bad)


def test_slice_reads_the_row_for_each_direction():
    raw = _layout()
    layout = parse_layout(raw)
    sprite = slice_sheet(_paint(layout), layout)
    side = sprite.frame("idle", 0, "side")
    front = sprite.frame("idle", 0, "front")
    assert side.get_at((0, 0)) != front.get_at((0, 0))
    assert sprite.frame("walk", 1, "front").get_at((0, 0)) == sprite.frame("walk", 1, "side").get_at((0, 0))
    assert sprite["idle0"].get_at((0, 0)) == side.get_at((0, 0))
    with pytest.raises(ValueError):
        short = pygame.Surface((4, 4), pygame.SRCALPHA)
        slice_sheet(short, layout)


def test_frame_index_uses_fps_or_durations():
    assert frame_index(0.0, 4, fps=8) == 0
    assert frame_index(0.25, 4, fps=8) == 2
    assert frame_index(1.0, 4, fps=8, loop=False) == 3
    assert frame_index(0.0, 3, durations=[0.5, 0.5, 1.0]) == 0
    assert frame_index(0.5, 3, durations=[0.5, 0.5, 1.0]) == 1
    assert frame_index(1.0, 3, durations=[0.5, 0.5, 1.0]) == 2
    assert frame_index(2.0, 3, durations=[0.5, 0.5, 1.0], loop=True) == 0
    assert frame_index(5.0, 3, durations=[0.5, 0.5, 1.0], loop=False) == 2


def test_walk_frame_follows_stride_not_the_clock():
    assert walk_frame(0, 8, 40) == 0
    assert walk_frame(40, 8, 40) == 0
    assert walk_frame(80.5, 8, 40) == 0
    assert walk_frame(20, 8, 40) == 4
    assert walk_frame(5, 8, 40) == 1


def test_facing_from_movement():
    assert facing_from_delta(5, 0) == ("side", 1)
    assert facing_from_delta(-3, 1) == ("side", -1)
    assert facing_from_delta(1, 10) == ("front", 1)
    assert facing_from_delta(2, -12) == ("back", 1)
    assert facing_from_delta(0, 0) is None


def test_override_png_wins_over_the_generated_sheet(tmp_path):
    root = tmp_path
    for folder in ("sprites", os.path.join("sprites", "overrides")):
        os.makedirs(os.path.join(root, folder))
    open(os.path.join(root, "sprites", "knight.png"), "w").close()
    open(os.path.join(root, "sprites", "knight.json"), "w").close()
    png, meta = resolve_sheet("knight", root)
    assert png.endswith(os.path.join("sprites", "knight.png"))
    assert meta.endswith("knight.json")
    over_png = os.path.join(root, "sprites", "overrides", "knight.png")
    open(over_png, "w").close()
    png, meta = resolve_sheet("knight", root)
    assert png == over_png
    assert meta.endswith(os.path.join("sprites", "knight.json"))
    over_json = os.path.join(root, "sprites", "overrides", "knight.json")
    open(over_json, "w").close()
    _, meta = resolve_sheet("knight", root)
    assert meta == over_json


def test_actor_walk_and_talk_use_the_sheet():
    raw = _layout()
    layout = parse_layout(raw)
    sprite = slice_sheet(_paint(layout), layout)
    actor = Actor(sprite, 40, 130)
    actor.speed = 100
    actor.anim_t = 0
    assert actor.current_frame().get_at((0, 0)) == sprite.frame("idle", 0, "side").get_at((0, 0))
    actor.set_target(60, 130)
    actor.update(0.05)  # 5px of a 10px stride, 2 frames -> frame 1
    assert actor.direction == "side"
    assert actor.facing == 1
    assert actor.current_frame().get_at((0, 0)) == sprite.frame("walk", 1, "side").get_at((0, 0))
    actor.set_target(actor.x, 150)
    actor.update(0.2)
    assert actor.direction == "front"
    actor.stop()
    actor.talking = False
    assert actor.current_frame().get_at((0, 0)) == sprite.frame("idle", 0, "front").get_at((0, 0))


def test_shipped_knight_sheet_matches_its_layout():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    png = os.path.join(root, "assets", "sprites", "knight.png")
    meta = os.path.join(root, "assets", "sprites", "knight.json")
    if not (os.path.exists(png) and os.path.exists(meta)):
        pytest.skip("knight sheet not generated")
    sprite = load_sprite(png, meta)
    assert sprite.frame_w == 32 and sprite.frame_h == 48
    assert sprite.spec("walk")["frames"] == 8
    assert sprite.spec("walk")["stride"] == 40
    assert "front" in sprite.spec("idle")["rows"]
    assert "back" in sprite.spec("walk")["rows"]
    # a real frame is not empty
    frame = sprite.frame("walk", 0, "side")
    assert frame.get_bounding_rect().width > 8
