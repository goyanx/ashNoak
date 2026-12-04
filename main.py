"""Ash & Oath — desktop: python main.py

The browser build (pygbag) awaits this same main(). Each frame yields with
asyncio.sleep(0), which is what the WASM runtime needs in order to paint
and to finish network calls.
"""
import asyncio
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def ensure_assets():
    # The browser package ships the committed art. A subprocess cannot run
    # under WASM, and the generator's dummy video driver would hide the canvas.
    if sys.platform == "emscripten":
        return
    # generated in a subprocess so its SDL dummy-video env var can't leak
    # into this process and hide the game window
    from game.assets import assets_exist
    if not assets_exist():
        import subprocess
        print("[boot] generating pixel art...")
        subprocess.run([sys.executable, os.path.join(ROOT, "assets", "generate_assets.py")],
                       check=True)


async def main():
    try:
        # The name has to appear in this file. pygbag prefetches the pygame
        # wheel from imports it can see here; importing it only from game.engine
        # leaves a stub module with no init() or mixer.
        import pygame
        del pygame
        if sys.platform == "emscripten":
            await asyncio.sleep(0)
        ensure_assets()
        from game.engine import Game
        await Game().run()
    except Exception:
        if sys.platform == "emscripten":
            import traceback
            import platform
            platform.window.console.error(traceback.format_exc())
        raise


if __name__ == "__main__":
    asyncio.run(main())
