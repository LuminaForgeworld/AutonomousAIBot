import os, json
from pathlib import Path
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
def _seo_upload_path(src_path, title):
    import os, re, shutil
    from pathlib import Path
    src = Path(src_path)
    slug = re.sub(r'[^\w\s-]', '', str(title or '')).strip()
    slug = re.sub(r'[\s_]+', '-', slug).strip('-')[:80]
    if not slug or not src.exists(): return str(src)
    dst = src.parent / (slug + (src.suffix or '.mp4'))
    if dst.resolve() == src.resolve(): return str(src)
    try:
        if dst.exists(): dst.unlink()
        try: os.link(src, dst)
        except Exception: shutil.copy2(src, dst)
        return str(dst)
    except Exception: return str(src)


BASE_DIR = Path(__file__).resolve().parent
TOKEN_FILE = BASE_DIR / "youtube_token.json"

def get_youtube_service():
    raw_env = os.environ.get("YOUTUBE_TOKEN_JSON", "").strip()
    if raw_env:
        info = json.loads(raw_env)
    elif TOKEN_FILE.exists():
        info = json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
    else:
        raise FileNotFoundError("Missing YOUTUBE_TOKEN_JSON or youtube_token.json")
    creds = Credentials.from_authorized_user_info(info)
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        if not raw_env and TOKEN_FILE.exists():
            TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
    return build("youtube", "v3", credentials=creds)

def upload_video(video_path, thumbnail_path, plan, privacy="public"):
    yt = get_youtube_service()
    is_short = "short" in str(plan.get("format", "short")).lower()
    title = str(plan.get("title", "Lumina Forge"))[:98]
    desc = str(plan.get("description", "")).strip()
    raw_htags = []
    for h in (plan.get("hashtags") or []) + (plan.get("tags") or []):
        clean_h = "".join(ch for ch in str(h).strip().replace(" ", "_") if ch.isalnum() or ch == "_").strip("_")
        if clean_h and f"#{clean_h}".lower() not in [x.lower() for x in raw_htags]:
            raw_htags.append(f"#{clean_h}")
    for base_t in ("#Lumina", "#Psychology", "#HumanBehavior", "#SelfImprovement", "#Mindset"):
        if base_t.lower() not in [x.lower() for x in raw_htags]:
            raw_htags.append(base_t)
    if is_short and "#shorts" not in [x.lower() for x in raw_htags]:
        raw_htags.insert(0, "#Shorts")
    missing_htags = [h for h in raw_htags[:8] if h.lower() not in desc.lower()]
    if missing_htags:
        desc = (desc + "\n\n" + " ".join(missing_htags)).strip()
    if "AI Disclosure:" not in desc:
        desc = (desc + "\n\nAI Disclosure: This channel and its content are created with AI assistance.").strip()
    tags = [str(t)[:30] for t in (plan.get("tags") or ["LuminaForge", "HumanBehavior", "Psychology"])][:25]
    body = {"snippet": {"title": title, "description": desc, "tags": tags, "categoryId": "28", "defaultLanguage": "en", "defaultAudioLanguage": "en"}, "status": {
            "containsSyntheticMedia": True, **({"privacyStatus": "private", "publishAt": (__import__("datetime").datetime.now(__import__("datetime").timezone.utc) + __import__("datetime").timedelta(hours=12)).replace(microsecond=0).isoformat().replace("+00:00", "Z")} if (not is_short and privacy == "public") else {"privacyStatus": privacy}), "selfDeclaredMadeForKids": False}}
    media = MediaFileUpload(_seo_upload_path(video_path, body["snippet"]["title"]), chunksize=-1, resumable=True, mimetype="video/mp4")
    req = yt.videos().insert(part="snippet,status", body=body, media_body=media, notifySubscribers=True)
    resp = None
    while resp is None:
        _, resp = req.next_chunk()
    vid = resp["id"]
    if thumbnail_path and Path(thumbnail_path).exists():
        try:
            yt.thumbnails().set(videoId=vid, media_body=MediaFileUpload(str(thumbnail_path), mimetype="image/jpeg")).execute()
        except Exception as e:
            print("Thumbnail note:", e)
    return vid
