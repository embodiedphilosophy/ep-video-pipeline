"""For one Vimeo video staff picked on the Videos page: find 4–5 moments that stand alone as Instagram Reels,
cut each to 9:16 around the speaker with captions from the transcript, park them on Vimeo (unlisted) and send
them to Ops, where staff choose one for the week's Reel.

Usage: python clips.py --vimeo-id 123 --set-id vc_abc [--dry-run]

Nothing is written by the model into the video: it only picks the moments. The captions are the transcript's own
words, and the "opening words" Ops shows are copied from the transcript."""
import argparse
import json
import os
import re
import statistics
import subprocess

import cv2

from common import WORK, best_source_link, claude_json, hms, ops, vimeo, vimeo_upload
from produce import transcript, _sentence_starts, SENT_END

MIN_S, MAX_S = 25, 75
FONTS = os.path.join(os.path.dirname(__file__), "..", "assets", "fonts")

SYSTEM = """You are the short-form editor for Embodied Philosophy (EP): yoga philosophy, Tantra, Buddhism,
Indian thought and contemplative practice. From a timestamped transcript, choose moments that work as
Instagram Reels on their own. Rules:
- Each moment is one continuous stretch of 30–70 seconds.
- It must make sense to someone who has seen nothing else: one clear idea, image, story or striking claim.
- It begins at the start of a full sentence and ends on a finished thought, never mid-argument.
- The first five seconds must hook: a question, a surprising claim, a vivid image.
- No housekeeping, logistics, tech trouble, roll-call, guided-practice instructions or Q&A set-up.
- Moments must not overlap. Spread them across the talk where the material allows.
- "why" describes only what is actually said. Never invent anything.
Reply with JSON only."""


def choose(meta, segs, n=5):
    lines = "\n".join(f"[{hms(s)}] {t}" for s, _, t in segs)
    ask = f"""Video: {meta.get('name')}
Description: {(meta.get('description') or '')[:600]}

Transcript:
{lines}

Choose the {n} strongest moments. Return all {n}; give fewer only if the talk truly has no more that stand alone. Return:
{{"clips":[{{"start":"h:mm:ss","end":"h:mm:ss","why":"one plain sentence on what is said and why it works"}}]}}"""
    return claude_json(SYSTEM, ask, max_tokens=12000).get("clips", [])[:n]


def to_sec(t):
    parts = [float(p) for p in str(t).split(":")]
    s = 0.0
    for p in parts:
        s = s * 60 + p
    return s


def snap(segs, start, end):
    """Start on a sentence start near the pick; end on a sentence end, keeping 25–75 seconds."""
    # A sentence start within 12 s of the pick; else the nearest line (never a sentence start elsewhere in the talk)
    near = [i for i in _sentence_starts(segs) if abs(segs[i][0] - start) <= 12] or list(range(len(segs)))
    si = min(near, key=lambda i: abs(segs[i][0] - start))
    start = segs[si][0]
    ends = [e for _, e, t in segs[si:] if MIN_S <= e - start <= MAX_S and t.rstrip().endswith(SENT_END)]
    if not ends:
        ends = [e for _, e, _ in segs[si:] if MIN_S <= e - start <= MAX_S]
    end = min(ends, key=lambda e: abs(e - end)) if ends else start + min(MAX_S, max(MIN_S, end - start))
    return max(0, start - 0.2), end + 0.4


def speaker_x(src, start, end, n=9):
    """Where the speaker sits across the frame (0–1), from the largest face in a few frames; 0.5 if none."""
    try:
        face = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    except Exception as e:  # noqa: BLE001 — a broken OpenCV: crop the centre rather than stop
        print("Face detection unavailable, cropping the centre:", e)
        return 0.5
    xs = []
    for i in range(n):
        t = start + (end - start) * (i + 0.5) / n
        p = WORK / f"cf_{i}.jpg"
        r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", src, "-frames:v", "1",
                            "-vf", "scale=640:-2", str(p)], capture_output=True)
        img = cv2.imread(str(p)) if r.returncode == 0 else None
        if img is None:
            continue
        g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        faces = face.detectMultiScale(g, 1.1, 5, minSize=(40, 40))
        if len(faces):
            x, y, w, h = max(faces, key=lambda f: f[2] * f[3])
            xs.append((x + w / 2) / img.shape[1])
    return statistics.median(xs) if xs else 0.5


def ass_time(t):
    t = max(0, t)
    return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"


def captions(segs, start, end, path):
    """Captions from the transcript, a few words at a time, timed across each line."""
    head = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, Italic, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV
