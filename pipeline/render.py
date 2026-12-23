"""Make the finished video from the Ops editor's instructions: keep these ranges, burn in these caption lines in this style, frame on the face,
clean the audio, add the EP trailer and the end card. Ops says everything (GET /render); the finished file goes to Vimeo and its id back to Ops
(POST /render), which copies it to Drive for the Social library. Nothing is edited here: the cuts, the words and the style are the editor's."""
import argparse
import os
import subprocess
import sys

import captions
from clips import FONTS, speaker_x, wait_ready
from common import WORK, best_source_link, download, ops, vimeo, vimeo_upload

SIZES = {"reel": (1080, 1920), "ad": (1080, 1920), "youtube": (1920, 1080)}
ENC = ["-r", "30", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2"]
# Professional audio: rumble and hiss out, a little presence, harsh S softened, levelled, then loudness for Instagram (−14 LUFS)
PRO = ("highpass=f=80,afftdn=nr=12:nf=-35,equalizer=f=3500:t=q:w=1:g=1.5,deesser=i=0.35,"
       "acompressor=threshold=-21dB:ratio=3:attack=10:release=160:makeup=2")
LOUD = "loudnorm=I=-14:TP=-1.5:LRA=11"


def run(cmd):
    subprocess.run(cmd, check=True)


def fnum(x):
    return f"{float(x):.3f}"


def body(src, spec, out, size=None, limit=None):
    """The moment itself: the kept ranges joined, framed, captioned and cleaned. `size` (w, h) and `limit` (seconds, the first part only) are for the
    versions of an ad (ads.py): another size from the same edit, a shorter one. The window the editor chose is kept at any tall or square size."""
    W, H = size or SIZES.get(spec.get("dest"), SIZES["reel"])
    keep = [[float(a), float(b)] for a, b in spec["keep"] if float(b) - float(a) > 0.04]
    if not keep:
        raise RuntimeError("Nothing is left after the cuts")
    lo, hi = max(0.0, keep[0][0] - 1), keep[-1][1] + 1
    span = WORK / f"{spec.get('span_id') or spec['id']}_span.mp4"          # just this stretch, so the heavy work is on a few minutes, not the session
    if not (spec.get("span_id") and span.exists()):                        # the versions of one ad share the stretch
        run(["ffmpeg", "-y", "-loglevel", "error", "-ss", fnum(lo), "-i", src, "-t", fnum(hi - lo), "-c:v", "libx264", "-preset", "veryfast", "-crf", "17",
             "-c:a", "aac", "-b:a", "192k", str(span)])
    keep = [[a - lo, b - lo] for a, b in keep]
    n = len(keep)
    parts = "".join(f"[0:v]trim=start={fnum(a)}:end={fnum(b)},setpts=PTS-STARTPTS[v{i}];[0:a]atrim=start={fnum(a)}:end={fnum(b)},asetpts=PTS-STARTPTS[a{i}];" for i, (a, b) in enumerate(keep))
    join = "".join(f"[v{i}][a{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=1[vj][aj];"
    dur = sum(b - a for a, b in keep)
    if limit and float(limit) < dur:
        dur = float(limit)
    ar = W / H
    if W <= H:
        fr = spec.get("frame")
        if fr:
            # the window the editor chose: centre x and y (0-1) and zoom (1 = the full height of the picture); the width follows the size (9:16, 4:5, 1:1)
            z = min(2.5, max(1.0, float(fr.get("zoom") or 1)))
            cx, cy = min(1.0, max(0.0, float(fr.get("x", 0.5)))), min(1.0, max(0.0, float(fr.get("y", 0.5))))
            cw, ch = f"ih*{ar:.4f}/{z:.3f}", f"ih/{z:.3f}"
            frame = f"crop={cw}:{ch}:max(0\\,min(iw-{cw}\\,iw*{cx:.3f}-{cw}/2)):max(0\\,min(ih-{ch}\\,ih*{cy:.3f}-{ch}/2)),scale={W}:{H},setsar=1"
        else:
            cx = speaker_x(str(span), keep[0][0], keep[-1][1])
            frame = f"crop=ih*{ar:.4f}:ih:max(0\\,min(iw-ih*{ar:.4f}\\,iw*{cx:.3f}-ih*{ar / 2:.4f})):0,scale={W}:{H},setsar=1"
    else:
        frame = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1"
    lines = captions.clean_lines(spec.get("lines"))
    sub = captions.ass(lines, dur, WORK / f"{spec['id']}.ass", spec.get("style"), (W, H)) if lines else None
    vf = frame + (f",subtitles={sub}:fontsdir={FONTS}" if sub else "") + f",fade=t=in:st=0:d=0.3,fade=t=out:st={dur - 0.5:.2f}:d=0.5"
    af = (PRO + "," if (spec.get("audio") or {}).get("pro", True) else "") + f"afade=t=in:st=0:d=0.2,afade=t=out:st={dur - 0.5:.2f}:d=0.5,{LOUD}"
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(span), "-filter_complex", f"{parts}{join}[vj]{vf}[v];[aj]{af}[a]", "-map", "[v]", "-map", "[a]"]
    run(cmd + (["-t", fnum(dur)] if limit else []) + [*ENC, str(out)])
    return dur


def end_card(spec, out, seconds=2.5):
    W, H = SIZES.get(spec.get("dest"), SIZES["reel"])
    font = os.path.join(FONTS, "CormorantGaramond-Bold.ttf")
    big, small = round(W * 0.06), round(W * 0.032)
    dt = (f"drawtext=fontfile={font}:text='Full session in the Library':fontcolor=0x1F2A24:fontsize={big}:x=(w-text_w)/2:y=(h/2)-{big},"
          f"drawtext=fontfile={font}:text='embodiedphilosophy.com':fontcolor=0xA5432A:fontsize={small}:x=(w-text_w)/2:y=(h/2)+{round(big * 0.6)}")
    run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"color=c=0xF7F1E6:s={W}x{H}:d={seconds}:r=30", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
         "-t", str(seconds), "-vf", dt + f",fade=t=in:st=0:d=0.3", *ENC, "-shortest", str(out)])


