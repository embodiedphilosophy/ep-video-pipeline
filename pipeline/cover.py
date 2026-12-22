"""The cover picture, made once from the Ops cover screen's choices: the chosen still, a few gentle fixes (never the teacher's features), one of four
templates, in three sizes (Reel 9:16, Feed 4:5, YouTube 16:9). Ops says everything (GET /cover); the pictures go back as JPEG files (POST /cover)."""
import argparse
import subprocess
import sys

import cv2
import numpy as np
import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont

import thumbnail
from common import OPS_SECRET, OPS_URL, WORK, best_source_link, ops

ASSETS = thumbnail.ASSETS
SERIF, SANS = str(ASSETS / "fonts/CormorantGaramond-Bold.ttf"), str(ASSETS / "fonts/Montserrat-Black.ttf")
GREEN, IVORY, TERRA, OCHRE, INK = (32, 48, 42), (250, 245, 235), (165, 67, 42), (232, 201, 143), (30, 26, 20)
try:
    _face = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
except Exception:  # noqa: BLE001
    _face = None


def grab(link, t, out):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", link, "-frames:v", "1", "-q:v", "2", str(out)], check=True)
    return Image.open(out).convert("RGB")


def face_box(img):
    """The largest face (x, y, w, h) or None. The sandbox-less path: without a face finder everything keeps the middle of the picture."""
    if _face is None or _face.empty():
        return None
    g = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2GRAY)
    f = _face.detectMultiScale(g, 1.1, 6, minSize=(g.shape[1] // 14, g.shape[1] // 14))
    return tuple(int(v) for v in max(f, key=lambda b: b[2] * b[3])) if len(f) else None


def person_mask(img, face):
    """Soft mask of the person: the cut-out tool if there is one, else a wide oval around the face. 1 = person."""
    try:
        from rembg import new_session, remove
        m = remove(img, session=new_session("u2net_human_seg"), only_mask=True)
        return np.array(m.filter(ImageFilter.GaussianBlur(4)), dtype=np.float32) / 255
    except Exception as e:  # noqa: BLE001
        print("cut-out tool unavailable, softening around the face instead:", e, file=sys.stderr)
    w, h = img.size
    cx, cy, rx, ry = (face[0] + face[2] / 2, face[1] + face[3] * 1.6, face[2] * 2.0, face[3] * 3.2) if face else (w / 2, h / 2, w * 0.3, h * 0.55)
    yy, xx = np.mgrid[0:h, 0:w]
    m = np.clip(1.4 - np.sqrt(((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2), 0, 1)
    return cv2.GaussianBlur(m.astype(np.float32), (0, 0), max(w, h) / 60)


def enhance(img, en, face):
    """Small, switchable fixes: light on the face, EP's warmer grade, a softer background, a little sharpening. Returns the picture and notes."""
    notes = []
    a = np.array(img, dtype=np.float32)
    if en.get("relight", 0) and face:
        x, y, w, h = face
        H, W = a.shape[:2]
        yy, xx = np.mgrid[0:H, 0:W]
        m = np.clip(1.3 - np.sqrt(((xx - (x + w / 2)) / (w * 1.5)) ** 2 + ((yy - (y + h / 2)) / (h * 1.7)) ** 2), 0, 1)
        m = cv2.GaussianBlur(m.astype(np.float32), (0, 0), w / 4)
        a = a * (1 + (en["relight"] / 100) * 0.22 * m[..., None])
    elif en.get("relight", 0):
        notes.append("no face was found, so the face wasn’t relit")
    if en.get("warm", 0):
        k = en["warm"] / 100
        a[..., 0] *= 1 + 0.10 * k
        a[..., 2] *= 1 - 0.08 * k
    img = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
    if en.get("soften", 0):
        m = person_mask(img, face)[..., None]
        blur = np.array(img.filter(ImageFilter.GaussianBlur(2 + 12 * en["soften"] / 100)), dtype=np.float32)
        img = Image.fromarray(np.clip(np.array(img, dtype=np.float32) * m + blur * (1 - m), 0, 255).astype(np.uint8))
    if en.get("sharpen"):
        img = img.filter(ImageFilter.UnsharpMask(radius=2, percent=70, threshold=3))
    return img, notes


def crop_to(img, w, h, face):
    """Fill w×h from img, keeping the face in view (centred horizontally on it, a little above the middle vertically)."""
    r = max(w / img.width, h / img.height)
    big = img.resize((max(w, round(img.width * r)), max(h, round(img.height * r))), Image.LANCZOS)
    fx = (face[0] + face[2] / 2) * r if face else big.width / 2
    fy = (face[1] + face[3] / 2) * r if face else big.height * 0.42
    x = int(min(max(fx - w / 2, 0), big.width - w))
    y = int(min(max(fy - h * 0.42, 0), big.height - h))
    return big.crop((x, y, x + w, y + h))


def font(path, size, text=""):
    return thumbnail.font_for(path, size, text) if text else ImageFont.truetype(path, size)


def fit(draw, text, path, max_w, max_lines, start, floor):
    size = start
    while size > floor:
        f = font(path, size, text)
        lines = thumbnail.wrap(text, f, max_w, draw)
        if len(lines) <= max_lines:
            return f, lines, size
        size -= 4
    f = font(path, floor, text)
    return f, thumbnail.wrap(text, f, max_w, draw), floor


def compose(img, spec, size_key, w, h, face):
    t = spec["template"]
    canvas = Image.new("RGB", (w, h), IVORY)
    wide = w >= h
    frac = {"teaching": 0.46, "quote": 0.70, "series": 0.38, "face": 0.0}[t]
    if t == "face":
        canvas.paste(crop_to(img, w, h, face), (0, 0))
        return canvas
    bg = {"teaching": GREEN, "quote": IVORY, "series": TERRA}[t]
    ink = {"teaching": IVORY, "quote": INK, "series": IVORY}[t]
    if wide:
        pw, ph = round(w * frac), h
        canvas.paste(crop_to(img, w - pw, h, face), (pw, 0))
        panel = (0, 0, pw, ph)
    else:
        ph, pw = round(h * min(frac + 0.02, 0.62)), w
        canvas.paste(crop_to(img, w, h - ph, face), (0, 0))
        panel = (0, h - ph, pw, h)
    d = ImageDraw.Draw(canvas)
    d.rectangle(panel, fill=bg)
    x0, y0, x1, y1 = panel
    pad = round(min(w, h) * 0.07)
    inner = x1 - x0 - 2 * pad
    head = spec.get("headline", "")
    accent = spec.get("accent", "")
    teacher = spec.get("teacher", "")
    series = (spec.get("series") or "").upper()
    if t == "series":
        text = series or head.upper()
        f, lines, sz = fit(d, text, SANS, inner, 4, round(min(w, h) * 0.12), 28)
        total = len(lines) * sz * 1.05
        y = y0 + (y1 - y0 - total) / 2
        for ln in lines:
            d.text((x0 + pad, y), ln, font=f, fill=ink); y += sz * 1.05
        if head:
            fh, hl, hs = fit(d, head, SERIF, inner, 3, round(sz * 0.55), 24)
            y += sz * 0.25
            for ln in hl:
                d.text((x0 + pad, y), ln, font=fh, fill=OCHRE); y += hs * 1.1
        return canvas
    text = f"“{head}”" if t == "quote" else head
    f, lines, sz = fit(d, text, SERIF, inner, 5, round(min(w, h) * (0.13 if wide else 0.095)), 30)
    af = font(SERIF, round(sz * 0.8), accent) if accent else None
    credit = font(SANS, max(16, round(min(w, h) * 0.026)))
    total = len(lines) * sz * 1.08 + (sz * 1.0 if accent else 0) + (credit.size * 3 if teacher else 0)
    y = y0 + max(pad, (y1 - y0 - total) / 2)
    if series and t == "teaching":
        sf = font(SANS, max(14, round(min(w, h) * 0.022)))
        d.text((x0 + pad, y - sf.size * 2), series, font=sf, fill=OCHRE)
    for ln in lines:
        d.text((x0 + pad, y), ln, font=f, fill=ink); y += sz * 1.08
    if accent:
        d.text((x0 + pad, y + sz * 0.05), accent, font=af, fill=OCHRE if t == "teaching" else TERRA); y += sz * 1.0
    if teacher:
        d.text((x0 + pad, y + credit.size), f"{teacher.upper()} · EMBODIED PHILOSOPHY", font=credit, fill=ink)
    return canvas


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--id", required=True)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    try:
        spec = ops("GET", "/cover", params={"id": a.id})
        link = best_source_link(spec["vimeo_id"], 1080)
        raw = grab(link, float(spec["t"]), WORK / f"{a.id}_still.jpg")
        face = face_box(raw)
        img, notes = enhance(raw, spec.get("enhance") or {}, face)
        files, note = {}, "; ".join(notes)
        for s in spec["sizes"]:
            out = WORK / f"{a.id}_{s['key']}.jpg"
            compose(img, spec, s["key"], s["w"], s["h"], face).save(out, "JPEG", quality=90, optimize=True)
            files[s["key"]] = out
            print("Made", out, out.stat().st_size // 1024, "KB")
        if a.dry_run:
            return
        r = requests.post(f"{OPS_URL}/api/youtube/cover", headers={"Authorization": f"Bearer {OPS_SECRET}"}, timeout=180,
                          data={"id": a.id, "note": note}, files={k: (f"{k}.jpg", open(v, "rb"), "image/jpeg") for k, v in files.items()})
        r.raise_for_status()
        print("Sent to Ops")
    except Exception as e:  # noqa: BLE001
        print("Cover failed:", e)
        if not a.dry_run:
            try:
                ops("POST", "/cover", json={"id": a.id, "cover_error": str(e)[:300]})
            except Exception:  # noqa: BLE001
                pass
        sys.exit(1)


if __name__ == "__main__":
    main()
