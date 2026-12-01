"""Data-driven spritesheets.

A sheet is a uniform grid. A JSON file beside the PNG names each animation,
which row is which facing, how many frames count, and the playback rate.
Hand-made Pixelorama exports drop in under assets/sprites/overrides/ and
win over the generated sheets. See the README for the file format.

Walk frames advance by distance (stride), not by the clock, so the feet
stay planted when the actor speeds up or slows down.
"""
import json
import os

import pygame


REQUIRED_ANIM_KEYS = ("frames", "fps", "rows")


def parse_layout(data):
    """Validate and normalize a sheet layout dict. Raises ValueError."""
    if not isinstance(data, dict):
        raise ValueError("layout must be a JSON object")
    try:
        frame_w = int(data["frame_w"])
        frame_h = int(data["frame_h"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("frame_w and frame_h are required integers") from exc
    if frame_w < 1 or frame_h < 1:
        raise ValueError("frame size must be positive")
    anims_in = data.get("animations")
    if not isinstance(anims_in, dict) or not anims_in:
        raise ValueError("animations must be a non-empty object")
    animations = {}
    max_col = 0
    max_row = 0
    for name, spec in anims_in.items():
        if not isinstance(spec, dict):
            raise ValueError(f"animation {name} must be an object")
        for key in REQUIRED_ANIM_KEYS:
            if key not in spec:
                raise ValueError(f"animation {name} missing {key}")
        frames = int(spec["frames"])
        fps = float(spec["fps"])
        if frames < 1:
            raise ValueError(f"animation {name} needs at least one frame")
        if fps <= 0:
            raise ValueError(f"animation {name} fps must be positive")
        rows = spec["rows"]
        if not isinstance(rows, dict) or not rows:
            raise ValueError(f"animation {name} rows must name at least one direction")
        norm_rows = {}
        for direction, row in rows.items():
            row = int(row)
            if row < 0:
                raise ValueError(f"animation {name} row is negative")
            norm_rows[str(direction)] = row
            max_row = max(max_row, row)
        durations = spec.get("durations")
        if durations is not None:
            if len(durations) != frames:
                raise ValueError(f"animation {name} durations must match frames")
            durations = [float(d) for d in durations]
            if any(d < 0 for d in durations):
                raise ValueError(f"animation {name} has a negative duration")
        stride = spec.get("stride")
        if stride is not None:
            stride = float(stride)
            if stride <= 0:
                raise ValueError(f"animation {name} stride must be positive")
        impact = spec.get("impact_frame")
        if impact is not None:
            impact = int(impact)
            if impact < 0 or impact >= frames:
                raise ValueError(f"animation {name} impact_frame is outside the clip")
        animations[name] = {
            "frames": frames,
            "fps": fps,
            "rows": norm_rows,
            "durations": durations,
            "stride": stride,
            "loop": bool(spec.get("loop", name not in ("attack", "hurt", "slash", "stab", "play"))),
            "impact_frame": impact,
        }
        max_col = max(max_col, frames)
    pivot = data.get("pivot", [frame_w // 2, frame_h - 1])
    if not isinstance(pivot, (list, tuple)) or len(pivot) != 2:
        raise ValueError("pivot must be [x, y]")
    directions = [str(d) for d in data.get("directions", ["side"])]
    return {
        "name": str(data.get("name", "")),
        "frame_w": frame_w,
        "frame_h": frame_h,
        "pivot": [int(pivot[0]), int(pivot[1])],
        "directions": directions,
        "flip_side": bool(data.get("flip_side", True)),
        "columns": int(data.get("columns", max_col)),
        "animations": animations,
        "_max_row": max_row,
    }


def frame_index(elapsed, frame_count, fps=8, durations=None, loop=True):
    """Time-based frame. `durations` (seconds per frame) overrides uniform fps."""
    if frame_count <= 0:
        return 0
    if durations:
        spans = list(durations)[:frame_count]
        total = sum(spans)
        if total <= 0:
            return 0
        if loop:
            t = elapsed % total
        else:
            t = min(max(0.0, elapsed), total - 1e-9)
        acc = 0.0
        for i, span in enumerate(spans):
            acc += span
            if t < acc:
                return i
        return len(spans) - 1
    if fps <= 0:
        return 0
    i = int(elapsed * fps)
    if loop:
        return i % frame_count
    return min(max(0, i), frame_count - 1)


def walk_frame(distance, frame_count, stride):
    """Frame from pixels traveled. One `stride` is one full cycle."""
    if frame_count <= 0 or stride <= 0:
        return 0
    pos = distance % stride
    return int(pos / stride * frame_count) % frame_count


def anim_duration(spec):
    """Seconds for one play of an animation spec from parse_layout."""
    if spec.get("durations"):
        return float(sum(spec["durations"]))
    return spec["frames"] / spec["fps"]


def impact_time(spec):
    """Seconds from the start of a clip until its impact frame begins."""
    frame = spec.get("impact_frame")
    if frame is None:
        return 0.0
    frame = int(frame)
    durations = spec.get("durations")
    if durations:
        return float(sum(durations[:frame]))
    fps = spec.get("fps") or 1
    return frame / fps


def facing_from_delta(dx, dy, side_bias=1.15):
    """Return (direction, flip) from a movement delta.

    flip is 1 (face right) or -1 (face left) and only matters for side.
    Vertical motion wins when it clearly dominates, so a click up the
    path turns the character away from the camera. None if there is no
    movement.
    """
    if abs(dx) < 1e-6 and abs(dy) < 1e-6:
        return None
    if abs(dy) > abs(dx) * side_bias:
        return ("front" if dy > 0 else "back", 1)
    return ("side", 1 if dx >= 0 else -1)


class SpriteSet:
    """Sliced sheet plus its layout. Indexable for the old single-frame names."""

    _LEGACY = {
        "idle0": ("idle", 0, "side"),
        "idle": ("idle", 0, "side"),
        "idle1": ("idle", 1, "side"),
        "walk0": ("walk", 0, "side"),
        "walk1": ("walk", 4, "side"),
        "attack": ("attack", 1, "side"),
        "hurt": ("hurt", 0, "side"),
        "run0": ("walk", 0, "side"),
        "run1": ("walk", 4, "side"),
        "fly0": ("walk", 1, "side"),
        "fly1": ("walk", 3, "side"),
        "breathe": ("attack", 1, "side"),
    }

    def __init__(self, layout, columns):
        """`columns` is a list of rows, each a list of Surfaces."""
        self.layout = layout
        self.columns = columns
        self.frame_w = layout["frame_w"]
        self.frame_h = layout["frame_h"]
        self.pivot = (layout["pivot"][0], layout["pivot"][1])
        self.flip_side = layout["flip_side"]
        self.animations = layout["animations"]

    def has(self, name):
        return name in self.animations

    def spec(self, name):
        return self.animations[name]

    def direction(self, anim, facing):
        rows = self.animations[anim]["rows"]
        if facing in rows:
            return facing
        if "side" in rows:
            return "side"
        return next(iter(rows))

    def frame(self, anim, index, direction="side"):
        spec = self.animations[anim]
        direction = self.direction(anim, direction)
        row = spec["rows"][direction]
        count = spec["frames"]
        index = int(index) % count
        try:
            return self.columns[row][index]
        except IndexError as exc:
            raise ValueError(
                f"{self.layout.get('name', '?')} {anim} frame {index} "
                f"is outside the sheet (row {row})"
            ) from exc

    def __getitem__(self, key):
        anim, index, direction = self._LEGACY[key]
        if not self.has(anim):
            # wolf used to expose run frames; fall back to whatever cycles
            anim = "walk" if self.has("walk") else "idle"
        return self.frame(anim, index, direction)

    def get(self, key, default=None):
        try:
            return self[key]
        except (KeyError, ValueError):
            return default


def slice_sheet(surface, layout):
    """Cut a uniform grid. Raises ValueError if the PNG is shorter than the layout."""
    fw, fh = layout["frame_w"], layout["frame_h"]
    cols = surface.get_width() // fw
    rows = surface.get_height() // fh
    need_cols = max((spec["frames"] for spec in layout["animations"].values()), default=1)
    need_rows = layout["_max_row"] + 1
    if cols < need_cols or rows < need_rows:
        raise ValueError(
            f"sheet is {surface.get_width()}x{surface.get_height()} "
            f"({cols}x{rows} of {fw}x{fh}); layout needs {need_cols} columns "
            f"and {need_rows} rows"
        )
    grid = []
    for r in range(rows):
        grid.append([
            surface.subsurface(pygame.Rect(c * fw, r * fh, fw, fh)).copy()
            for c in range(cols)
        ])
    return SpriteSet(layout, grid)


def load_sprite(png_path, json_path):
    with open(json_path, encoding="utf-8") as handle:
        layout = parse_layout(json.load(handle))
    sheet = pygame.image.load(png_path)
    try:
        sheet = sheet.convert_alpha()
    except pygame.error:
        # Headless preview/tests have no display format yet. The raw
        # surface still slices; the game converts after set_mode.
        pass
    return slice_sheet(sheet, layout)


def resolve_sheet(name, assets_root):
    """Override PNG/JSON in sprites/overrides/ wins over the generated pair.

    A PNG without its own JSON keeps the generated layout, which is how a
    same-size Pixelorama sheet replaces the pixels without retyping metadata.
    """
    over_dir = os.path.join(assets_root, "sprites", "overrides")
    gen_png = os.path.join(assets_root, "sprites", name + ".png")
    gen_json = os.path.join(assets_root, "sprites", name + ".json")
    over_png = os.path.join(over_dir, name + ".png")
    over_json = os.path.join(over_dir, name + ".json")
    if os.path.exists(over_png):
        return over_png, over_json if os.path.exists(over_json) else gen_json
    return gen_png, gen_json
