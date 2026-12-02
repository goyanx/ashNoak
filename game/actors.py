"""Walkers for the adventure stage: player, companions, foes. Feet-anchored
on the sheet pivot, y-sorted by the engine, movement is click-to-walk.

Side views flip. Front is toward the camera (increasing y) and back is
away from it. Walk frames follow distance traveled so a faster stride
rate does not skate the feet.
"""
import random
from dataclasses import dataclass

import pygame

from .rooms import FLOOR_BOT, FLOOR_TOP
from .settings import IW
from .spritekit import anim_duration, facing_from_delta, frame_index, walk_frame


@dataclass
class Item:
    name: str
    desc: str
    item_id: str = ""

    def __post_init__(self):
        if not self.item_id:
            from .state import slug
            self.item_id = slug(self.name)


class Actor:
    speed = 55.0
    max_hp = 6

    def __init__(self, frames, x, y, scale=1):
        self.frames = frames
        self.scale = scale
        self.x, self.y = float(x), float(y)  # feet / pivot position
        self.tx, self.ty = self.x, self.y
        self.facing = 1          # 1 right, -1 left; side view only
        self.direction = "side"  # side | front | back
        self.hp = self.max_hp
        self.hurt_t = 0.0
        self.hurt_total = 0.45
        self.anim_t = random.random() * 10
        self.walk_dist = 0.0
        self.dead = False
        self.attack_t = 0.0
        self.attack_total = 0.3
        self.talking = False

    @property
    def moving(self):
        # must stay consistent with update()'s stop threshold (euclidean 2),
        # or actors freeze mid-walk with pending actions never firing
        dx, dy = self.tx - self.x, self.ty - self.y
        return (dx * dx + dy * dy) ** 0.5 > 2.5

    def set_target(self, x, y):
        self.tx = max(8.0, min(float(x), IW - 8.0))
        self.ty = max(float(FLOOR_TOP), min(float(y), float(FLOOR_BOT)))

    def stop(self):
        self.tx, self.ty = self.x, self.y

    def update(self, dt):
        self.anim_t += dt
        self.hurt_t = max(0.0, self.hurt_t - dt)
        self.attack_t = max(0.0, self.attack_t - dt)
        dx, dy = self.tx - self.x, self.ty - self.y
        dist = (dx * dx + dy * dy) ** 0.5
        if dist > 2:
            step = min(self.speed * dt, dist)
            self.x += dx / dist * step
            self.y += dy / dist * step
            self.walk_dist += step
            faced = facing_from_delta(dx, dy)
            if faced:
                self.direction, flip = faced
                if self.direction == "side":
                    self.facing = flip

    def begin_attack(self, kind=None):
        """Play one swing. `kind` selects slash/stab on a combat sheet."""
        self.attack_kind = kind
        sheet, anim = self._attack_clip()
        if sheet is not None and hasattr(sheet, "has") and sheet.has(anim):
            self.attack_total = anim_duration(sheet.spec(anim))
        else:
            self.attack_total = self._clip_length("attack", 0.32)
        self.attack_t = self.attack_total

    def _attack_clip(self):
        kind = getattr(self, "attack_kind", None)
        combat = getattr(self, "combat", None)
        if kind and combat is not None and hasattr(combat, "has") and combat.has(kind):
            return combat, kind
        return self.frames, "attack"

    def hurt(self, dmg):
        if self.hurt_t > 0 or self.dead:
            return False
        self.hp -= dmg
        self.hurt_total = self._clip_length("hurt", 0.45)
        self.hurt_t = self.hurt_total
        if self.hp <= 0:
            self.dead = True
        return True

    def _clip_length(self, anim, fallback):
        frames = self.frames
        if hasattr(frames, "has") and frames.has(anim):
            return anim_duration(frames.spec(anim))
        return fallback

    def dist_to(self, other):
        return ((self.x - other.x) ** 2 + (self.y - other.y) ** 2) ** 0.5

    # ------------------------------------------------------------ drawing

    def _anim_name(self):
        frames = self.frames
        if not hasattr(frames, "has"):
            return None
        if self.hurt_t > 0 and frames.has("hurt"):
            return "hurt"
        if self.attack_t > 0:
            _sheet, anim = self._attack_clip()
            if hasattr(_sheet, "has") and _sheet.has(anim):
                return anim
        if self.moving and frames.has("walk"):
            return "walk"
        if self.talking and frames.has("talk"):
            return "talk"
        if frames.has("idle"):
            return "idle"
        return None

    def _sheet_for(self, anim):
        if anim == getattr(self, "attack_kind", None):
            combat = getattr(self, "combat", None)
            if combat is not None and hasattr(combat, "has") and combat.has(anim):
                return combat
        return self.frames

    def current_frame(self):
        frames = self.frames
        anim = self._anim_name()
        if anim is None:
            # bare dict of surfaces (tests, or a sheet from before layouts)
            self._draw_sheet = frames
            return _legacy_frame(frames, self)
        sheet = self._sheet_for(anim)
        self._draw_sheet = sheet
        spec = sheet.spec(anim)
        direction = sheet.direction(anim, self.direction)
        if anim == "walk":
            index = walk_frame(self.walk_dist, spec["frames"], spec.get("stride") or 32)
        elif anim == "hurt":
            elapsed = max(0.0, self.hurt_total - self.hurt_t)
            index = frame_index(elapsed, spec["frames"], spec["fps"], spec.get("durations"), loop=False)
        elif anim == "attack" or anim == getattr(self, "attack_kind", None):
            elapsed = max(0.0, self.attack_total - self.attack_t)
            index = frame_index(elapsed, spec["frames"], spec["fps"], spec.get("durations"), loop=False)
        else:
            index = frame_index(self.anim_t, spec["frames"], spec["fps"], spec.get("durations"), loop=spec.get("loop", True))
        return sheet.frame(anim, index, direction)

    def _blit_image(self):
        img = self.current_frame()
        if self.scale != 1:
            img = pygame.transform.scale_by(img, self.scale)
        sheet = getattr(self, "_draw_sheet", self.frames)
        flip = self.facing < 0 and getattr(sheet, "flip_side", True) and self.direction == "side"
        if flip:
            img = pygame.transform.flip(img, True, False)
        return img, flip

    def _topleft(self, img, flipped):
        sheet = getattr(self, "_draw_sheet", self.frames)
        pivot = getattr(sheet, "pivot", None)
        if not pivot:
            return int(self.x - img.get_width() / 2), int(self.y - img.get_height())
        px, py = pivot[0] * self.scale, pivot[1] * self.scale
        if flipped:
            px = img.get_width() - px
        return int(self.x - px), int(self.y - py)

    def draw(self, surf):
        img, flipped = self._blit_image()
        x, y = self._topleft(img, flipped)
        shadow_w = max(6, img.get_width() // 2)
        shadow = pygame.Surface((shadow_w, 3), pygame.SRCALPHA)
        pygame.draw.ellipse(shadow, (0, 0, 0, 80), shadow.get_rect())
        surf.blit(shadow, (int(self.x - shadow_w / 2), int(self.y - 1)))
        surf.blit(img, (x, y))
        return pygame.Rect(x, y, img.get_width(), img.get_height())

    @property
    def rect(self):
        img, flipped = self._blit_image()
        x, y = self._topleft(img, flipped)
        return pygame.Rect(x, y, img.get_width(), img.get_height())


def _legacy_frame(frames, actor):
    """Dict-of-surfaces fallback so a partial sheet still draws."""
    if actor.hurt_t > 0.4 and "hurt" in frames:
        return frames["hurt"]
    if actor.attack_t > 0 and "attack" in frames:
        return frames["attack"]
    if actor.moving:
        for a, b in (("walk0", "walk1"), ("run0", "run1")):
            if a in frames:
                return frames[a] if int(actor.anim_t * 7) % 2 == 0 else frames.get(b, frames[a])
    for key in ("idle0", "idle"):
        if key in frames:
            return frames[key]
    return next(iter(frames.values()))


class Player(Actor):
    speed = 72.0
    max_hp = 10

    def __init__(self, frames, x, y):
        super().__init__(frames, x, y)
        self.stats = {"vigor": 4, "wit": 3, "presence": 3}
        self.inventory = []
        self.kills = 0

    def has_item(self, name):
        key = str(name).lower()
        return any(i.name.lower() == key or i.item_id.lower() == key for i in self.inventory)

    def remove_item(self, name):
        key = str(name).lower()
        for i in list(self.inventory):
            if i.name.lower() == key or i.item_id.lower() == key:
                self.inventory.remove(i)
                return True
        return False


class Foe(Actor):
    STATS = {
        "raider":  {"hp": 4, "dmg": 1, "speed": 34, "reach": 22, "cool": 1.6},
        "wolf":    {"hp": 3, "dmg": 1, "speed": 62, "reach": 20, "cool": 1.2},
        "cultist": {"hp": 3, "dmg": 1, "speed": 28, "reach": 24, "cool": 2.0},
        "dragon":  {"hp": 30, "dmg": 2, "speed": 26, "reach": 46, "cool": 2.2},
    }

    def __init__(self, frames, kind, x, y):
        st = self.STATS[kind]
        self.max_hp = st["hp"]
        super().__init__(frames, x, y, scale=1)
        self.kind = kind
        self.dmg = st["dmg"]
        self.speed = st["speed"]
        self.reach = st["reach"]
        self.cool = st["cool"]
        self.swing_t = random.uniform(0.6, 1.4)

    def think(self, dt, player):
        """Chase and strike. Returns True on a landed hit attempt."""
        self.swing_t = max(0.0, self.swing_t - dt)
        d = self.dist_to(player)
        if d > self.reach:
            self.set_target(player.x, player.y)
        else:
            self.stop()
            self.facing = 1 if player.x > self.x else -1
            if self.swing_t <= 0:
                self.swing_t = self.cool
                self.begin_attack()
                return True
        return False
