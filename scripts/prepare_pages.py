"""Finish a `pygbag --build` tree so GitHub Pages can boot it.

pygbag 0.9.3's template asks the CDN for browserfs.min.js, and that file
404s, so the runtime logs "BrowserFS not found". A copy lives in static/
and is placed next to index.html. The template also waits forever on the
asset counter and, outside Safari, a click does not clear the "please
click" gate. Both of those stop a static host (and headless Chrome) on
the gray loading page. This rewrites the generated index only.
"""
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "build" / "web"
BROWSERFS = ROOT / "static" / "browserfs.min.js"

COUNTER_OLD = """    while embed.counter()<0:
        await asyncio.sleep(.1)
"""

COUNTER_NEW = """    platform.window.console.log("ash preload " + str(embed.counter()))
    _waited = 0
    while embed.counter()<0 and _waited < 30:
        await asyncio.sleep(.1)
        _waited += 1
    platform.window.console.log("ash preload done " + str(embed.counter()))
"""

UME_LISTENER = """
    <script>
    // pygbag only wires a click to the media gate on Safari. A click or a
    // key anywhere on the page should let the game start on every browser.
    addEventListener("pointerdown", function () { if (window.MM) window.MM.UME = 1; });
    addEventListener("keydown", function () { if (window.MM) window.MM.UME = 1; });
    </script>
"""


def main():
    index = WEB / "index.html"
    if not index.is_file():
        raise SystemExit(f"missing {index}; run pygbag --build first")
    if not BROWSERFS.is_file():
        raise SystemExit(f"missing {BROWSERFS}")
    shutil.copyfile(BROWSERFS, WEB / "browserfs.min.js")
    text = index.read_text(encoding="utf-8")
    text, n = re.subn(r'src="[^"]*browserfs\.min\.js"', 'src="browserfs.min.js"', text)
    if n != 1:
        raise SystemExit(f"expected one browserfs script tag, found {n}")
    if COUNTER_OLD in text:
        text = text.replace(COUNTER_OLD, COUNTER_NEW, 1)
    if "pointerdown" not in text:
        text = text.replace("</body>", UME_LISTENER + "\n</body>", 1)
    index.write_text(text, encoding="utf-8")
    print(f"patched {index}")


if __name__ == "__main__":
    main()
