"""Where in a talk the teacher is on camera, so Reel clips never come from slides or a shared screen.

A frame counts as "on camera" only when a face fills a fair part of it (FACE_SHARE of the frame's height): a slide
with Zoom's small speaker thumbnail in the corner does not. The whole talk is sampled once (CAM_EVERY seconds apart,
keyframes only, from the smallest rendition, so it is quick); moments are then chosen only inside the on-camera
stretches, and each chosen moment is checked again more closely before it is cut."""
import shutil
import statistics
import subprocess

import cv2

from common import WORK

CAM_EVERY = 15        # seconds between samples across the talk
FACE_SHARE = 0.12     # the face's height as a share of the frame's: a speaker thumbnail on a slide is well under this
MOMENT_SHARE = 0.75   # a moment is cut only if the teacher is on camera in at least this share of its checked frames

_face = None


def _detector():
    """The face finder. If OpenCV can't load it, stop: without it nothing can be checked for slides."""
    global _face
    if _face is None:
        f = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
        if f.empty():
            raise RuntimeError("Face detection isn’t working in the pipeline, so the clips can’t be checked for slides")
        _face = f
    return _face


def big_face(img):
    """(centre x 0–1) of the largest face if it is big enough to mean the teacher is on camera, else None."""
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    h = img.shape[0]
    faces = _detector().detectMultiScale(g, 1.1, 5, minSize=(int(h * FACE_SHARE * 0.8), int(h * FACE_SHARE * 0.8)))
    if not len(faces):
        return None
    x, y, w, fh = max(faces, key=lambda f: f[2] * f[3])
    return (x + w / 2) / img.shape[1] if fh >= h * FACE_SHARE else None


def camera_map(link, every=CAM_EVERY):
    """[(seconds, on_camera)] across the whole talk."""
    d = WORK / "cam"
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-skip_frame", "nokey", "-i", link, "-an",
                    "-vf", f"fps=1/{every},scale=480:-2", "-vsync", "vfr", "-q:v", "4", str(d / "%05d.jpg")], check=True)
    out = []
    for i, p in enumerate(sorted(d.glob("*.jpg"))):
        img = cv2.imread(str(p))
        out.append((i * every, img is not None and big_face(img) is not None))
    return out


def stretches(samples, every=CAM_EVERY, min_len=25):
    """On-camera stretches [(start, end)] at least min_len long. A single missed sample between two hits counts as on
    camera (the face finder sometimes misses a turned head); a single hit between misses does not."""
    on = [s for _, s in samples]
    fixed = [o or (0 < i < len(on) - 1 and on[i - 1] and on[i + 1]) for i, o in enumerate(on)]
    runs, start = [], None
    for i, o in enumerate(fixed + [False]):
        if o and start is None:
            start = i
        elif not o and start is not None:
            a, b = samples[start][0], samples[i - 1][0] + every
            if b - a >= min_len:
                runs.append((a, b))
            start = None
    return runs


def on_camera_segs(segs, runs):
    """Transcript lines that fall wholly inside an on-camera stretch."""
    return [s for s in segs if any(a <= s[0] and s[1] <= b for a, b in runs)]


def check_moment(src, start, end, n=9):
    """(crop centre 0–1, share of n frames with the teacher on camera) for one moment, from the full-size source."""
    xs, hits = [], 0
    for i in range(n):
        t = start + (end - start) * (i + 0.5) / n
        p = WORK / f"cf_{i}.jpg"
        r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", src, "-frames:v", "1",
                            "-vf", "scale=640:-2", str(p)], capture_output=True)
        img = cv2.imread(str(p)) if r.returncode == 0 else None
        x = big_face(img) if img is not None else None
        if x is not None:
            hits += 1
            xs.append(x)
    return (statistics.median(xs) if xs else 0.5), hits / n
