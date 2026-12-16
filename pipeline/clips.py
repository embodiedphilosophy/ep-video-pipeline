"""For one Vimeo video staff picked on the Videos page: find 4–5 moments that stand alone as Instagram Reels,
cut each to 9:16 around the speaker with word-timed captions in EP's style (captions.py), park them on Vimeo (unlisted) and send
them to Ops, where staff choose one for the week's Reel.

Usage: python clips.py --vimeo-id 123 --set-id vc_abc [--dry-run]
       python clips.py --vimeo-id 123 --set-id vc_abc --recaption   (corrected captions in $P, from Ops)

Nothing is written by the model into the video: it only picks the moments. The captions are what Whisper hears in the
clip (prompted with the transcript's spellings), corrected by staff in Ops if needed, and the "opening words" Ops shows are copied from the transcript."""
import argparse
import json
import os
import statistics
import subprocess
import time

import cv2

import captions
import oncamera
from common import WORK, best_source_link, claude_json, hms, ops, smallest_source_link, vimeo, vimeo_upload
from produce import transcript, _sentence_starts, SENT_END

MIN_S, MAX_S = 25, 75
FONTS = os.path.join(os.path.dirname(__file__), "..", "assets", "fonts")

SYSTEM = """You are the short-form editor for Embodied Philosophy (EP): yoga philosophy, Tantra, Buddhism,
Indian thought and contemplative practice. From a timestamped transcript, choose moments that work as
Instagram Reels on their own. Rules:
- Only the parts of the talk where the teacher is on camera are given to you; never join stretches across a gap.
- Each moment is one continuous stretch of 30–70 seconds.
- It must make sense to someone who has seen nothing else: one clear idea, image, story or striking claim.
- It begins at the start of a full sentence and ends on a finished thought, never mid-argument.
- The first five seconds must hook: a question, a surprising claim, a vivid image.
- No housekeeping, logistics, tech trouble, roll-call, guided-practice instructions or Q&A set-up.
- Moments must not overlap. Spread them across the talk where the material allows.
- "why" describes only what is actually said. Never invent anything.
Reply with JSON only."""


