# EP Video Pipeline

The video worker for Ops (GitHub Actions). It does every job that opens, processes or produces a video file, and is
started by `repository_dispatch` from Ops. It began as the YouTube pipeline (this repo was called `ep-youtube-pipeline`
until Dec 2026; GitHub redirects the old name). The YouTube flow is the first thing it does:

Vimeo (Studio-Produced showcase) → 5 weekly proposals → approve in Ops → AI picks the best
continuous 15–20 min stretch → cut + EP-style thumbnail → review in Ops → **Push to YouTube**.

```
Mon 07:17 UTC  propose.yml   → 5 proposals land in Ops (YouTube → This week)
Approve        produce.yml   → transcript → Claude picks window + writes title/description/thumbnail text
                               → ffmpeg cut (fades, YouTube loudness) → thumbnail → cut parked on Vimeo (unlisted)
                               → Ops "Review queue"
Re-render      produce.yml (thumb) → new thumbnail from edited headline/accent
Push           publish.yml   → YouTube upload (private / scheduled) + thumbnail + playlist → link back in Ops
```

Camera version (new)
```
Ops, once a replay is on Vimeo and Zoom also made a camera-only file
               camera.yml    → Ops hands over fresh Zoom links + the replay's trim point (GET /api/youtube/camera)
                               → ffmpeg cut at that point, no trailer → hidden Vimeo folder "Camera masters"
                               → Ops told where it is (POST /api/youtube/camera). Never posted anywhere.
```
A session Zoom made only one file for can instead get a **speaker-tile crop** (Ops › Archive & pipeline › "Crop the speaker tile"): the same job, with `cropped` set, finds the small speaker box in the slides replay and enlarges it to 1280×720. Low resolution, so Ops offers it for YouTube only, never Reels or Ads.

Needs the repo variable `VIMEO_CAMERA_FOLDER_ID` (the Vimeo folder id of "Camera masters").

Analysis (new): each session is watched once, for the Library
```
Ops cron, for each replay on Vimeo with no analysis yet (two per run)
               analyze.yml   → transcript (Vimeo captions, else Whisper) + frames across the talk (OpenCV: on camera, eyes to the lens)
                               → pace, silences, one Claude pass (via the Ops relay): theme, concepts, moments, flags, Reel / YouTube / Ad scores
                               → the best teaching frame → Ops (POST /api/youtube/analysis). Changes nothing; never posts.
```
No new secrets or variables. Both versions of a session share the audio, so this runs once, on the replay.

Words for the editor (new): Ops › Videos › the editor
```
Ops, when an edit is started from a moment
               words.yml     → Whisper (with the ums and ahs kept) on the moment ± 20 seconds, a time for every word
                               → Ops (POST /api/youtube/words). Changes nothing else.
```

Make the video from the editor (new): Ops › Videos › editor › Send
```
Ops, when Send is pressed
               render.yml    → GET /api/youtube/render: the source, the ranges to keep, the caption lines and style, audio, trailer, end card
                               → ffmpeg: join the kept ranges, frame 9:16 on the face (or 16:9), burn in captions, professional audio
                                 (noise, EQ, de-ess, levelling, −14 LUFS), EP trailer (if EP_TRAILER_VIDEO_ID is set), end card
                               → Vimeo (private) → Ops (POST /api/youtube/render), which copies it to Drive for the Social library
```
Repo variable `EP_TRAILER_VIDEO_ID`: the Vimeo id of the EP trailer. Without it the video is made without the trailer and Ops says so.

Cover pictures (new): Ops › Videos › Cover & thumbnail
```
Ops, when a cover is started      stills.yml  → a frame every 10 s scored (sharp, a clear face, light on it) → the best eight times → Ops
Ops, on "Use this cover"          cover.yml   → the chosen frame + gentle fixes (light on the face, EP's warmer grade, softer background,
                                                a little sharpening) + one of four templates → Reel 9:16, Feed 4:5, YouTube 16:9 → Ops
```
The teacher's features, expression and body are never changed. Needs no new secrets or variables.

More versions of an ad: Ops › Videos › Clips for ads
```
Ops, on "Make the versions"        ads.yml     → for each opening line × length × size of an ad made in the editor: make it the way the editor's
                                                ad is made (render.py: cuts, captions, framing, audio), cut to the length and size, lay the cards
                                                Ops sent over it (cards.py) → Vimeo (private) → Ops
```
Ops copies each finished file to the Social library as an "Ad clip". Nothing is posted. The cards are the editor's blocks drawn by the same pages the editor shows; nothing about a card's look is decided here. Needs no new secrets or variables.

Why GitHub Actions and not Vercel: hour-long source files and ffmpeg encodes far exceed Vercel
function limits; Actions runners allow up to 6 hours and are free at this volume.

## One-time setup (about 30 minutes)

### 1. Create the repo
1. On github.com → **New repository** → owner *embodiedphilosophy*, name `ep-video-pipeline`, Private.
2. On the new repo page click **uploading an existing file**, drag in everything from this folder
   (including the hidden `.github` folder — on a Mac press ⌘⇧. in Finder to show it), **Commit**.

### 2. Vimeo token
developer.vimeo.com → **Create app** → *Generate an access token* → Authenticated (you) with scopes
**public, private, video_files, upload, edit, interact**. Copy the token.
In Vimeo, create a folder called **YouTube Queue**; open it and copy the number at the end of its URL.

### 3. YouTube access (OAuth refresh token)
1. console.cloud.google.com → new project "EP YouTube" → **APIs & Services → Library** → enable
   **YouTube Data API v3**.
2. **OAuth consent screen** → External → add yourself as a test user → then **Publish app**
   (otherwise the token expires after 7 days).
3. **Credentials → Create credentials → OAuth client ID** → *Web application* → authorised redirect
   URI `https://developers.google.com/oauthplayground`. Copy client ID + secret.
4. developers.google.com/oauthplayground → ⚙️ → *Use your own OAuth credentials* → paste them →
   in the scope box type `https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube`
   → **Authorize APIs** → sign in **as the Embodied Philosophy channel** → **Exchange authorization code**
   → copy the **Refresh token**.

### 4. Add secrets to the GitHub repo
Repo → **Settings → Secrets and variables → Actions**.
*Secrets*: `VIMEO_TOKEN`, `ANTHROPIC_API_KEY`, `OPS_PIPELINE_SECRET`, `YT_CLIENT_ID`,
`YT_CLIENT_SECRET`, `YT_REFRESH_TOKEN`.
*Variables*: `OPS_URL` = `https://ops.embodiedphilosophy.com`, `VIMEO_QUEUE_FOLDER_ID` = the folder number.

### 5. Build the Ops side
Give `OPS_HANDOFF.md` to a Claude session with the ep-ops repo.

### 6. Thumbnail assets (recommended)
- `assets/backgrounds/` — drop 20–40 JPG/PNG art/collage backgrounds from the EP Drive image
  archive (deity paintings, manuscripts, cosmic art). One is chosen at random per thumbnail.
- `assets/badges/` — transparent PNG logos named `chitheads.png`, `sādhana-school.png`,
  `wisdom-school.png`, `embodied-philosophy.png`. Without them a text badge is drawn.

## Test it
Repo → **Actions** → *Produce YouTube cut* → **Run workflow** → paste one Vimeo video ID.
