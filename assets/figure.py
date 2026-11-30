"""Procedural cast at the new sheet size.

Humanoids are 32x48 with side, front and back. The dragon and the wolf
are their own silhouettes, not recolors of the knight. Each build writes
a PNG grid plus the JSON layout the loader expects, so Pixelorama can
replace either file later.

Frames are drawn facing right. The game flips the side view for left.
"""
import json
import math
import os

import pygame

OUTLINE = (16, 12, 22, 255)

HUMANS = {
    "knight": {
        "frame": (32, 48),
        "skin": (228, 176, 132), "skin_d": (186, 132, 96),
        "main": (154, 166, 184), "main_d": (96, 106, 124),
        "trim": (212, 164, 48), "accent": (176, 36, 40),
        "boot": (46, 38, 46), "metal": (220, 226, 234),
        "cloth": (132, 36, 42), "hair": (90, 62, 40),
        "eye": (28, 24, 32),
        "kind": "knight",
    },
    "princess": {
        "frame": (32, 48),
        "skin": (232, 186, 146), "skin_d": (196, 140, 108),
        "main": (176, 64, 122), "main_d": (124, 40, 86),
        "trim": (216, 176, 64), "accent": (232, 196, 110),
        "boot": (54, 40, 48), "metal": (230, 210, 140),
        "cloth": (176, 64, 122), "hair": (214, 176, 78),
        "eye": (48, 36, 40),
        "kind": "princess",
    },
    "raider": {
        "frame": (32, 48),
        "skin": (196, 140, 102), "skin_d": (150, 96, 70),
        "main": (122, 86, 58), "main_d": (74, 52, 36),
        "trim": (90, 86, 80), "accent": (70, 48, 36),
        "boot": (42, 32, 28), "metal": (168, 164, 156),
        "cloth": (96, 40, 36), "hair": (60, 42, 32),
        "eye": (40, 16, 16),
        "kind": "raider",
    },
    "cultist": {
        "frame": (32, 48),
        "skin": (198, 190, 186), "skin_d": (150, 140, 146),
        "main": (92, 52, 122), "main_d": (52, 28, 72),
        "trim": (186, 48, 56), "accent": (120, 210, 130),
        "boot": (36, 28, 44), "metal": (180, 170, 150),
        "cloth": (92, 52, 122), "hair": (40, 28, 48),
        "eye": (210, 60, 70),
        "kind": "cultist",
    },
}

# Eight-frame walk, near leg then far leg, as (x offset from hip, foot y).
# Frame 0 and 4 are the contacts; 2 and 6 are the passing poses.
WALK8 = [
    (8, 46, -7, 46, 0),
    (6, 46, -3, 44, 1),
    (1, 46, 1, 41, 0),
    (-4, 43, 6, 44, -1),
    (-7, 46, 8, 46, 0),
    (-3, 46, 6, 44, 1),
    (0, 46, 1, 41, 0),
    (5, 44, -5, 43, -1),
]


def _surf(w, h):
    return pygame.Surface((w, h), pygame.SRCALPHA)


