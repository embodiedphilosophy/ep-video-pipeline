"""Reel captions in EP's style: Cormorant Garamond Bold in ivory on a soft dark band, the word being spoken lit in Terra.

Captions are a list of lines, each a few words, with times in seconds from the start of the clip:
    [{"s": 0.2, "e": 1.4, "words": [{"w": "Consciousness", "s": 0.2, "e": 0.9}, {"w": "is", "s": 0.9, "e": 1.4}]}]
The same list goes to Ops, where staff can correct the words, and comes back for a re-render (clips.py --recaption).

Word times come from Whisper run on the clip's own audio, prompted with the transcript's words for that stretch so
teachers' Sanskrit spellings carry over. If Whisper fails, the transcript lines are spread evenly, as before."""
import os
import re
import subprocess

FONT = "Cormorant Garamond"          # assets/fonts/CormorantGaramond-Bold.ttf
IVORY, TERRA = "F7F1E6", "E0794F"     # Terra lifted for video: #A5432A is too dark on the dark caption band
MAX_WORDS, MAX_CHARS, GAP = 3, 16, 0.45


def _bgr(hex6, alpha="00"):
    return f"&H{alpha}{hex6[4:6]}{hex6[2:4]}{hex6[0:2]}".upper()


def _clean(w):
    return re.sub(r"\s+", " ", str(w)).strip().replace("{", "(").replace("}", ")").replace("\\", "/")


SMALL = {"a", "an", "the", "of", "to", "in", "on", "at", "and", "or", "but", "is", "as", "for", "by", "with", "that", "this", "we", "i", "you", "it", "its"}


def lines_from_words(words):
    """Group timed words into short caption lines: a new line after sentence punctuation, a pause, or when full.
    A full line never ends on a small word like "of" or "the": that word starts the next line instead."""
    out, cur = [], []
    for i, w in enumerate(words):
        cur.append(w)
        nxt = words[i + 1] if i + 1 < len(words) else None
        text = " ".join(x["w"] for x in cur)
        full = len(cur) >= MAX_WORDS or (nxt and len(text) + 1 + len(nxt["w"]) > MAX_CHARS)
        pause = nxt and nxt["s"] - w["e"] > GAP
        stop = re.search(r"[.?!…;:,]$", w["w"]) and len(cur) >= 2 or re.search(r"[.?!…]$", w["w"])
        if not nxt or full or pause or stop:
            carry = []
            if full and not (pause or stop) and nxt and len(cur) > 1 and cur[-1]["w"].lower() in SMALL:
                carry = [cur.pop()]
            out.append({"s": cur[0]["s"], "e": cur[-1]["e"], "words": cur})
            cur = carry
    if cur:
        out.append({"s": cur[0]["s"], "e": cur[-1]["e"], "words": cur})
    return out


def words_from_segments(segs, start, end):
    """Fallback: the transcript's lines, their words spread evenly across each line."""
    words = []
    for s, e, text in segs:
        if e <= start or s >= end:
            continue
        ws = [x for x in re.sub(r"\s+", " ", text).strip().split(" ") if x]
        step = (e - s) / max(1, len(ws))
        for k, w in enumerate(ws):
            a, b = s + k * step, s + (k + 1) * step
            if b > start and a < end:
                words.append({"w": w, "s": round(max(0, a - start), 2), "e": round(min(end, b) - start, 2)})
    return words


def whisper_words(src, start, end, hint=""):
    """Word-timed transcript of start–end of the source, times from the clip's start."""
    import numpy as np
    from faster_whisper import WhisperModel
    pcm = subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", f"{start:.2f}", "-i", src, "-t", f"{end - start:.2f}",
                          "-vn", "-ac", "1", "-ar", "16000", "-f", "s16le", "-"], check=True, capture_output=True).stdout
    audio = np.frombuffer(pcm, np.int16).astype(np.float32) / 32768.0
    global _model
    if "_model" not in globals():
        _model = WhisperModel(os.environ.get("CAPTION_MODEL", "small.en"), device="cpu", compute_type="int8",
                              cpu_threads=os.cpu_count() or 4)
    segs, _ = _model.transcribe(audio, word_timestamps=True, beam_size=5, vad_filter=False,
                                initial_prompt=hint[-800:] or None, condition_on_previous_text=False)
    words = []
    for seg in segs:
        for w in seg.words or []:
            t = _clean(w.word)
            if t:
                words.append({"w": t, "s": round(max(0.0, w.start), 2), "e": round(min(end - start, w.end), 2)})
    return words


def make(src, segs, start, end):
    """Caption lines for one clip."""
    hint = " ".join(t for s, e, t in segs if e > start and s < end)
    try:
        words = whisper_words(src, start, end, hint)
        if len(words) < 3:
            raise RuntimeError("Whisper heard almost nothing")
        print(f"Captions: {len(words)} words timed by Whisper")
    except Exception as e:  # noqa: BLE001 — captions must not stop a clip
        print("Word timing failed, spreading the transcript instead:", e)
        words = words_from_segments(segs, start, end)
    return lines_from_words(words)


