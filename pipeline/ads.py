"""Ads from the Ops "Clips for ads" screen: a course clip inside a frame that says what it is and how to join. Ops says the campaign, the words for the cards,
the hook moments (camera version) and every variant (hook × length × size); each variant is made here, put on Vimeo (private) and reported to Ops, which
copies it to the Social library. Course window: hook, the teaching, the course card, one ask. Quote open: the line as a quote card, the teaching, one ask.
Captions run throughout, at the top so the cards never cover them; name and brand are on screen from the first second."""
import argparse
import os
import subprocess
import sys

from PIL import Image, ImageDraw, ImageFont

import captions
import thumbnail
from clips import FONTS, speaker_x, wait_ready
from common import WORK, best_source_link, ops, vimeo_upload
from render import ENC, LOUD, PRO, run

SERIF, SANS = os.path.join(FONTS, "CormorantGaramond-Bold.ttf"), os.path.join(FONTS, "Montserrat-Black.ttf")
GREEN, IVORY, TERRA, OCHRE, INK = (32, 48, 42), (250, 245, 235), (165, 67, 42), (232, 201, 143), (30, 26, 20)
RATIO = {"9x16": 9 / 16, "4x5": 4 / 5, "1x1": 1.0}
CAPS = {"name": "bold", "font": "Cormorant Garamond", "size": 19, "highlight": True, "colour": "ochre", "position": "top"}


def beats(template, length):
    """(start, end, card) in seconds: which card is on screen when."""
    L = float(length)
    if template in ("quote", "question", "intro", "last"):     # the same beats as lib/ops/adtemplates.js in Ops
        return [(0, 3, template), (3, 0.8 * L, None), (0.8 * L, L, "ask")]
    return [(0, 3, "hook"), (3, 0.6 * L, None), (0.6 * L, 0.8 * L, "card"), (0.8 * L, L, "ask")]


def text_block(d, x, y, text, path, size, max_w, fill, lines=4, gap=1.1):
    size_ = size
    while size_ > 22:
        f = thumbnail.font_for(path, size_, text)
        ls = thumbnail.wrap(text, f, max_w, d)
        if len(ls) <= lines:
            break
        size_ -= 4
    for ln in ls:
        d.text((x, y), ln, font=f, fill=fill)
        y += size_ * gap
    return y


