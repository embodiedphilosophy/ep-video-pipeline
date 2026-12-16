"""Monday, right after proposing: transcribe each proposed video (Whisper when it has no captions)
so the transcript is cached and an approval later only has to choose, cut and render."""
import sys

from produce import transcript

for vid in sys.argv[1:]:
    segs = transcript(vid)
    print(vid, len(segs), "segments")
