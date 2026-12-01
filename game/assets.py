"""Load and slice pixel art. Run assets/generate_assets.py first
(main.py does it automatically if the PNGs are missing).

Character sheets are a uniform grid plus a JSON layout. A pair dropped in
assets/sprites/overrides/ replaces the generated art. See the README.
"""
import os

import pygame

from .settings import ASSETS
from .spritekit import load_sprite, resolve_sheet

CAST = ("knight", "princess", "raider", "cultist", "dragon", "wolf")
SINGLES = ["heart", "fireball", "bolt", "flag"]
PROPS = ["chest", "corpse", "altar", "barrel", "bookshelf", "brazier",
         "statue", "bones", "door", "well", "bed"]
THEMES = ["forest", "castle", "volcano"]
ROOMS_PER_THEME = 6


def assets_exist():
    return os.path.exists(os.path.join(ASSETS, "sprites", "props", "chest.png")) \
        and os.path.exists(os.path.join(ASSETS, "backgrounds", "rooms", "forest_5.png"))


def load_cutscene(name, assets_root=None):
    """JSON+PNG pair under sprites/overrides/, else the generated sprites folder.

    Used for kiss, bed_scene, knight_combat, and blood_hit. Missing pairs
    return None so the procedural embrace and body attacks still run.
    """
    root = assets_root or ASSETS
    for folder in ("sprites/overrides", "sprites"):
        png = os.path.join(root, folder, name + ".png")
        meta = os.path.join(root, folder, name + ".json")
        if os.path.exists(png) and os.path.exists(meta):
            return load_sprite(png, meta)
    return None


def prop_image_path(name, assets_root=None):
    """Override prop PNG if one was dropped in, else the generated prop."""
    root = assets_root or ASSETS
    over = os.path.join(root, "sprites", "overrides", "props", name + ".png")
    if os.path.exists(over):
        return over
    return os.path.join(root, "sprites", "props", name + ".png")


def room_background_path(theme, index, assets_root=None):
    """Sierra VGA room override if present, else the procedural room."""
    root = assets_root or ASSETS
    over = os.path.join(root, "backgrounds", "overrides", "rooms", f"{theme}_{index}.png")
    if os.path.exists(over):
        return over
    return os.path.join(root, "backgrounds", "rooms", f"{theme}_{index}.png")


def load_intimacy_frames():
    """Frames for the intimate scene, as a list, any count.

    Mod hook: if assets/sprites/embrace_custom.png exists it wins over the
    shipped embrace.png. Sheets are laid out as square frames side by side
    (frame width == sheet height), so drop in a strip of any length and the
    scene will cycle it. User-supplied art is played as-is.
    """
    for name in ("embrace_custom.png", "embrace.png"):
        path = os.path.join(ASSETS, "sprites", name)
        if os.path.exists(path):
            sheet = pygame.image.load(path).convert_alpha()
            fh = sheet.get_height()
            fw = fh  # square frames
            count = max(1, sheet.get_width() // fw)
            return [sheet.subsurface(pygame.Rect(i * fw, 0, fw, fh))
                    for i in range(count)]
    raise FileNotFoundError("no embrace spritesheet; run assets/generate_assets.py")


def load_all():
    art = {"sprites": {}, "backgrounds": {}, "tiles": {}}
    for name in CAST:
        png, meta = resolve_sheet(name, ASSETS)
        art["sprites"][name] = load_sprite(png, meta)
    for name in ("kiss", "bed_scene", "knight_combat", "blood_hit"):
        sheet = load_cutscene(name)
        if sheet is not None:
            art["sprites"][name] = sheet
    for name in SINGLES:
        art["sprites"][name] = pygame.image.load(
            os.path.join(ASSETS, "sprites", name + ".png")).convert_alpha()
    art["sprites"]["props"] = {
        name: pygame.image.load(prop_image_path(name)).convert_alpha()
        for name in PROPS
    }
    art["sprites"]["embrace"] = load_intimacy_frames()
    for theme in THEMES:
        art["backgrounds"][theme] = {
            layer: pygame.image.load(
                os.path.join(ASSETS, "backgrounds", f"{theme}_{layer}.png")).convert_alpha()
            for layer in ("sky", "far", "near")
        }
        tiles = pygame.image.load(os.path.join(ASSETS, "tiles", theme + ".png")).convert()
        art["tiles"][theme] = {
            "top": tiles.subsurface(pygame.Rect(0, 0, 16, 16)),
            "fill": tiles.subsurface(pygame.Rect(16, 0, 16, 16)),
        }
    return art
