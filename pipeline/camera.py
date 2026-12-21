"""(A job with "cropped" set makes the YouTube-only speaker-tile version from the replay instead: see crop_tile.)
The camera version of a session: Ops hands us the Zoom camera-only ("active speaker") file(s) and the replay's trim point;
we cut it there (no trailer: the editor adds that when wanted), put it in the hidden Vimeo folder "Camera masters" and tell Ops.
Ops does the talking to Zoom; this job only opens, cuts and uploads the video file. Never posted anywhere."""
import argparse
import os
import subprocess
import sys

from common import WORK, best_source_link, download, hms, ops, vimeo_id, vimeo_upload

CAMERA_FOLDER_ID = os.environ.get("VIMEO_CAMERA_FOLDER_ID", "")   # Vimeo folder "Camera masters"


def cut(parts, start, out):
    """Re-encode from `start` seconds (frame-accurate), joining the parts of a recording Zoom split."""
    ins = ["-ss", str(start), "-i", str(parts[0])] + [a for p in parts[1:] for a in ("-i", str(p))]
    n = len(parts)
    graph = "".join(f"[{i}:v][{i}:a]" for i in range(n)) + f"concat=n={n}:v=1:a=1[v][a]"
    cmd = ["ffmpeg", "-y", "-loglevel", "error"] + ins
    cmd += ["-filter_complex", graph, "-map", "[v]", "-map", "[a]"] if n > 1 else ["-map", "0:v", "-map", "0:a"]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(out)]
    subprocess.run(cmd, check=True)


def find_tile(link):
    """Where the small speaker box sits in a slides replay: (x, y, w, h) in 960-wide frame pixels, or None.
    A face found in the top-right of several frames; the box is the face widened to Zoom's 16:9 tile."""
    import shutil
    import statistics
    import cv2
    from oncamera import _detector
    d = WORK / "tile"
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-skip_frame", "nokey", "-i", link, "-an", "-vf", "fps=1/45,scale=960:-2",
                    "-vsync", "vfr", "-q:v", "3", str(d / "%05d.jpg")], check=True)
    boxes = []
    for p in sorted(d.glob("*.jpg")):
        img = cv2.imread(str(p))
        if img is None:
            continue
        h, w = img.shape[:2]
        g = cv2.cvtColor(img[: int(h * 0.45), int(w * 0.6):], cv2.COLOR_BGR2GRAY)
        faces = _detector().detectMultiScale(g, 1.1, 4, minSize=(int(h * 0.04), int(h * 0.04)))
        if len(faces):
            x, y, fw, fh = max(faces, key=lambda f: f[2] * f[3])
            boxes.append((x + int(w * 0.6), y, fw, fh))
    if len(boxes) < 3:
        return None
    m = lambda i: statistics.median(b[i] for b in boxes)  # noqa: E731
    tw = int(m(2) * 2.6) // 2 * 2
    th = tw * 9 // 16 // 2 * 2
    cx, cy = m(0) + m(2) / 2, m(1) + m(3) / 2
    return max(0, int(cx - tw / 2)), max(0, int(cy - th / 2)), tw, th


def crop_tile(vid, out):
    """The replay's speaker box, enlarged to 1280x720. Low resolution: YouTube only, never Reels or Ads."""
    link = best_source_link(vid)
    box = find_tile(link)
    if not box:
        raise RuntimeError("Couldn’t find the speaker tile in the replay (no face in its top-right corner)")
    x, y, w, h = box
    src = download(link, WORK / "replay.mp4")
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width", "-of", "csv=p=0", str(src)],
                           capture_output=True, text=True, check=True).stdout.strip()
    k = int(probe) / 960
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-vf", f"crop={int(w * k)}:{int(h * k)}:{int(x * k)}:{int(y * k)},scale=1280:720:flags=lanczos",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(out)], check=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--key", required=True)           # cam:<zoom uuid>
    a = ap.parse_args()
    try:
        if not CAMERA_FOLDER_ID:
            raise RuntimeError("VIMEO_CAMERA_FOLDER_ID isn’t set on the pipeline repo (the Vimeo folder “Camera masters”)")
        src = ops("GET", "/camera", params={"key": a.key})
        out = WORK / "camera.mp4"
        if src.get("cropped"):
            print(f"Speaker tile of {src['name']}, from replay {src['source_vimeo_id']}")
            crop_tile(src["source_vimeo_id"], out)
            note = "Speaker tile enlarged from the slides replay. Low resolution: YouTube only. Never posted."
        else:
            print(f"Camera version of {src['name']}: {len(src['parts'])} part(s), cut at {hms(src['cut'])}")
            files = [download(u, WORK / f"cam-{i}.mp4") for i, u in enumerate(src["parts"])]
            cut(files, src["cut"], out)
            note = "Camera only."
        vid = vimeo_upload(str(out), f"{src['name']} · camera", f"{note} Meeting {src.get('meeting_id', '')}, started {src.get('zoom_start', '')}. Never posted.",
                           folder_id=CAMERA_FOLDER_ID, view="nobody", download=False)
        ops("POST", "/camera", json={"key": a.key, "vimeo_uri": f"/videos/{vid}"})
        print("In Camera masters:", vid)
    except Exception as e:  # noqa: BLE001
        print("Camera version failed:", e)
        try:
            ops("POST", "/camera", json={"key": a.key, "error": str(e)[:300]})
        except Exception as e2:  # noqa: BLE001
            print("Could not tell Ops:", e2)
        sys.exit(1)


if __name__ == "__main__":
    main()