def choose(meta, segs, n=5):
    # Only the on-camera parts of the talk are shown; a gap (slides or a shared screen) is marked so no moment spans it
    rows, last = [], None
    for st, en, t in segs:
        if last is not None and st - last > 20:
            rows.append("[… slides or shared screen, not shown …]")
        rows.append(f"[{hms(st)}] {t}")
        last = en
    lines = "\n".join(rows)
    ask = f"""Video: {meta.get('name')}
Description: {(meta.get('description') or '')[:600]}

Transcript (only the parts where the teacher is on camera; a moment must not cross a "not shown" gap):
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


def clip_name(meta, vid, start, tail=""):
    """[Clip] <talk> <time>, the talk's name shortened so the whole stays within Vimeo's 128 characters."""
    end = f" {hms(start)}{tail}"
    room = 128 - len("[Clip] ") - len(end)
    name = str(meta.get("name") or vid)
    if len(name) > room:
        name = name[:room - 1].rstrip(" ·—-:") + "…"
    return f"[Clip] {name}{end}"


def wait_ready(cid, minutes=12):
    """Wait until Vimeo has finished processing a clip, so Ops can copy it to Drive for the Social library straight away."""
    for _ in range(minutes * 4):
        st = (vimeo("GET", f"/videos/{cid}?fields=transcode.status").get("transcode") or {}).get("status")
        if st in ("complete", "error"):
            if st == "error":
                print(f"Vimeo couldn't process clip {cid}")
            return st
        time.sleep(15)
    print(f"Clip {cid} still processing on Vimeo after {minutes} minutes; Ops will retry the copy")
    return "in_progress"


def render(src, lines, start, end, out, cx=None):
    """Cut start–end to 9:16 around the speaker (or at cx, 0–1 across the frame) with EP captions. Returns the crop used."""
    dur = end - start
    if cx is None:
        cx = speaker_x(src, start, end)
    sub = captions.ass(lines, dur, WORK / f"{out.stem}.ass")
    crop = f"crop=ih*9/16:ih:max(0\\,min(iw-ih*9/16\\,iw*{cx:.3f}-ih*9/32)):0"
    vf = (f"{crop},scale=1080:1920,setsar=1,subtitles={sub}:fontsdir={FONTS},"
          f"fade=t=in:st=0:d=0.3,fade=t=out:st={dur - 0.5:.2f}:d=0.5")
    af = f"afade=t=in:st=0:d=0.2,afade=t=out:st={dur - 0.5:.2f}:d=0.5,loudnorm=I=-14:TP=-1.5:LRA=11"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{start:.2f}", "-i", src, "-t", f"{dur:.2f}",
                    "-vf", vf, "-af", af, "-r", "30", "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(out)], check=True)
    return cx


def recaption(a):
    """Ops sent corrected captions for one clip: render it again from the source and send the new clip back."""
    p = json.loads(os.environ.get("P") or "{}")
    vid, idx = str(p.get("vimeo_id") or a.vimeo_id), str(p.get("index", ""))
    try:
        try:
            start, end = float(p["start"]), float(p["end"])
        except (KeyError, TypeError, ValueError):
            raise RuntimeError("Ops didn’t say where the clip starts and ends") from None
        lines = captions.clean_lines(p.get("lines"))
        if not lines:
            raise RuntimeError("No captions came with the request")
        cx = float(p["crop_x"]) if p.get("crop_x") not in (None, "") else None
        meta = vimeo("GET", f"/videos/{vid}?fields=name,link")
        path = WORK / f"{vid}_recap{idx}.mp4"
        cx = render(best_source_link(vid), lines, start, end, path, cx)
        cid = vimeo_upload(path, clip_name(meta, vid, start, " (captions edited)"),
                           f"Reel clip of {meta.get('link')} ({hms(start)}–{hms(end)}), captions corrected in Ops")
        link = vimeo("GET", f"/videos/{cid}?fields=link").get("link", f"https://vimeo.com/{cid}")
        wait_ready(cid)
        print("New clip:", link)
        if not a.dry_run:
            ops("POST", f"/clips/{a.set_id}/recaption", json={"index": idx, "vimeo_id": cid, "link": link, "captions": lines, "crop_x": round(cx, 3)})
    except Exception as e:
        if not a.dry_run:
            try:
                ops("POST", f"/clips/{a.set_id}/recaption", json={"index": idx, "error": str(e)[:300]})
            except Exception:  # noqa: BLE001
                pass
        raise


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--vimeo-id", required=True)
    ap.add_argument("--set-id", required=True)
    ap.add_argument("--dry-run", action="store_true", help="test mode: park the clips on Vimeo, skip Ops")
    ap.add_argument("--recaption", action="store_true", help="render one clip again with the captions in $P (from Ops)")
    a = ap.parse_args()
    if a.recaption:
        return recaption(a)
    vid = a.vimeo_id
    try:
        meta = vimeo("GET", f"/videos/{vid}?fields=name,description,duration,link")
        segs = transcript(vid)
        # Clips only where the teacher is on camera: never from slides or a shared screen (oncamera.py)
        runs = oncamera.stretches(oncamera.camera_map(smallest_source_link(vid)))
        on = sum(b - a for a, b in runs)
        cam_segs = oncamera.on_camera_segs(segs, runs)
        print(f"Teacher on camera for {hms(on)} of the talk, in {len(runs)} stretch(es)")
        if on < 90 or len(cam_segs) < 8:
            raise RuntimeError(f"The teacher is on camera for only {int(on)} seconds of this video; the rest is slides or a shared screen. "
                               "Choose a video where the teacher is on camera.")
        picks = choose(meta, cam_segs, n=7)
        if not picks:
            raise RuntimeError("No moment where the teacher is on camera stands alone as a Reel")
        print(f"Claude picked {len(picks)} moment(s)")
        src = best_source_link(vid)
        out, taken, off = [], [], 0
        for i, p in enumerate(picks):
            if len(out) >= 5:
                break
            start, end = snap(cam_segs, to_sec(p["start"]), to_sec(p["end"]))
            print(f"Moment {i + 1}: asked {p.get('start')}–{p.get('end')}, snapped {hms(start)}–{hms(end)}")
            if any(start < e and end > s for s, e in taken):
                print(f"Skipped moment {i + 1} ({p.get('start')}–{p.get('end')} → {hms(start)}–{hms(end)}): it overlaps one already cut")
                continue
            cx, share = oncamera.check_moment(src, start, end)
            if share < oncamera.MOMENT_SHARE:
                print(f"Skipped moment {i + 1} ({hms(start)}–{hms(end)}): the teacher is on camera in only {share:.0%} of it")
                off += 1
                continue
            taken.append((start, end))
            path = WORK / f"{vid}_clip{i + 1}.mp4"
            lines = captions.make(src, segs, start, end)
            render(src, lines, start, end, path, cx)
            cid = vimeo_upload(path, clip_name(meta, vid, start), f"Reel clip of {meta.get('link')} ({hms(start)}–{hms(end)})")
            link = vimeo("GET", f"/videos/{cid}?fields=link").get("link", f"https://vimeo.com/{cid}")
            words = " ".join(t for s, _, t in segs if start - 0.5 <= s <= start + 8)
            out.append({"start_sec": round(start, 2), "end_sec": round(end, 2), "why": p.get("why", ""),
                        "opening_words": words[:240], "vimeo_id": cid, "link": link,
                        "captions": lines, "crop_x": round(cx, 3)})
            print(json.dumps({k: v for k, v in out[-1].items() if k != "captions"}, ensure_ascii=False))
        if not out:
            raise RuntimeError("None of the moments had the teacher on camera (it was slides or a shared screen). Choose a video where the teacher is on camera.")
        for c in out:  # Vimeo processes the early clips while the later ones render, so this is mostly done already
            wait_ready(c["vimeo_id"])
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