def card_png(kind, W, H, spec, hook_line, out):
    """One transparent picture for one beat, inside the safe zone (6% sides, 12% top, 22% bottom kept clear of the platform's own buttons)."""
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    f = spec["fields"]
    sx, top, bot = round(W * 0.07), round(H * 0.12), round(H * 0.78)
    inner = W - 2 * sx
    small = ImageFont.truetype(SANS, max(16, round(W * 0.022)))
    name = (f.get("teacher") or "").upper() + (f" · {f['role'].upper()}" if f.get("role") else "")
    if kind in ("hook", "quote"):
        if kind == "quote":
            d.rectangle((0, 0, W, H), fill=IVORY + (255,))
        else:
            for i in range(round(H * 0.55)):   # a soft dark rise under the words
                d.line((0, H - i, W, H - i), fill=(20, 16, 12, round(200 * (1 - i / (H * 0.55)))))
        ink = INK if kind == "quote" else IVORY
        d.text((sx, round(H * 0.45) - small.size * 2.2), "EMBODIED PHILOSOPHY", font=small, fill=OCHRE if kind == "hook" else TERRA)   # above the words, clear of the captions at the top
        text = f"“{hook_line}”" if kind == "quote" else hook_line
        y = text_block(d, sx, round(H * 0.45), text, SERIF, round(W * 0.105), inner, ink, lines=5)
        d.text((sx, y + 14), name, font=small, fill=ink)
    elif kind in ("question", "intro", "last"):
        d.rectangle((0, 0, W, H), fill=(TERRA if kind == "last" else GREEN if kind == "question" else IVORY) + (255,))
        ink = INK if kind == "intro" else IVORY
        label = {"question": "A QUESTION WORTH SITTING WITH", "intro": "MEET YOUR TEACHER", "last": "LAST CHANCE"}[kind]
        y0 = round(H * 0.36)
        d.text((sx, y0), label, font=small, fill=TERRA if kind == "intro" else OCHRE)
        y = y0 + small.size * 2
        if kind == "question":
            y = text_block(d, sx, y, hook_line, SERIF, round(W * 0.105), inner, ink, lines=6)
            d.text((sx, y + 14), name, font=small, fill=ink)
        elif kind == "intro":
            y = text_block(d, sx, y, f.get("teacher") or "", SERIF, round(W * 0.12), inner, ink, lines=3)
            if f.get("role"):
                d.text((sx, y + 10), f["role"].upper(), font=small, fill=ink); y += small.size * 2.4
            y = text_block(d, sx, y + 20, f.get("proof") or "Part of a community of 100,000+", SERIF, round(W * 0.055), inner, ink, lines=3)
        else:
            y = text_block(d, sx, y, f.get("title", ""), SERIF, round(W * 0.105), inner, ink, lines=4)
            offer = " · ".join(x for x in [f"Starts {f['dates'].split(' – ')[0]}" if f.get("dates") else "", f.get("price")] if x)
            if offer:
                d.text((sx, y + 16), offer, font=ImageFont.truetype(SERIF, round(W * 0.06)), fill=OCHRE)
    elif kind == "card":
        y0 = round(H * 0.42)
        d.rectangle((0, y0, W, bot), fill=IVORY + (245,))
        y = y0 + round(H * 0.04)
        d.text((sx, y), (f.get("format") or "").upper(), font=small, fill=TERRA); y += small.size * 2
        y = text_block(d, sx, y, f.get("title", ""), SERIF, round(W * 0.095), inner, INK, lines=3)
        facts = [f"{f['sessions']} live sessions" if f.get("sessions") else "", f"Starts {f['dates'].split(' – ')[0]}" if f.get("dates") else "", f.get("proof", "")]   # never the clip's teacher joined to the programme's count; nothing Ops doesn't record
        ff = ImageFont.truetype(SERIF, max(22, round(W * 0.045)))
        for t in [x for x in facts if x]:
            y += 10
            d.text((sx, y), t, font=ff, fill=INK); y += ff.size * 1.15
    elif kind == "ask":
        d.rectangle((0, 0, W, H), fill=GREEN + (255,))
        y = text_block(d, sx, round(H * 0.30), f.get("ask") or "Enroll below", SERIF, round(W * 0.10), inner, IVORY, lines=4)
        offer = " · ".join(x for x in [f.get("price"), f"starts {f['dates'].split(' – ')[0]}" if f.get("dates") else ""] if x)
        if offer:
            d.text((sx, y + 16), offer, font=ImageFont.truetype(SERIF, round(W * 0.055)), fill=OCHRE); y += W * 0.09
        d.text((sx, y + 30), (f.get("link") or "embodiedphilosophy.com").replace("https://", "").replace("http://", "").upper(), font=small, fill=IVORY)
    img.save(out)
    return out


def overlay_cards(src, ad, size, hook_line, out, cards=None):
    """An ad made in the Ops editor: the edited video (src) with cards laid over it. With `cards` (the pages Ops sends: cards.py) they are photographed from
    those pages, so they match the editor's preview. Without them (an older Ops) the template's cards are drawn here, as before."""
    W, H = size
    L = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(src)]).decode().strip() or 0)
    if cards:
        import cards as card_pages
        made = card_pages.render_cards(cards, size, out.stem)
        plan, pngs = [(a, min(b, L), None) for a, b, _ in made], [p for _, _, p in made]
    else:
        plan = [(a, b, k) for a, b, k in beats(ad["template"], L) if k]
        spec = {"fields": ad.get("fields") or {}, "template": ad["template"]}
        pngs = [card_png(k, W, H, spec, hook_line, WORK / f"{out.stem}_{k}.png") for _, _, k in plan]
    chain = "[0:v]null[v0]"
    for i, (a, b, _) in enumerate(plan):
        chain += f";[v{i}][{i + 1}:v]overlay=0:0:enable='between(t,{a:.2f},{b:.2f})'[v{i + 1}]"
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), *sum([["-i", str(p)] for p in pngs], []), "-filter_complex", chain, "-map", f"[v{len(plan)}]", "-map", "0:a", *ENC, "-movflags", "+faststart", str(out)])
    return out


