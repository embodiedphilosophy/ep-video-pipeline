"""Cards over an ad, photographed. Ops draws every card as a small web page (lib/ops/cardblocks.js there) and sends the page in the render spec; the same page is what
the editor's preview shows. Here a headless browser opens each page at the video's size and saves a transparent picture; ffmpeg lays the pictures over the video by time.
Nothing about a card's look lives in this repo: change it in Ops and both the preview and the made video follow."""
import os
from pathlib import Path

from common import WORK

FONTS_DIR = Path(__file__).resolve().parent.parent / "assets" / "fonts"


def _launch(p):
    exe = os.environ.get("CARD_BROWSER")   # a Chrome to use instead of Playwright's own (tests on a machine that has one already)
    return p.chromium.launch(executable_path=exe, args=["--no-sandbox"]) if exe else p.chromium.launch(args=["--no-sandbox"])


def render_cards(cards, size, stem, workdir=None):
    """cards: [{start, end, html}] from Ops. Returns [(start, end, png_path)]. The pages name their fonts as __FONTS__/file.ttf: that is this repo's assets/fonts."""
    from playwright.sync_api import sync_playwright   # imported here so the rest of the worker runs without a browser installed

    W, H = size
    out_dir = Path(workdir or WORK).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    made = []
    with sync_playwright() as p:
        browser = _launch(p)
        try:
            page = browser.new_page(viewport={"width": W, "height": H})
            for i, c in enumerate(cards):
                html_path = out_dir / f"{stem}_card{i}.html"
                html_path.write_text(str(c["html"]).replace("__FONTS__", FONTS_DIR.as_uri()), encoding="utf-8")
                page.goto(html_path.as_uri())
                page.evaluate("document.fonts.ready")
                png = out_dir / f"{stem}_card{i}.png"
                page.screenshot(path=str(png), omit_background=True)
                made.append((float(c["start"]), float(c["end"]), png))
        finally:
            browser.close()
    return made
