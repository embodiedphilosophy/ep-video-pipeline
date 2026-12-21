"""The words of a moment, each with a time, for the Ops editor. Ops says which video and which stretch (GET /words); Whisper writes the stretch
down (the same word timing the captions use) and the words go back with times in the SOURCE video's own seconds (POST /words)."""
import argparse
import sys

from captions import whisper_words
from common import ops, smallest_source_link


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--id", required=True)
    a = ap.parse_args()
    try:
        src = ops("GET", "/words", params={"id": a.id})
        start, end = float(src["start"]), float(src["end"])
        print(f"Words of video {src['vimeo_id']} from {start:.0f}s to {end:.0f}s")
        words = whisper_words(smallest_source_link(src["vimeo_id"]), start, end, "Um, uh, so, you know, like, I mean, er, ah. " + src.get("glossary", ""))   # the prompt makes Whisper keep the ums and ahs it would otherwise drop
        words = [{"w": w["w"], "s": round(w["s"] + start, 2), "e": round(w["e"] + start, 2)} for w in words]
        if len(words) < 3:
            raise RuntimeError("Whisper heard almost nothing in that stretch")
        ops("POST", "/words", json={"id": a.id, "words": words}, timeout=300)
        print(len(words), "words sent")
    except Exception as e:  # noqa: BLE001
        print("Words failed:", e)
        try:
            ops("POST", "/words", json={"id": a.id, "error": str(e)[:300]})
        except Exception as e2:  # noqa: BLE001
            print("Could not tell Ops:", e2)
        sys.exit(1)


if __name__ == "__main__":
    main()