def make(spec, v, src, out):
    hook = spec["hooks"][v["hook_index"]]
    W = next(s["w"] for s in spec["sizes"] if s["key"] == v["size"])
    H = next(s["h"] for s in spec["sizes"] if s["key"] == v["size"])
    L, start = int(v["length"]), max(0.0, float(hook["start"]) - 0.2)
    base = WORK / f"{spec['id']}_{v['key']}"
    span = f"{base}_span.mp4"
    run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{start:.2f}", "-i", src, "-t", f"{L}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-c:a", "aac", "-b:a", "192k", span])
    cx = speaker_x(span, 0, L)
    ar = RATIO[v["size"]]
    frame = f"crop=ih*{ar:.4f}:ih:max(0\\,min(iw-ih*{ar:.4f}\\,iw*{cx:.3f}-ih*{ar / 2:.4f})):0,scale={W}:{H},setsar=1"
    try:
        lines = captions.lines_from_words(captions.whisper_words(span, 0, L, spec["hooks"][v["hook_index"]]["line"]))
    except Exception as e:  # noqa: BLE001
        print("captions failed, making the ad without them:", e)
        lines = []
    sub = captions.ass(lines, L, WORK / f"{base.name}.ass", CAPS, (W, H)) if lines else None
    plan = [(a, b, k) for a, b, k in beats(spec["template"], L) if k]
    pngs = [card_png(k, W, H, spec, hook["line"], WORK / f"{base.name}_{k}.png") for _, _, k in plan]
    ins = sum([["-i", str(p)] for p in pngs], [])
    chain = f"[0:v]{frame}" + (f",subtitles={sub}:fontsdir={FONTS}" if sub else "") + "[v0]"
    for i, (a, b, _) in enumerate(plan):
        chain += f";[v{i}][{i + 1}:v]overlay=0:0:enable='between(t,{a:.2f},{b:.2f})'[v{i + 1}]"
    af = f"{PRO},afade=t=in:st=0:d=0.2,afade=t=out:st={L - 0.5:.2f}:d=0.5,{LOUD}"
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", span, *ins, "-filter_complex", f"{chain};[0:a]{af}[a]", "-map", f"[v{len(plan)}]", "-map", "[a]", "-t", f"{L}", *ENC, "-movflags", "+faststart", str(out)])
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--id", required=True)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    try:
        spec = ops("GET", "/ads", params={"id": a.id})
        print(f"Ads {a.id}: {spec['campaign']}, {len(spec['variants'])} variants")
        links = {}
        for v in spec["variants"]:
            try:
                h = spec["hooks"][v["hook_index"]]
                links.setdefault(h["vimeo_id"], best_source_link(h["vimeo_id"], 1080))
                out = make(spec, v, links[h["vimeo_id"]], WORK / f"{a.id}_{v['key']}.mp4")
                if a.dry_run:
                    print("Made", out)
                    continue
                vid = vimeo_upload(out, f"{spec['campaign']} · {v['hook']} · {v['length']}s · {v['size']}"[:120], f"Ad clip made in Ops from the camera version", private=True)
                wait_ready(vid)
                ops("POST", "/ads", json={"id": a.id, "variant": v["key"], "vimeo_id": vid})
            except Exception as e:  # noqa: BLE001 — one variant failing must not stop the rest
                print("Variant", v["key"], "failed:", e)
                if not a.dry_run:
                    ops("POST", "/ads", json={"id": a.id, "variant": v["key"], "error": str(e)[:200]})
        if not a.dry_run:
            ops("POST", "/ads", json={"id": a.id, "finished": True})
    except Exception as e:  # noqa: BLE001
        print("Ads failed:", e)
        sys.exit(1)


if __name__ == "__main__":
    main()
