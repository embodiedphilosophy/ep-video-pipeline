"""Shared clients: Vimeo, Claude (Anthropic), and the EP Ops dashboard API."""
import json
import os
import re
import time
from pathlib import Path

import requests

VIMEO_TOKEN = os.environ.get("VIMEO_TOKEN", "")
SHOWCASE_ID = os.environ.get("VIMEO_SHOWCASE_ID", "12473613")  # Professional Quality Videos (Studio-Produced)
QUEUE_FOLDER_ID = os.environ.get("VIMEO_QUEUE_FOLDER_ID", "")    # Vimeo folder for finished YouTube cuts
OPS_URL = os.environ.get("OPS_URL", "https://ops.embodiedphilosophy.com").rstrip("/")
OPS_SECRET = os.environ.get("OPS_PIPELINE_SECRET", "")
ANTHROPIC_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
CLAUDE_MODEL = os.environ.get("CLAUDE_MODEL", "claude-sonnet-5-5")

WORK = Path(os.environ.get("WORK_DIR", "work"))
WORK.mkdir(parents=True, exist_ok=True)


# ---------------------------------------------------------------- Vimeo
def vimeo(method, path, **kw):
    url = path if path.startswith("http") else f"https://api.vimeo.com{path}"
    headers = {"Authorization": f"bearer {VIMEO_TOKEN}",
               "Accept": "application/vnd.vimeo.*+json;version=3.4"}
    headers.update(kw.pop("headers", {}))
    for attempt in range(5):
        r = requests.request(method, url, headers=headers, timeout=120, **kw)
        if r.status_code == 429:
            time.sleep(int(r.headers.get("Retry-After", 30)))
            continue
        if r.status_code >= 400:
            print(f"Vimeo {method} {path} answered {r.status_code}: {r.text[:500]}")   # Vimeo says what it refused
        r.raise_for_status()
        return r.json() if r.content else {}
    r.raise_for_status()


def vimeo_id(uri):
    return uri.rstrip("/").split("/")[-1]


def showcase_videos():
    fields = "uri,name,description,duration,created_time,link,stats.plays,tags.name,pictures.base_link,metadata.connections.texttracks.total"
    page = f"/me/albums/{SHOWCASE_ID}/videos?per_page=100&fields={fields}"
    out = []
    while page:
        d = vimeo("GET", page)
        out += d.get("data", [])
        page = (d.get("paging") or {}).get("next")
    return out


def download(url, dest):
    with requests.get(url, stream=True, timeout=600) as r:
        r.raise_for_status()
        with open(dest, "wb") as f:
            for chunk in r.iter_content(8 << 20):
                f.write(chunk)
    return dest


def best_source_link(vid, max_height=1080):
    """Highest-quality original/progressive MP4 at or below max_height."""
    d = vimeo("GET", f"/videos/{vid}?fields=download,files")
    files = [f for f in (d.get("download") or []) + (d.get("files") or [])
             if f.get("link") and (f.get("type") == "video/mp4" or str(f.get("quality")) in ("hd", "sd", "source"))]
    files = [f for f in files if (f.get("height") or 0) <= max_height] or files
    if not files:
        raise RuntimeError("No download link — the token needs the 'video_files' scope on the account that owns the video")
    return max(files, key=lambda f: (f.get("height") or 0, f.get("size") or 0))["link"]


def smallest_source_link(vid):
    """Lowest-resolution rendition: enough for the audio track, far less to pull down."""
    d = vimeo("GET", f"/videos/{vid}?fields=download,files")
    files = [f for f in (d.get("download") or []) + (d.get("files") or [])
             if f.get("link") and f.get("type") == "video/mp4" and f.get("height")]
    if not files:
        return best_source_link(vid)
    return min(files, key=lambda f: f["height"])["link"]


