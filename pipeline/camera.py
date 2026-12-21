"""The camera version of a session: Ops hands us the Zoom camera-only ("active speaker") file(s) and the replay's trim point;
we cut it there (no trailer: the editor adds that when wanted), put it in the hidden Vimeo folder "Camera masters" and tell Ops.
Ops does the talking to Zoom; this job only opens, cuts and uploads the video file. Never posted anywhere."""
import argparse
import os
import subprocess
import sys

from common import WORK, download, hms, ops, vimeo_id, vimeo_upload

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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--key", required=True)           # cam:<zoom uuid>
    a = ap.parse_args()
    try:
        if not CAMERA_FOLDER_ID:
            raise RuntimeError("VIMEO_CAMERA_FOLDER_ID isn’t set on the pipeline repo (the Vimeo folder “Camera masters”)")
        src = ops("GET", "/camera", params={"key": a.key})
        print(f"Camera version of {src['name']}: {len(src['parts'])} part(s), cut at {hms(src['cut'])}")
        files = [download(u, WORK / f"cam-{i}.mp4") for i, u in enumerate(src["parts"])]
        out = WORK / "camera.mp4"
        cut(files, src["cut"], out)
        vid = vimeo_upload(str(out), f"{src['name']} · camera", f"Camera only. Meeting {src.get('meeting_id', '')}, started {src.get('zoom_start', '')}. Never posted.",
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
