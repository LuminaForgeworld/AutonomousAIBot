import os, json
from pathlib import Path
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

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
    if "#" not in desc:
        raw_htags = []
        for t in (plan.get("tags") or []):
            clean_t = "".join(ch for ch in str(t).title() if ch.isalnum())
            if clean_t and f"#{clean_t}" not in raw_htags:
                raw_htags.append(f"#{clean_t}")
        for base_t in ("#LuminaForge", "#HumanBehavior", "#Psychology", "#SelfAwareness"):
            if base_t not in raw_htags:
                raw_htags.append(base_t)
        if "short" in str(plan.get("format", "")).lower() and "#Shorts" not in raw_htags:
            raw_htags.insert(0, "#Shorts")
        desc = (desc + "\n\n" + " ".join(raw_htags[:6])).strip()
    if "AI Disclosure:" not in desc:
        desc = (desc + "\n\nAI Disclosure: This channel and its content are created with AI assistance.").strip()
    if is_short and "#shorts" not in desc.lower():
        desc = (desc + chr(10)*2 + "#Shorts #LuminaForge #AI").strip()
    tags = [str(t)[:30] for t in (plan.get("tags") or ["LuminaForge", "HumanBehavior", "Psychology"])][:25]
    body = {"snippet": {"title": title, "description": desc, "tags": tags, "categoryId": "28", "defaultLanguage": "en", "defaultAudioLanguage": "en"}, "status": {
            "containsSyntheticMedia": True,"privacyStatus": privacy, "selfDeclaredMadeForKids": False}}
    media = MediaFileUpload(str(video_path), chunksize=-1, resumable=True, mimetype="video/mp4")
    req = yt.videos().insert(part="snippet,status", body=body, media_body=media)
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