def trailer(spec, out):
    """The EP trailer, from the Vimeo id in EP_TRAILER_VIDEO_ID, fitted to the frame. Returns False (and says why) when it isn't set up."""
    vid = os.environ.get("EP_TRAILER_VIDEO_ID", "").strip()
    if not vid:
        return False
    W, H = SIZES.get(spec.get("dest"), SIZES["reel"])
    path = download(best_source_link(vid, 1080), WORK / f"trailer_{vid}.mp4")
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(path), "-vf", f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1",
         "-af", "aresample=48000," + LOUD, *ENC, str(out)])
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--id", required=True)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    try:
        spec = ops("GET", "/render", params={"id": a.id})
        print(f"Render {a.id}: {len(spec['keep'])} ranges of video {spec['vimeo_id']}, {len(spec['lines'])} caption lines, {spec['dest']}")
        src = best_source_link(spec["vimeo_id"], 1080)
        main_mp4 = WORK / f"{a.id}_body.mp4"
        dur = body(src, spec, main_mp4)
        pieces, note = [], ""
        if spec.get("dest") == "ad" and spec.get("cards"):
            # the cards Ops sent (its blocks, as pages) over the edited video; the ask card is the ending, so no EP trailer or end card
            import cards
            carded = WORK / f"{a.id}_carded.mp4"
            cards.overlay_cards(main_mp4, SIZES["ad"], carded, spec.get("cards"))
            main_mp4 = carded
            spec = {**spec, "trailer": False, "endcard": False}
        if spec.get("trailer"):
            t = WORK / f"{a.id}_trailer.mp4"
            if trailer(spec, t):
                pieces.append(t)
            else:
                note = "The EP trailer wasn’t added: it isn’t set up for the video worker yet (EP_TRAILER_VIDEO_ID)."
        pieces.append(main_mp4)
        if spec.get("endcard"):
            e = WORK / f"{a.id}_end.mp4"
            end_card(spec, e)
            pieces.append(e)
        final = WORK / f"{a.id}_final.mp4"
        if len(pieces) == 1:
            final = pieces[0]
        else:
            lst = WORK / f"{a.id}_list.txt"
            lst.write_text("".join(f"file '{p.resolve()}'\n" for p in pieces))
            run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", "-movflags", "+faststart", str(final)])
        print(f"Made {final} ({dur:.1f}s of the moment){' — ' + note if note else ''}")
        if a.dry_run:
            return
        name = f"{spec.get('title') or 'Moment'} ({spec['dest']})"
        vid = vimeo_upload(final, name, f"Made in the Ops editor from video {spec.get('session_vimeo_id')}", private=True)
        wait_ready(vid)
        ops("POST", "/render", json={"id": a.id, "vimeo_id": vid, "note": note})
        print("Sent to Ops:", vid)
    except Exception as e:  # noqa: BLE001
        print("Render failed:", e)
        if not a.dry_run:
            try:
                ops("POST", "/render", json={"id": a.id, "error": str(e)[:300]})
            except Exception as e2:  # noqa: BLE001
                print("Could not tell Ops:", e2)
        sys.exit(1)


if __name__ == "__main__":
    main()