def vimeo_upload(path, name, description="", private=True, folder_id=None, view=None, download=True):
    """Upload via tus; returns new video id. Puts it in the queue folder if configured (or folder_id, e.g. Camera masters).
    view: Vimeo's privacy.view; by default unlisted (private=True) or public."""
    QUEUE_FOLDER_ID = folder_id if folder_id is not None else globals()["QUEUE_FOLDER_ID"]
    size = os.path.getsize(path)
    owner = os.environ.get("VIMEO_FOLDER_OWNER", "47986380")
    name = name if len(name) <= 128 else name[:127].rstrip() + "…"   # Vimeo refuses titles over 128 characters (400)
    body = {"upload": {"approach": "tus", "size": str(size)}, "name": name, "description": description[:5000],
            "privacy": {"view": view or ("unlisted" if private else "anybody"), "embed": "public" if not view else "private", "download": download}}
    if QUEUE_FOLDER_ID:  # file straight into the team-library folder at upload time
        body["folder_uri"] = f"/users/{owner}/projects/{QUEUE_FOLDER_ID}"
    d = vimeo("POST", "/me/videos", json=body)
    link, offset = d["upload"]["upload_link"], 0
    with open(path, "rb") as f:
        while offset < size:
            f.seek(offset)
            chunk = f.read(128 << 20)
            r = requests.patch(link, data=chunk, timeout=900, headers={
                "Tus-Resumable": "1.0.0", "Upload-Offset": str(offset),
                "Content-Type": "application/offset+octet-stream"})
            r.raise_for_status()
            offset = int(r.headers["Upload-Offset"])
    vid = vimeo_id(d["uri"])
    if QUEUE_FOLDER_ID:
        folder = (vimeo("GET", f"/videos/{vid}?fields=parent_folder.uri").get("parent_folder") or {}).get("uri", "")
        if not folder.endswith(f"/projects/{QUEUE_FOLDER_ID}"):
            for path in (f"/users/{owner}/projects/{QUEUE_FOLDER_ID}/videos/{vid}",
                         f"/me/projects/{QUEUE_FOLDER_ID}/videos/{vid}"):
                try:
                    vimeo("PUT", path)
                except Exception as e:  # noqa: BLE001
                    print("Could not file into YouTube Queue via", path, "-", e)
            folder = (vimeo("GET", f"/videos/{vid}?fields=parent_folder.uri").get("parent_folder") or {}).get("uri", "")
        print("Vimeo folder for cut:", folder or "(none — left in Team library root)")
    return vid


def vimeo_set_picture(vid, image_path):
    """Make a local JPEG the video's cover image on Vimeo."""
    d = vimeo("POST", f"/videos/{vid}/pictures")
    with open(image_path, "rb") as f:
        requests.put(d["link"], data=f, headers={"Content-Type": "image/jpeg"}, timeout=120).raise_for_status()
    vimeo("PATCH", d["uri"], json={"active": True})


# ---------------------------------------------------------------- Claude
def claude_json(system, user, max_tokens=4000, _retry=True):
    """Claude's reply as JSON. Goes through the Ops dashboard (POST /api/youtube/claude), which holds EP's one Anthropic key, so
    this repo needs no key of its own (Dec 2026: the GitHub copy of the key had stopped working and the Monday proposals failed).
    A key set here (ANTHROPIC_API_KEY) is only a fallback if Ops can't be reached."""
    body = None
    try:
        body = ops("POST", "/claude", json={"system": system, "user": user, "max_tokens": max_tokens}, timeout=600)
    except requests.RequestException as e:
        if not ANTHROPIC_KEY:
            raise
        print(f"Ops Claude relay failed ({e}); trying the key set here")
    if body is None:
        r = requests.post("https://api.anthropic.com/v1/messages", timeout=600, headers={
            "x-api-key": ANTHROPIC_KEY, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            json={"model": CLAUDE_MODEL, "max_tokens": max_tokens, "system": system,
                  "messages": [{"role": "user", "content": user}]})
        r.raise_for_status()
        body = r.json()
    text = "".join(b.get("text", "") for b in body.get("content") or [] if isinstance(b, dict))
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        print("Claude gave no JSON. stop_reason:", body.get("stop_reason"), "| reply starts:", text[:1500] or repr(body)[:1500])
        if _retry:
            return claude_json(system, user + "\n\nReply with the JSON object only.", max(max_tokens, 8000), _retry=False)
        raise RuntimeError("Claude returned no JSON")
    return json.loads(m.group(0))


# ---------------------------------------------------------------- Ops dashboard
def ops(method, path, timeout=120, **kw):
    r = requests.request(method, f"{OPS_URL}/api/youtube{path}", timeout=timeout,
                         headers={"Authorization": f"Bearer {OPS_SECRET}"}, **kw)
    r.raise_for_status()
    return r.json() if r.content else {}


def hms(sec):
    sec = int(round(sec))
    return f"{sec // 3600}:{sec % 3600 // 60:02d}:{sec % 60:02d}"
