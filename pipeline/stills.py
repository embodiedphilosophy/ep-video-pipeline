"""Good stills of a video for the Ops cover screen: a frame every 10 seconds, scored on sharpness, a large clear face, and light on the face,
then the best eight that are at least 25 seconds apart. The pictures themselves are not sent: Ops shows the video at each time. → POST /cover."""
import argparse
import subprocess
import sys

import cv2

from common import WORK, best_source_link, ops
from thumbnail import score_frame

EVERY, APART, KEEP = 10, 25, 8


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--id", required=True)
    a = ap.parse_args()
    try:
        src = ops("GET", "/cover", params={"id": a.id, "stills": 1})
        folder = WORK / f"stills_{a.id}"
        folder.mkdir(exist_ok=True)
        for old in folder.glob("*.jpg"):
            old.unlink()
        link = best_source_link(src["vimeo_id"], 720)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", link, "-vf", f"fps=1/{EVERY},scale=640:-1", "-q:v", "4", str(folder / "f_%05d.jpg")], check=True)
        frames = sorted(folder.glob("f_*.jpg"))
        if not frames:
            raise RuntimeError("No frames could be read from the video")
        scored = [((int(p.stem[2:]) - 1) * EVERY, score_frame(p)) for p in frames]
        top = max(s for _, s in scored) or 1
        picked = []
        for t, s in sorted(scored, key=lambda x: -x[1]):
            if all(abs(t - u) >= APART for u, _ in picked) and t >= 5:
                picked.append((t, s))
            if len(picked) == KEEP:
                break
        stills = [{"t": t, "score": round(100 * s / top * 0.97)} for t, s in sorted(picked, key=lambda x: -x[1])]
        print("Stills:", stills)
        ops("POST", "/cover", json={"id": a.id, "stills": stills})
    except Exception as e:  # noqa: BLE001
        print("Stills failed:", e)
        try:
            ops("POST", "/cover", json={"id": a.id, "error": str(e)[:300]})
        except Exception:  # noqa: BLE001
            pass
        sys.exit(1)


if __name__ == "__main__":
    main()
