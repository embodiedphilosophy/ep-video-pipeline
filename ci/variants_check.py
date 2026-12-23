"""Checks the versions of an ad without Ops or Vimeo: a made-up video in, an ad version at another size and a shorter length out, with its cards laid over by time.
Run: python ci/variants_check.py   (needs ffmpeg; set CARD_BROWSER to a Chrome path if Playwright's own isn't installed)"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

WORK = tempfile.mkdtemp()
os.environ["WORK_DIR"] = WORK
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))
import ads  # noqa: E402
from PIL import Image  # noqa: E402

PAGE = ("<!doctype html><meta charset=utf-8><style>html,body{margin:0;background:transparent;width:100vw;height:100vh}"
        "div{position:absolute;left:0;right:0;top:0;bottom:0;background:#A5432A}</style><div></div>")   # a whole-frame terracotta card


def probe(path, what):
    return subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", what, "-of", "csv=p=0", str(path)]).decode().strip()


def frame_at(video, t, out):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(t), "-i", str(video), "-frames:v", "1", str(out)], check=True)
    return Image.open(out).convert("RGB").getpixel((50, 50))


src = Path(WORK) / "source.mp4"
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=0x305030:s=1280x720:d=12:r=30", "-f", "lavfi", "-i", "sine=frequency=300:duration=12",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(src)], check=True)
spec = {"id": "ak_check", "campaign": "Check", "edit": {"id": "ed_check", "vimeo_id": "0", "dest": "ad", "keep": [[1, 5], [6, 11]], "lines": [], "style": {}, "audio": {"pro": False}, "frame": {"x": 0.5, "y": 0.5, "zoom": 1}}}
for key, size, length, expect_size in [("A-3-4x5", (1080, 1350), 3, "1080,1350"), ("A-4-1x1", (1080, 1080), 4, "1080,1080"), ("A-5-9x16", (1080, 1920), 5, "1080,1920")]:
    v = {"key": key, "w": size[0], "h": size[1], "length": length, "cards": [{"start": 0, "end": 2, "html": PAGE}]}
    out = Path(WORK) / f"{key}.mp4"
    ads.make(spec, v, str(src), out)
    assert probe(out, "stream=width,height") == expect_size, (key, probe(out, "stream=width,height"))
    d = float(probe(out, "format=duration"))
    assert abs(d - length) < 0.4, (key, d)
    r, g, b = frame_at(out, 1.0, Path(WORK) / f"{key}_1.png")
    assert r > 120 and g < 90, (key, "the card is on at 1 second", (r, g, b))
    r, g, b = frame_at(out, length - 0.8, Path(WORK) / f"{key}_2.png")
    assert not (r > 120 and g < 90), (key, "the card is off by the end", (r, g, b))
print("variants: ok")
