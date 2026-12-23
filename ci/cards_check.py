"""Checks the card photographer without Ops: a card page in, a transparent picture the size of the video out.
Run: python ci/cards_check.py   (set CARD_BROWSER to a Chrome path if Playwright's own isn't installed)"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))
import cards  # noqa: E402
from PIL import Image  # noqa: E402

PAGE = ("<!doctype html><meta charset=utf-8><style>@font-face{font-family:'EP Cormorant';src:url(\"__FONTS__/CormorantGaramond-Bold.ttf\")}"
        "html,body{margin:0;background:transparent;width:100vw;height:100vh}div{position:absolute;left:0;right:0;top:50%;bottom:0;background:#A5432A}"
        "p{position:absolute;top:10%;left:7%;font:700 10cqw 'EP Cormorant';color:#fff}</style><div></div><p>Hello</p>")
with tempfile.TemporaryDirectory() as d:
    (start, end, png), = cards.render_cards([{"start": 1, "end": 4, "html": PAGE}], (540, 960), "check", workdir=d)
    im = Image.open(png)
    assert im.size == (540, 960), im.size
    assert im.getpixel((270, 100))[3] == 0 or im.getpixel((270, 100))[3] < 255, "the top of the card is see-through"
    assert im.getpixel((270, 800)) == (165, 67, 42, 255), im.getpixel((270, 800))
    assert (start, end) == (1.0, 4.0)
print("cards: ok")
