"""Watch a session once so the Library can sort and score it. Transcript (Vimeo captions, else Whisper), where the teacher is
on camera and looking at the lens, pace, and one Claude pass for themes, concepts, moments and the three scores.
Both versions of a session share the audio, so this runs once per session (on the slides replay; the camera file is a
check on the picture only). Ops keeps the answer and the teaching frame. Never posts or changes anything."""
import argparse
import base64
import json
import shutil
import subprocess
import sys

import cv2

from common import WORK, claude_json, hms, ops, smallest_source_link, vimeo
from oncamera import CAM_EVERY, FACE_SHARE, _detector, stretches
from produce import transcript

_eyes = None


def _eye_finder():
    global _eyes
    if _eyes is None:
        _eyes = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_eye.xml")
    return _eyes


def look(img):
    """(on_camera, eyes_to_lens, face_height_share, face_box) for one frame."""
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    h = img.shape[0]
    faces = _detector().detectMultiScale(g, 1.1, 5, minSize=(int(h * FACE_SHARE * 0.8), int(h * FACE_SHARE * 0.8)))
    if not len(faces):
        return False, False, 0.0, None
    x, y, w, fh = max(faces, key=lambda f: f[2] * f[3])
    if fh < h * FACE_SHARE:
        return False, False, 0.0, None
    eyes = _eye_finder().detectMultiScale(g[y:y + fh // 2 + fh // 6, x:x + w], 1.1, 4, minSize=(w // 10, w // 10))
    return True, len(eyes) >= 1, fh / h, (x, y, w, fh)


def sample(link):
    """Frames across the talk, then what is in each: [(seconds, on, eyes, share)] plus the best teaching frame path."""
    d = WORK / "ana"
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-skip_frame", "nokey", "-i", link, "-an",
                    "-vf", f"fps=1/{CAM_EVERY},scale=640:-2", "-vsync", "vfr", "-q:v", "4", str(d / "%05d.jpg")], check=True)
    rows, best = [], (0.0, None)
    for i, p in enumerate(sorted(d.glob("*.jpg"))):
        img = cv2.imread(str(p))
        if img is None:
            continue
        on, eyes, share, _ = look(img)
        rows.append((i * CAM_EVERY, on, eyes, share))
        # the frame to show on a card: face large, eyes to the lens, the middle of the talk preferred over the first minutes
        score = (share if eyes else share * 0.4) * (1.0 if CAM_EVERY * i > 120 else 0.6)
        if on and score > best[0]:
            best = (score, p)
    return rows, best[1]


def pace_wpm(segs, runs):
    """Words a minute while the teacher is speaking (gaps over 2s are pauses and are left out)."""
    words = talk = 0.0
    for a, b, t in segs:
        if runs and not any(x <= a and b <= y for x, y in runs):
            continue
        words += len(t.split())
        talk += min(b - a, 30)
    return int(round(words / talk * 60)) if talk > 20 else 0


def silence_share(segs, dur):
    gaps = sum(max(0, segs[i + 1][0] - segs[i][1]) for i in range(len(segs) - 1) if segs[i + 1][0] - segs[i][1] > 4)
    return gaps / dur if dur else 0


SYSTEM = """You help EP (Embodied Philosophy), an online school of yoga philosophy, sort its course recordings. You read one session's
transcript and say what it is about and how well it would work in three places. Be honest: most sessions are not strong for every place.
Reply with one JSON object only."""


def judge(meta, segs, facts, themes_seen):
    lines = "\n".join(f"[{hms(s)}] {t}" for s, _, t in segs)
    ask = f"""Session: {meta['name']} ({hms(meta['duration'])})
Description: {(meta.get('description') or '')[:600]}
Measured from the picture and sound: {json.dumps(facts)}
Themes EP already uses (reuse one when it truly fits, else name a new one in 2–4 words): {json.dumps(themes_seen, ensure_ascii=False)}

Transcript:
{lines[:60000]}

Return:
{{"theme":"2–4 words, a subject not a course title","theme_note":"one sentence on what this theme is for someone browsing",
"concepts":["3–6 Sanskrit or philosophical terms or ideas actually spoken"],
"teacher":"name if said, else null",
"program":"CHITHEADS | Sādhana School | Wisdom School | Practicum | Embodied Philosophy",
"summary":"one plain sentence",
"moments":[{{"start":"H:MM:SS","end":"H:MM:SS","line":"the first sentence, quoted","why":"under 15 words"}}],  // up to 6, each a complete thought of 25–75 seconds
"scores":{{"reel":0-100,"youtube":0-100,"ad":0-100}},
"parts":{{"reel":{{"stands_alone":0-100,"pace":0-100}},"youtube":{{"arc":0-100,"newcomers":0-100,"topic_pull":0-100}},"ad":{{"hook":0-100,"stands_alone":0-100}}}},
"flags":["only from: guided meditation or long silences | slides on screen most of the time | teacher looking down at notes | low light, echo or a noisy line | students on camera | mentee-only session"]}}
Reel = camera-only short moments; give the picture and eye contact their weight from the measurements. Ad = a hook someone new to EP would stop for."""
    return claude_json(SYSTEM, ask, 6000)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--vimeo-id", required=True)
    a = ap.parse_args()
    vid = a.vimeo_id
    try:
        meta = vimeo("GET", f"/videos/{vid}", params={"fields": "name,description,duration"})
        segs = transcript(vid)
        rows, frame = sample(smallest_source_link(vid))
        samples = [(t, on) for t, on, _, _ in rows]
        runs = stretches(samples)
        on_share = sum(1 for _, on, _, _ in rows if on) / max(1, len(rows))
        onrows = [r for r in rows if r[1]]
        eyes = sum(1 for r in onrows if r[2]) / max(1, len(onrows))
        facts = {"on_camera_percent": round(on_share * 100), "eyes_to_lens_percent_of_on_camera": round(eyes * 100),
                 "words_per_minute": pace_wpm(segs, runs), "silence_share_percent": round(silence_share(segs, meta["duration"]) * 100)}
        try:
            seen = ops("GET", "/analysis", params={"themes": 1}).get("themes", [])
        except Exception:  # noqa: BLE001
            seen = []
        j = judge(meta, segs, facts, seen)
        body = {"vimeo_id": vid, "on_cam": facts["on_camera_percent"], "eyes": facts["eyes_to_lens_percent_of_on_camera"],
                "pace": facts["words_per_minute"], "silence": facts["silence_share_percent"],
                "theme": j.get("theme"), "theme_note": j.get("theme_note"), "concepts": j.get("concepts") or [],
                "teacher": j.get("teacher"), "program": j.get("program"), "summary": j.get("summary"), "moments": j.get("moments") or [],
                "scores": j.get("scores") or {}, "parts": j.get("parts") or {}, "flags": j.get("flags") or [],
                "cam_stretches": [[int(x), int(y)] for x, y in runs]}
        if frame is not None:
            body["frame_b64"] = base64.b64encode(frame.read_bytes()).decode()
        ops("POST", "/analysis", json=body, timeout=300)
        print("Analysed", vid, facts, (j.get("scores") or {}))
    except Exception as e:  # noqa: BLE001
        print("Analysis failed:", e)
        try:
            ops("POST", "/analysis", json={"vimeo_id": vid, "error": str(e)[:300]})
        except Exception as e2:  # noqa: BLE001
            print("Could not tell Ops:", e2)
        sys.exit(1)


if __name__ == "__main__":
    main()
