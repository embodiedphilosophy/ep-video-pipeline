"""More versions of an ad made in the Ops editor: other opening lines, other lengths, other sizes. Ops sends the editor's own render instructions (`edit`: the cuts,
caption lines and style, framing, audio, exactly what render.py makes the ad from) and, for every version, its size, its length and its cards as finished pages (`cards`,
built from the ad's blocks with the opening line swapped and the times fitted to the length). Each version is made the way the ad itself was (render.body), the cards are
photographed by cards.py at that version's size and laid over it, then it goes on Vimeo (private) and its id back to Ops, which copies it to the Social library.
Nothing about how a card looks is decided here."""
import argparse
import sys

import cards
from clips import wait_ready
from common import WORK, best_source_link, ops, vimeo_upload
from render import body


def make(spec, v, src, out):
    """One version: the edit at the version's size, cut to its length, with the version's cards over it."""
    size = (int(v["w"]), int(v["h"]))
    edit = {**spec["edit"], "id": f"{spec['id']}_{v['key']}", "span_id": spec["id"]}
    body(src, edit, WORK / f"{edit['id']}_body.mp4", size=size, limit=v["length"])
    return cards.overlay_cards(WORK / f"{edit['id']}_body.mp4", size, out, v["cards"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--id", required=True)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    try:
        spec = ops("GET", "/ads", params={"id": a.id})
        print(f"Ads {a.id}: {spec['campaign']}, {len(spec['variants'])} versions of {spec['edit']['id']}")
        src = best_source_link(spec["edit"]["vimeo_id"], 1080)
        for v in spec["variants"]:
            try:
                out = make(spec, v, src, WORK / f"{a.id}_{v['key']}.mp4")
                if a.dry_run:
                    print("Made", out)
                    continue
                vid = vimeo_upload(out, v["name"][:120], "Ad clip made in Ops from the editor's ad", private=True)
                wait_ready(vid)
                ops("POST", "/ads", json={"id": a.id, "variant": v["key"], "vimeo_id": vid})
            except Exception as e:  # noqa: BLE001 — one version failing must not stop the rest
                print("Version", v["key"], "failed:", e)
                if not a.dry_run:
                    ops("POST", "/ads", json={"id": a.id, "variant": v["key"], "error": str(e)[:200]})
        if not a.dry_run:
            ops("POST", "/ads", json={"id": a.id, "finished": True})
    except Exception as e:  # noqa: BLE001
        print("Ads failed:", e)
        sys.exit(1)


if __name__ == "__main__":
    main()