def _line(surf, color, a, b, width):
    pygame.draw.line(surf, color, a, b, width)
    r = max(1, width // 2)
    pygame.draw.circle(surf, color, (int(a[0]), int(a[1])), r)
    pygame.draw.circle(surf, color, (int(b[0]), int(b[1])), r)


def _limb(surf, color, shade, a, b, bend, width):
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    mag = max(1.0, math.hypot(dx, dy))
    mx, my = (ax + bx) / 2, (ay + by) / 2
    kx = mx + (-dy / mag) * bend
    ky = my + (dx / mag) * bend
    knee = (int(kx), int(ky))
    _line(surf, shade, (int(ax) + 1, int(ay) + 1), (knee[0] + 1, knee[1] + 1), width)
    _line(surf, shade, (knee[0] + 1, knee[1] + 1), (int(bx) + 1, int(by) + 1), width)
    _line(surf, color, (int(ax), int(ay)), knee, width)
    _line(surf, color, knee, (int(bx), int(by)), width)


def _outline(surf):
    """One-pixel outline just outside the filled pixels, clipped to the frame."""
    mask = pygame.mask.from_surface(surf, 80)
    sil = mask.to_surface(setcolor=OUTLINE, unsetcolor=(0, 0, 0, 0))
    out = _surf(*surf.get_size())
    for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        out.blit(sil, (dx, dy))
    out.blit(surf, (0, 0))
    return out


def _boot(surf, style, x, y):
    pygame.draw.rect(surf, style["boot"], (x - 2, y - 3, 5, 4))
    pygame.draw.rect(surf, style["main_d"], (x - 2, y - 3, 5, 1))


def _head_side(surf, style, hx, hy, pose):
    kind = style["kind"]
    skin, skin_d = style["skin"], style["skin_d"]
    if kind == "princess":
        pygame.draw.ellipse(surf, style["hair"], (hx - 7, hy - 8, 14, 16))
        pygame.draw.rect(surf, style["hair"], (hx + 2, hy - 2, 4, 12))
    pygame.draw.ellipse(surf, skin_d, (hx - 4, hy - 5, 10, 11))
    pygame.draw.ellipse(surf, skin, (hx - 5, hy - 6, 10, 10))
    if kind == "knight":
        pygame.draw.rect(surf, style["main"], (hx - 6, hy - 8, 12, 6))
        pygame.draw.rect(surf, style["main_d"], (hx - 6, hy - 3, 12, 2))
        pygame.draw.rect(surf, style["trim"], (hx - 6, hy - 3, 12, 1))
        pygame.draw.polygon(surf, style["accent"], [(hx - 2, hy - 8), (hx + 1, hy - 14), (hx + 3, hy - 8)])
        pygame.draw.rect(surf, style["main_d"], (hx + 3, hy - 2, 3, 5))
    elif kind == "raider":
        pygame.draw.polygon(surf, style["main_d"], [(hx - 6, hy + 1), (hx - 1, hy - 10), (hx + 6, hy + 1)])
        pygame.draw.rect(surf, style["accent"], (hx - 5, hy - 1, 10, 3))
    elif kind == "cultist":
        pygame.draw.polygon(surf, style["main_d"], [(hx - 7, hy + 2), (hx, hy - 12), (hx + 7, hy + 2)])
        pygame.draw.rect(surf, style["trim"], (hx - 2, hy - 1, 2, 3))
    elif kind == "princess":
        pygame.draw.rect(surf, style["trim"], (hx - 4, hy - 7, 8, 2))
    if pose.get("blink"):
        pygame.draw.line(surf, style["eye"], (hx + 2, hy - 1), (hx + 5, hy - 1))
    else:
        surf.set_at((hx + 3, hy - 1), style["eye"])
        surf.set_at((hx + 4, hy - 1), (250, 246, 240))
    if pose.get("mouth"):
        pygame.draw.rect(surf, (120, 48, 52), (hx + 2, hy + 2, 3, 2))
    else:
        surf.set_at((hx + 3, hy + 2), skin_d)


def _head_front(surf, style, hx, hy, pose, back=False):
    kind = style["kind"]
    if kind == "princess":
        pygame.draw.ellipse(surf, style["hair"], (hx - 8, hy - 9, 16, 16))
    if kind in ("raider", "cultist") or (kind == "knight" and back):
        top = hy - (12 if kind == "cultist" else 9)
        color = style["main_d"] if kind != "knight" else style["main"]
        pygame.draw.polygon(surf, color, [(hx - 8, hy + 2), (hx, top), (hx + 8, hy + 2)])
        if kind == "knight":
            pygame.draw.polygon(surf, style["accent"], [(hx - 2, top + 2), (hx, top - 4), (hx + 2, top + 2)])
    pygame.draw.ellipse(surf, style["skin_d"], (hx - 5, hy - 5, 11, 11))
    pygame.draw.ellipse(surf, style["skin"], (hx - 5, hy - 6, 10, 10))
    if kind == "princess":
        pygame.draw.rect(surf, style["trim"], (hx - 4, hy - 7, 8, 2))
        pygame.draw.rect(surf, style["hair"], (hx - 6, hy - 2, 2, 8))
        pygame.draw.rect(surf, style["hair"], (hx + 4, hy - 2, 2, 8))
    if back:
        pygame.draw.ellipse(surf, style["hair"] if kind == "princess" else style["main_d"],
                            (hx - 5, hy - 6, 10, 10))
        return
    if pose.get("blink"):
        pygame.draw.line(surf, style["eye"], (hx - 3, hy - 1), (hx - 1, hy - 1))
        pygame.draw.line(surf, style["eye"], (hx + 1, hy - 1), (hx + 3, hy - 1))
    else:
        surf.set_at((hx - 2, hy - 1), style["eye"])
        surf.set_at((hx + 2, hy - 1), style["eye"])
    if pose.get("mouth"):
        pygame.draw.rect(surf, (120, 48, 52), (hx - 1, hy + 2, 3, 2))


def _torso(surf, style, x, y, view, pose):
    kind = style["kind"]
    w = 12 if kind != "princess" else 10
    h = 13
    if kind == "raider":
        y += 1
        h = 12
    rect = pygame.Rect(x - w // 2, y, w, h)
    pygame.draw.rect(surf, style["main_d"], rect.move(1, 1))
    pygame.draw.rect(surf, style["main"], rect)
    if kind == "knight":
        pygame.draw.rect(surf, style["cloth"], (x - 2, y + 2, 4, h - 2))
        pygame.draw.rect(surf, style["trim"], (x - w // 2, y, w, 2))
        pygame.draw.circle(surf, style["main"], (x - w // 2, y + 2), 3)
        pygame.draw.circle(surf, style["main"], (x + w // 2, y + 2), 3)
    elif kind == "princess":
        pygame.draw.polygon(surf, style["main"], [
            (x - 5, y + 8), (x + 5, y + 8), (x + 10, y + 22), (x - 10, y + 22)])
        pygame.draw.polygon(surf, style["main_d"], [
            (x - 1, y + 9), (x + 2, y + 9), (x + 3, y + 21), (x - 2, y + 21)])
        pygame.draw.rect(surf, style["trim"], (x - 4, y + 7, 8, 2))
    elif kind == "cultist":
        pygame.draw.polygon(surf, style["main"], [
            (x - 6, y + 4), (x + 6, y + 4), (x + 11, y + 24), (x - 11, y + 24)])
        pygame.draw.polygon(surf, style["main_d"], [
            (x - 1, y + 6), (x + 2, y + 6), (x + 2, y + 23), (x - 1, y + 23)])
        pygame.draw.rect(surf, style["trim"], (x - 2, y + 10, 4, 2))
    elif kind == "raider":
        pygame.draw.rect(surf, style["cloth"], (x - 4, y + 6, 8, 3))
        pygame.draw.line(surf, style["main_d"], (x - 4, y + 3), (x + 4, y + 8))
    if view == "back" and kind == "knight":
        pygame.draw.polygon(surf, style["accent"], [
            (x - 5, y + 3), (x + 5, y + 3), (x + 7, y + 16), (x - 7, y + 16)])
        pygame.draw.rect(surf, style["main_d"], (x - 2, y + 4, 4, 10))


def _weapon(surf, style, hand, pose, view):
    kind = style["kind"]
    hx, hy = hand
    state = pose.get("sword", "rest")
    if kind == "princess":
        return
    if kind == "cultist":
        pygame.draw.line(surf, style["metal"], (hx, hy - 14), (hx, hy + 8), 2)
        pygame.draw.circle(surf, style["accent"], (hx, hy - 15), 2)
        return
    if kind == "raider":
        if state == "high":
            blade = (hx + 2, hy - 12)
        elif state == "thrust":
            blade = (hx + 10, hy - 2)
        elif state == "back":
            blade = (hx - 6, hy - 8)
        else:
            blade = (hx + 3, hy + 6)
        _line(surf, style["main_d"], (hx, hy), blade, 2)
        pygame.draw.line(surf, style["metal"], (blade[0] - 4, blade[1] - 3),
                         (blade[0] + 3, blade[1] + 2), 3)
        return
    # knight sword
    if state == "high":
        end = (hx + 4, hy - 14)
    elif state == "thrust":
        end = (hx + 12, hy - 1)
    elif state == "back":
        end = (hx - 8, hy - 6)
    else:
        end = (hx + 2, hy + 10)
    if view == "back" and state == "rest":
        end = (hx - 2, hy + 10)
    pygame.draw.line(surf, style["trim"], (hx - 2, hy), (hx + 2, hy), 2)
    pygame.draw.line(surf, style["metal"], (hx, hy), end, 2)


def _hand(style, pose, shoulder, view):
    sx, sy = shoulder
    gesture = pose.get("gesture", 0)
    arm = pose.get("arm", 0)
    if view == "side":
        return (sx + 5 + int(arm * 4) + int(gesture), sy + 10 - int(gesture * 2) - int(max(0, arm) * 6))
    return (sx + (4 if arm >= 0 else -4), sy + 10 - int(gesture) - int(abs(arm) * 3))


def draw_human(style, view, pose):
    w, h = style["frame"]
    surf = _surf(w, h)
    kind = style["kind"]
    bob = int(pose.get("bob", 0))
    lean = int(pose.get("lean", 0))
    if kind == "raider":
        lean += 2
    hx = 17 + lean
    hip_y = 31 + bob
    shoulder_y = 18 + bob
    if view == "side":
        swing = pose.get("swing", 0)
        if "near" in pose:
            nx, ny, fx, fy = pose["near"]
        else:
            nx, ny, fx, fy = (int(swing * 7), 46, int(-swing * 6), 46)
        hip = (hx - 1, hip_y)
        robed = kind in ("princess", "cultist")
        # far leg first so the near leg and the robe overlap it
        if not robed:
            _limb(surf, style["main_d"], style["main_d"], hip, (hx + fx, fy), 2 if fy < 46 else 0, 3)
            _boot(surf, style, hx + fx, fy)
            far_hand = (hx - 2, shoulder_y + 11)
            _limb(surf, style["main_d"], style["main_d"], (hx - 1, shoulder_y), far_hand, 1, 3)
        _torso(surf, style, hx, shoulder_y - 2, view, pose)
        _head_side(surf, style, hx + 1, 10 + bob, pose)
        if not robed:
            _limb(surf, style["main"], style["main_d"], hip, (hx + nx, ny), 3 if ny < 46 else 1, 3)
            _boot(surf, style, hx + nx, ny)
        else:
            _boot(surf, style, hx + (nx // 3) - 2, 46)
            _boot(surf, style, hx + (fx // 3) + 2, 46)
        hand = _hand(style, pose, (hx + 2, shoulder_y), view)
        _limb(surf, style["main"], style["main_d"], (hx + 2, shoulder_y), hand, 2, 3)
        pygame.draw.circle(surf, style["skin"], hand, 2)
        _weapon(surf, style, hand, pose, view)
    else:
        cx = 16 + (lean if view == "front" else 0)
        left = pose.get("left", (cx - 5, 46))
        right = pose.get("right", (cx + 5, 46))
        robed = kind in ("princess", "cultist")
        if not robed:
            _limb(surf, style["main"], style["main_d"], (cx - 3, hip_y), left, 1, 3)
            _limb(surf, style["main"], style["main_d"], (cx + 3, hip_y), right, 1, 3)
            _boot(surf, style, left[0], left[1])
            _boot(surf, style, right[0], right[1])
        _torso(surf, style, cx, shoulder_y - 2, view, pose)
        _head_front(surf, style, cx, 10 + bob, pose, back=(view == "back"))
        if robed:
            _boot(surf, style, cx - 4, 46)
            _boot(surf, style, cx + 3, 46)
        la = (cx - 8, shoulder_y + 10 - int(pose.get("gesture", 0)))
        ra = (cx + 8, shoulder_y + 11)
        _limb(surf, style["main"], style["main_d"], (cx - 5, shoulder_y), la, 1, 3)
        _limb(surf, style["main"], style["main_d"], (cx + 5, shoulder_y), ra, 1, 3)
        _weapon(surf, style, ra if view == "front" else la, pose, view)
    if pose.get("flash"):
        surf = _flash(surf)
    return _outline(surf)


def _flash(surf):
    """Lighten only the opaque pixels. A full-surface add turns transparency white."""
    mask = pygame.mask.from_surface(surf, 10)
    out = surf.copy()
    w, h = out.get_size()
    for y in range(h):
        for x in range(w):
            if not mask.get_at((x, y)):
                continue
            color = out.get_at((x, y))
            out.set_at((x, y), (
                min(255, color.r + 90),
                min(255, color.g + 80),
                min(255, color.b + 70),
                color.a,
            ))
    return out


def _pose_idle(i):
    bob = (0, 0, 1, 1, 0, 0)[i]
    return {"bob": bob, "blink": i == 3, "swing": 0, "mouth": 0, "arm": 0,
            "gesture": 0, "sword": "rest", "lean": 0, "flash": False,
            "near": (2, 46, -3, 46), "left": (12, 46), "right": (20, 46)}


def _pose_walk(i):
    nx, ny, fx, fy, bob = WALK8[i]
    return {"bob": bob, "blink": False, "swing": nx / 8, "mouth": 0,
            "arm": -nx / 8, "gesture": 0, "sword": "rest", "lean": 0, "flash": False,
            "near": (nx, ny, fx, fy),
            "left": (16 + fx, fy), "right": (16 + nx, ny)}


def _pose_talk(i):
    return {"bob": 0, "blink": False, "swing": 0, "mouth": i % 2,
            "arm": 0.4, "gesture": (0, 3, 5, 2)[i], "sword": "rest", "lean": 0,
            "flash": False, "left": (12, 46), "right": (20, 46)}


def _pose_attack(i):
    swords = ("back", "high", "thrust", "rest")
    swings = (2, 5, 8, 3)
    return {"bob": 0, "blink": False, "swing": 0.4, "mouth": 0,
            "arm": ( -0.6, 1.2, 1.3, 0.2)[i], "gesture": 0, "sword": swords[i],
            "lean": (-1, 0, 2, 0)[i], "flash": False,
            "near": (swings[i], 46, -4, 46),
            "left": (13, 46), "right": (16 + swings[i] // 2, 46)}


def _pose_hurt(i):
    return {"bob": 0, "blink": i == 1, "swing": 0, "mouth": 0, "arm": -0.4,
            "gesture": 0, "sword": "rest", "lean": (2, 4, 1)[i], "flash": i == 1,
            "left": (11, 46), "right": (18, 46)}


_POSES = {
    "idle": (_pose_idle, 6),
    "walk": (_pose_walk, 8),
    "talk": (_pose_talk, 4),
    "attack": (_pose_attack, 4),
    "hurt": (_pose_hurt, 3),
}


def _human_layout(name, anims):
    return {
        "name": name,
        "frame_w": 32,
        "frame_h": 48,
        "pivot": [16, 47],
        "directions": ["side", "front", "back"],
        "flip_side": True,
        "columns": 8,
        "animations": anims,
    }


def _anim(frames, fps, row0, stride=None, loop=True):
    spec = {
        "frames": frames,
        "fps": fps,
        "loop": loop,
        "rows": {"side": row0, "front": row0 + 1, "back": row0 + 2},
    }
    if stride:
        spec["stride"] = stride
    return spec


def build_humanoids(folder):
    order = ("idle", "walk", "talk", "attack", "hurt")
    # princess has no weapon swing; she still gets the attack row as a flinch-free gesture
    for name, style in HUMANS.items():
        anims = {}
        row = 0
        frames = []
        for anim in order:
            fn, count = _POSES[anim]
            fps = {"idle": 6, "walk": 12, "talk": 8, "attack": 12, "hurt": 10}[anim]
            stride = 40 if anim == "walk" else None
            loop = anim not in ("attack", "hurt")
            anims[anim] = _anim(count, fps, row, stride=stride, loop=loop)
            for view in ("side", "front", "back"):
                row_frames = []
                for i in range(8):
                    if i < count:
                        row_frames.append(draw_human(style, view, fn(i)))
                    else:
                        row_frames.append(_surf(32, 48))
                frames.append(row_frames)
            row += 3
        _write_grid(frames, os.path.join(folder, name + ".png"))
        _write_json(_human_layout(name, anims), os.path.join(folder, name + ".json"))
        print("wrote", name, "32x48", f"{len(frames)} rows")


def _beast_layout(name, fw, fh, pivot, anims, columns=8):
    return {
        "name": name,
        "frame_w": fw,
        "frame_h": fh,
        "pivot": pivot,
        "directions": ["side"],
        "flip_side": True,
        "columns": columns,
        "animations": anims,
    }


def _side_anim(frames, fps, row, stride=None, loop=True):
    spec = {"frames": frames, "fps": fps, "loop": loop, "rows": {"side": row}}
    if stride:
        spec["stride"] = stride
    return spec


def draw_wolf(i, anim):
    surf = _surf(48, 32)
    body = (112, 114, 124)
    shade = (68, 70, 80)
    belly = (168, 166, 160)
    if anim == "walk":
        swing = math.cos(i / 8 * math.tau)
        lift = abs(math.sin(i / 8 * math.tau))
        snarl = False
    elif anim == "attack":
        swing = (-1.2, 0.2, 1.4, 0.4)[i]
        lift = (0, 0.6, 0, 0)[i]
        snarl = i == 2
    elif anim == "talk":
        swing, lift, snarl = 0.2, 0, True
    elif anim == "hurt":
        swing, lift, snarl = 0, 0, i == 1
    else:
        swing, lift, snarl = 0.15 * math.sin(i / 6 * math.tau), 0, i == 3
    bob = 1 if anim == "walk" and abs(math.cos(i / 8 * math.tau)) < 0.3 else 0
    if anim == "hurt":
        bob = (0, 2, 1)[i]
    cx, cy = 24, 16 + bob
    # tail, hind legs, body, forelegs, head — far limbs first
    pygame.draw.line(surf, shade, (cx - 14, cy), (cx - 20, cy - 6 - bob), 2)
    for sign, color in ((-1, shade), (1, body)):
        hx = cx - 8
        foot_x = hx + int(sign * swing * 6)
        foot_y = 30 - int(lift * 3 * (1 if sign > 0 else 0))
        _limb(surf, color, shade, (hx, cy + 2), (foot_x, foot_y), 2, 2)
        fx = cx + 8
        ffoot = fx + int(-sign * swing * 6)
        fy = 30 - int(lift * 3 * (1 if sign < 0 else 0))
        _limb(surf, color, shade, (fx, cy + 2), (ffoot, fy), 2, 2)
    pygame.draw.ellipse(surf, shade, (cx - 15, cy - 6, 30, 12))
    pygame.draw.ellipse(surf, body, (cx - 16, cy - 7, 30, 12))
    pygame.draw.ellipse(surf, belly, (cx - 8, cy - 1, 16, 5))
    head_x = cx + 14 + (2 if anim == "attack" and i == 2 else 0)
    pygame.draw.ellipse(surf, body, (head_x - 6, cy - 12, 12, 10))
    pygame.draw.polygon(surf, shade, [(head_x - 2, cy - 12), (head_x + 1, cy - 16), (head_x + 3, cy - 11)])
    surf.set_at((head_x + 3, cy - 8), (190, 40, 36))
    if snarl:
        pygame.draw.rect(surf, (230, 220, 200), (head_x + 4, cy - 5, 3, 2))
    else:
        surf.set_at((head_x + 5, cy - 5), (40, 32, 36))
    if anim == "hurt" and i == 1:
        return _outline(_flash(surf))
    return _outline(surf)


def draw_dragon(i, anim):
    surf = _surf(72, 48)
    scale = (168, 48, 44)
    shade = (110, 28, 32)
    belly = (214, 164, 78)
    wing = (120, 36, 48)
    wing_d = (78, 20, 32)
    phase = i / 8 * math.tau
    flap = int(round(math.sin(phase if anim in ("idle", "walk") else i) * (4 if anim != "attack" else 1)))
    if anim == "idle":
        flap = (0, 1, 2, 2, 1, 0)[i]
    bob = (0, 0, 1, 1, 0, 0, 0, 0)[i % 8] if anim != "hurt" else (0, 2, 1)[min(i, 2)]
    if anim == "walk":
        bob = 1 if i % 4 == 1 else 0
    cx, cy = 34, 26 + bob
    # tail
    pygame.draw.line(surf, shade, (cx - 16, cy), (8, cy + 6 - flap), 4)
    pygame.draw.polygon(surf, shade, [(6, cy + 4), (2, cy + 10), (12, cy + 6)])
    # far wing
    pygame.draw.polygon(surf, wing_d, [
        (cx - 4, cy - 6), (cx + 8, cy - 16 - flap), (cx + 22, cy - 8 - flap), (cx + 6, cy - 2)])
    # legs
    step = int(math.cos(i / 8 * math.tau) * 5) if anim == "walk" else 0
    lift = 3 if anim == "walk" and i % 4 == 2 else 0
    for ox, color in ((-8, shade), (8, scale)):
        _limb(surf, color, shade, (cx + ox, cy + 4), (cx + ox + (step if ox > 0 else -step), 46 - (lift if ox > 0 else 0)), 2, 3)
    pygame.draw.ellipse(surf, shade, (cx - 20, cy - 10, 40, 18))
    pygame.draw.ellipse(surf, scale, (cx - 20, cy - 12, 40, 18))
    pygame.draw.ellipse(surf, belly, (cx - 10, cy - 2, 22, 8))
    # neck + head
    open_jaw = anim in ("talk", "attack") and i % 2 == 1 or (anim == "attack" and i in (1, 2))
    neck = (cx + 16, cy - 8)
    pygame.draw.line(surf, scale, (cx + 8, cy - 4), neck, 5)
    pygame.draw.ellipse(surf, scale, (cx + 18, cy - 20, 16, 12))
    pygame.draw.polygon(surf, belly, [(cx + 28, cy - 16), (cx + 36, cy - 12), (cx + 28, cy - 10)])
    pygame.draw.polygon(surf, shade, [(cx + 22, cy - 20), (cx + 26, cy - 28), (cx + 28, cy - 18)])
    pygame.draw.polygon(surf, shade, [(cx + 30, cy - 18), (cx + 34, cy - 26), (cx + 34, cy - 16)])
    surf.set_at((cx + 30, cy - 15), (250, 210, 60))
    surf.set_at((cx + 31, cy - 15), (40, 20, 16))
    if open_jaw:
        pygame.draw.rect(surf, (40, 16, 16), (cx + 32, cy - 12, 6, 3))
        if anim == "attack" and i in (1, 2):
            pygame.draw.polygon(surf, (250, 140, 40), [(cx + 36, cy - 12), (cx + 48, cy - 10), (cx + 36, cy - 8)])
            pygame.draw.polygon(surf, (250, 220, 80), [(cx + 36, cy - 11), (cx + 44, cy - 10), (cx + 36, cy - 9)])
    # near wing
    pygame.draw.polygon(surf, wing, [
        (cx - 2, cy - 8), (cx + 10, cy - 20 - flap), (cx + 28, cy - 10 - flap), (cx + 8, cy - 4)])
    pygame.draw.line(surf, wing_d, (cx + 4, cy - 8), (cx + 12, cy - 16 - flap), 1)
    if anim == "hurt" and i == 1:
        return _outline(_flash(surf))
    return _outline(surf)


def build_beasts(folder):
    specs = {
        "wolf": (draw_wolf, 48, 32, [28, 31], 36),
        "dragon": (draw_dragon, 72, 48, [40, 46], 28),
    }
    plan = (("idle", 6, 6, True), ("walk", 8, 10, True), ("talk", 4, 8, True),
            ("attack", 4, 12, False), ("hurt", 3, 10, False))
    for name, (draw, fw, fh, pivot, stride) in specs.items():
        anims = {}
        rows = []
        for row, (anim, count, fps, loop) in enumerate(plan):
            anims[anim] = _side_anim(count, fps, row, stride=stride if anim == "walk" else None, loop=loop)
            row_frames = []
            for col in range(8):
                if col < count:
                    row_frames.append(draw(col, anim))
                else:
                    row_frames.append(_surf(fw, fh))
            rows.append(row_frames)
        _write_grid(rows, os.path.join(folder, name + ".png"))
        layout = _beast_layout(name, fw, fh, pivot, anims)
        _write_json(layout, os.path.join(folder, name + ".json"))
        print("wrote", name, f"{fw}x{fh}")


def _write_grid(rows, path):
    fw, fh = rows[0][0].get_size()
    sheet = _surf(fw * len(rows[0]), fh * len(rows))
    for r, row in enumerate(rows):
        for c, frame in enumerate(row):
            sheet.blit(frame, (c * fw, r * fh))
    pygame.image.save(sheet, path)


def _write_json(layout, path):
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(layout, handle, indent=2)
        handle.write("\n")


def build_cast(folder):
    os.makedirs(folder, exist_ok=True)
    build_humanoids(folder)
    build_beasts(folder)
