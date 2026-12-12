from ai_fallback import ask_ai
import json
import os
from datetime import datetime, timezone
from pathlib import Path
import requests
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

MEMORY_DIR = Path("memory")
MEMORY_DIR.mkdir(exist_ok=True)
REPORT_PATH = MEMORY_DIR / "daily_analytics.json"


def send_telegram(text: str):
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        return
    try:
        requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": text[:4000]},
            timeout=15,
        )
    except Exception as e:
        print(f"Telegram notify skipped: {e}")


def get_youtube_stats():
    token_path = Path("youtube_token.json")
    if not token_path.exists():
        raise FileNotFoundError("youtube_token.json not found")
    creds = Credentials.from_authorized_user_file(str(token_path))
    yt = build("youtube", "v3", credentials=creds)

    ch_resp = yt.channels().list(part="snippet,statistics,contentDetails", mine=True).execute()
    items = ch_resp.get("items", [])
    if not items:
        return {"channel": {}, "recent_videos": []}

    ch = items[0]
    uploads_id = ch["contentDetails"]["relatedPlaylists"]["uploads"]
    try:
        pl_resp = yt.playlistItems().list(part="contentDetails", playlistId=uploads_id, maxResults=10).execute()
    except Exception as e:
        if "404" in str(e) or "playlistNotFound" in str(e):
            pl_resp = {"items": []}
        else:
            raise
    vid_ids = [i["contentDetails"]["videoId"] for i in pl_resp.get("items", [])]

    videos = []
    if vid_ids:
        v_resp = yt.videos().list(part="snippet,statistics", id=",".join(vid_ids)).execute()
        for v in v_resp.get("items", []):
            videos.append({
                "id": v["id"],
                "title": v["snippet"].get("title", ""),
                "publishedAt": v["snippet"].get("publishedAt", ""),
                "views": int(v["statistics"].get("viewCount", 0)),
                "likes": int(v["statistics"].get("likeCount", 0)),
                "comments": int(v["statistics"].get("commentCount", 0)),
            })

    return {
        "channel": {
            "title": ch["snippet"].get("title", ""),
            "subscribers": int(ch["statistics"].get("subscriberCount", 0)),
            "total_views": int(ch["statistics"].get("viewCount", 0)),
            "video_count": int(ch["statistics"].get("videoCount", 0)),
        },
        "recent_videos": videos,
    }


def generate_strategy(stats: dict) -> str:
    prompt = 'You are the senior YouTube strategist for Lumina. Based on these stats, write a concise, complete report STRICTLY IN PERSIAN (Farsi) with 3 key points (عملکرد فعلی، پیشنهاد موضوع بعدی، نکته افزایش CTR): ' + json.dumps(stats, ensure_ascii=False)
    return ask_ai(prompt, json_mode=False)


def main():
    stats = get_youtube_stats()
    strategy = generate_strategy(stats)
    payload = {
        "updated_at_utc": datetime.now(timezone.utc).isoformat(),
        "stats": stats,
        "strategy_farsi": strategy,
    }
    REPORT_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print("Saved daily analytics to", REPORT_PATH)
    send_telegram(f"📊 گزارش روزانه لومینا (انگلیسی):\n\n{strategy}")


if __name__ == "__main__":
    main()