Style: Cap,Montserrat Black,64,&H00FFFFFF,&H00000000,&H64000000,0,0,1,5,0,2,90,90,420

[Events]
Format: Layer, Start, End, Style, Text
"""
    rows = []
    for s, e, text in segs:
        if e <= start or s >= end:
            continue
        words = re.sub(r"\s+", " ", text).strip().split(" ")
        if not words or words == [""]:
            continue
        chunks = [words[i:i + 4] for i in range(0, len(words), 4)]
        step = max(0.3, (e - s) / len(chunks))
        for k, c in enumerate(chunks):
            a, b = s + k * step, min(e, s + (k + 1) * step)
            if b <= start or a >= end:
                continue
            line = " ".join(c).replace("{", "(").replace("}", ")")
            rows.append(f"Dialogue: 0,{ass_time(a - start)},{ass_time(min(b, end) - start)},Cap,{line}")
    path.write_text(head + "\n".join(rows) + "\n", encoding="utf-8")
    return path


def render(src, segs, start, end, out):
    dur = end - start
    cx = speaker_x(src, start, end)
    ass = captions(segs, start, end, WORK / f"{out.stem}.ass")
    crop = f"crop=ih*9/16:ih:max(0\\,min(iw-ih*9/16\\,iw*{cx:.3f}-ih*9/32)):0"
    vf = (f"{crop},scale=1080:1920,setsar=1,subtitles={ass}:fontsdir={FONTS},"
          f"fade=t=in:st=0:d=0.3,fade=t=out:st={dur - 0.5:.2f}:d=0.5")
    af = f"afade=t=in:st=0:d=0.2,afade=t=out:st={dur - 0.5:.2f}:d=0.5,loudnorm=I=-14:TP=-1.5:LRA=11"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{start:.2f}", "-i", src, "-t", f"{dur:.2f}",
                    "-vf", vf, "-af", af, "-r", "30", "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(out)], check=True)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--vimeo-id", required=True)
    ap.add_argument("--set-id", required=True)
    ap.add_argument("--dry-run", action="store_true", help="test mode: park the clips on Vimeo, skip Ops")
    a = ap.parse_args()
    vid = a.vimeo_id
    try:
        meta = vimeo("GET", f"/videos/{vid}?fields=name,description,duration,link")
        segs = transcript(vid)
        picks = choose(meta, segs)
        if not picks:
            raise RuntimeError("No moment in this video stands alone as a Reel")
        print(f"Claude picked {len(picks)} moment(s)")
        src = best_source_link(vid)
        out, taken = [], []
        for i, p in enumerate(picks):
            start, end = snap(segs, to_sec(p["start"]), to_sec(p["end"]))
            print(f"Moment {i + 1}: asked {p.get('start')}–{p.get('end')}, snapped {hms(start)}–{hms(end)}")
            if any(start < e and end > s for s, e in taken):
                print(f"Skipped moment {i + 1} ({p.get('start')}–{p.get('end')} → {hms(start)}–{hms(end)}): it overlaps one already cut")
                continue
            taken.append((start, end))
            path = render(src, segs, start, end, WORK / f"{vid}_clip{i + 1}.mp4")
            cid = vimeo_upload(path, f"[Clip] {meta.get('name', vid)} {hms(start)}", f"Reel clip of {meta.get('link')} ({hms(start)}–{hms(end)})")
            link = vimeo("GET", f"/videos/{cid}?fields=link").get("link", f"https://vimeo.com/{cid}")
            words = " ".join(t for s, _, t in segs if start - 0.5 <= s <= start + 8)
            out.append({"start_sec": round(start, 2), "end_sec": round(end, 2), "why": p.get("why", ""),
                        "opening_words": words[:240], "vimeo_id": cid, "link": link})
            print(json.dumps(out[-1], ensure_ascii=False))
        if a.dry_run:
            if os.environ.get("GITHUB_STEP_SUMMARY"):
                with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
                    f.write("## Test clips\n\n" + "\n".join(f"- {c['link']} ({hms(c['start_sec'])}–{hms(c['end_sec'])}): {c['why']}" for c in out) + "\n")
            return
        ops("POST", f"/clips/{a.set_id}", json={"clips": out, "source_link": meta.get("link", "")})
    except Exception as e:
        if not a.dry_run:
            try:
                ops("POST", f"/clips/{a.set_id}", json={"error": str(e)[:300]})
            except Exception:  # noqa: BLE001
                pass
        raise


if __name__ == "__main__":
    main()