# The editor's choices (Ops › Videos › editor) → the font files in assets/fonts, and the colours
EDITOR_FONTS = {"Inter Extra Bold": "Montserrat Black", "Cormorant Garamond": FONT, "Newsreader": "Playfair Display"}
EDITOR_COLOURS = {"ochre": "E8C98F", "terra": TERRA, "ivory": IVORY}


def editor_styles(st, W, H):
    """The two Style lines (the band behind a line, and the words) for the editor's caption style, scaled to W×H.
    Ops sizes run 14–36 on a 300-pixel-wide preview; 21 is the usual 128 on 1080 wide."""
    size = round(float(st.get("size", 21)) * 6.1 * W / 1080)
    font = EDITOR_FONTS.get(st.get("font"), FONT)
    name = st.get("name", "bold")
    italic = -1 if name == "quote" else 0
    bold = 0 if name == "quiet" else -1
    an, mv = {"top": (8, round(H * 0.12)), "middle": (5, 0), "bottom": (2, round(H * 0.22))}.get(st.get("position"), (5, 0))
    mlr = round(W * 0.07)
    band = ("A5432A", "20") if name == "band" else ("1A1410", "48") if name == "quiet" else None   # the box behind a line; none for Bold and Quote
    box = f"Style: Band,{font},{size},{_bgr(IVORY, 'FF')},{_bgr(IVORY, 'FF')},{_bgr(*band) if band else _bgr('000000', 'FF')},{_bgr('000000', 'FF')},{bold},{italic},0,0,100,100,1,0,3,{round(size * 0.14)},0,{an},{mlr},{mlr},{mv},1"
    words = f"Style: Cap,{font},{size},{_bgr(IVORY)},{_bgr(IVORY)},{_bgr('120D0A', '30')},{_bgr('000000', '80')},{bold},{italic},0,0,100,100,1,0,1,{round(size * 0.06) if not band else 0},{round(size * 0.04) if not band else 0},{an},{mlr},{mlr},{mv},1"
    return box, words


def ass(lines, dur, path, style=None, size=(1080, 1920)):
    """The .ass file: each line sits on a soft dark band from its first word until the next line; the spoken word turns Terra.
    With style (the editor's choices) the look follows them; without, it is EP's usual Reel style."""
    W, H = size
    hi = EDITOR_COLOURS.get((style or {}).get("colour"), TERRA)
    lit = (style or {}).get("highlight", True)
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Band,{FONT},128,{_bgr(IVORY, 'FF')},{_bgr(IVORY, 'FF')},{_bgr('1A1410', '48')},{_bgr('000000', 'FF')},-1,0,0,0,100,100,1,0,3,18,0,2,70,70,520,1
Style: Cap,{FONT},128,{_bgr(IVORY)},{_bgr(IVORY)},{_bgr('000000', 'FF')},{_bgr('000000', 'FF')},-1,0,0,0,100,100,1,0,1,0,0,2,70,70,520,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    if style:
        a, b = editor_styles(style, W, H)
        head = "\n".join(a if l.startswith("Style: Band") else b if l.startswith("Style: Cap") else l for l in head.split("\n"))
    t = lambda x: f"{int(x // 3600)}:{int(x % 3600 // 60):02d}:{max(0, x) % 60:05.2f}"
    rows = []
    for li, line in enumerate(lines):
        words = [w for w in line.get("words", []) if _clean(w.get("w"))]
        if not words:
            continue
        nxt = next((l["s"] for l in lines[li + 1:] if l.get("words")), None)
        hold = min(dur, line["e"] + 0.6 if nxt is None else min(nxt, line["e"] + 0.6))
        # The band behind the whole line, drawn once (a band per coloured word would overlap and leave seams)
        rows.append(f"Dialogue: 0,{t(line['s'])},{t(hold)},Band,,0,0,0,,{' '.join(_clean(x['w']) for x in words)}")
        for k, w in enumerate(words):
            a = line["s"] if k == 0 else w["s"]
            b = words[k + 1]["s"] if k + 1 < len(words) else hold
            if b - a < 0.02:
                continue
            text = " ".join(f"{{\\c{_bgr(hi)}}}{_clean(x['w'])}{{\\c{_bgr(IVORY)}}}" if (lit and j == k) else _clean(x["w"])
                            for j, x in enumerate(words))
            rows.append(f"Dialogue: 1,{t(a)},{t(b)},Cap,,0,0,0,,{text}")
    path.write_text(head + "\n".join(rows) + "\n", encoding="utf-8")
    return path


def clean_lines(lines):
    """Lines sent back from Ops: keep only well-formed words and times."""
    out = []
    for l in lines or []:
        ws = []
        for w in l.get("words") or []:
            try:
                ws.append({"w": _clean(w["w"]), "s": float(w["s"]), "e": float(w["e"])})
            except (KeyError, TypeError, ValueError):
                continue
        ws = [w for w in ws if w["w"]]
        if ws:
            out.append({"s": ws[0]["s"], "e": ws[-1]["e"], "words": ws})
    return sorted(out, key=lambda l: l["s"])
