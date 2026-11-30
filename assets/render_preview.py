"""Contact sheet and a walk-cycle GIF for the owner.

Run after generate_assets.py (it calls this). Needs Pillow for the GIF.
"""
import os
import sys

import pygame

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from game.spritekit import load_sprite  # noqa: E402

DOCS = os.path.join(ROOT, "docs")
SPRITES = os.path.join(HERE, "sprites")
CAST = ("knight", "princess", "raider", "cultist", "wolf", "dragon")
SCALE = 2


def _load(name):
    return load_sprite(
        os.path.join(SPRITES, name + ".png"),
        os.path.join(SPRITES, name + ".json"),
    )


def _scaled(img):
    return pygame.transform.scale_by(img, SCALE)


def write_contact(path):
    sets = [(name, _load(name)) for name in CAST]
    label_w = 92
    gap = 6
    width = label_w + 8 * 72 * SCALE + gap
    height = 28
    rows = []
    for name, sprite in sets:
        for anim, spec in sprite.animations.items():
            for direction in spec["rows"]:
                rows.append((name, anim, direction, spec["frames"], sprite))
                height += sprite.frame_h * SCALE + 4
        height += 10
    sheet = pygame.Surface((width, height), pygame.SRCALPHA)
    sheet.fill((32, 28, 40, 255))
    font = pygame.font.SysFont("Consolas", 14)
    y = 8
    sheet.blit(font.render("Ash & Oath cast — generated sheets, 2x", False, (230, 210, 140)), (8, y))
    y = 28
    last = None
    for name, anim, direction, count, sprite in rows:
        if name != last:
            y += 6
            last = name
        tag = f"{name} {anim} {direction}"
        sheet.blit(font.render(tag, False, (210, 206, 196)), (4, y + 4))
        for i in range(count):
            img = _scaled(sprite.frame(anim, i, direction))
            sheet.blit(img, (label_w + i * sprite.frame_w * SCALE, y))
        y += sprite.frame_h * SCALE + 4
    pygame.image.save(sheet, path)
    print("wrote", path, sheet.get_size())


def write_walk_gif(path):
    try:
        from PIL import Image
    except ImportError:
        print("Pillow not installed; skipped", path)
        return
    sets = [(name, _load(name)) for name in CAST]
    frames_n = 8
    pad = 8
    label_h = 16
    width = pad + sum(s.frame_w * SCALE + pad for _, s in sets)
    height = label_h + pad + max(s.frame_h for _, s in sets) * SCALE + pad
    font = pygame.font.SysFont("Consolas", 12)
    images = []
    for i in range(frames_n):
        canvas = pygame.Surface((width, height))
        canvas.fill((28, 24, 36))
        x = pad
        for name, sprite in sets:
            canvas.blit(font.render(name, False, (230, 210, 140)), (x, 2))
            img = _scaled(sprite.frame("walk", i % sprite.spec("walk")["frames"], "side"))
            foot = height - pad
            px, py = sprite.pivot
            canvas.blit(img, (x, foot - py * SCALE))
            x += sprite.frame_w * SCALE + pad
        raw = pygame.image.tobytes(canvas, "RGB")
        images.append(Image.frombytes("RGB", canvas.get_size(), raw))
    images[0].save(
        path, save_all=True, append_images=images[1:],
        duration=120, loop=0, disposal=2,
    )
    print("wrote", path, images[0].size, "x", len(images))


def write_previews():
    os.makedirs(DOCS, exist_ok=True)
    write_contact(os.path.join(DOCS, "sprites_preview.png"))
    write_walk_gif(os.path.join(DOCS, "walk_cycles.gif"))


if __name__ == "__main__":
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    pygame.init()
    pygame.display.set_mode((1, 1))
    write_previews()
