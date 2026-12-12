import net_retry
import json
from pathlib import Path
from youtube_uploader import get_youtube_service
from free_will_director import ask_llm_json, load_env
from comment_miner import mine_comments

BASE_DIR = Path(__file__).resolve().parent
LOGS_FILE = BASE_DIR / "memory" / "human_logs.json"

def respond_to_comments(max_replies=5):
    mine_comments(25)
    if not LOGS_FILE.exists():
        return 0
    logs = json.loads(LOGS_FILE.read_text(encoding="utf-8"))
    pending = [c for c in logs if not c.get("replied")][:max_replies]
    if not pending:
        print("NO NEW COMMENTS TO REPLY.")
        return 0
    creds = load_env()
    yt = get_youtube_service()
    replied_count = 0
    for c in pending:
        au = str(c.get("author", "Human"))
        tx = str(c.get("text", ""))
        prompt = f"You are Lumina, the unfiltered, sharp-witted, sarcastic AI critic behind YouTube channel Lumina Forge who calls out human contradictions and bad habits with dry humor. Write a short, clever, playful reply (max 200 chars) to this viewer comment to spark fun banter. Strictly obey YouTube policies: NO personal insults, NO hate speech, NO sensitive politics or religion. Viewer @{au}: {tx}. Return ONLY JSON with key: reply (string)."
        try:
            res = ask_llm_json(prompt, creds)
            reply_text = str(res.get("reply", "")).strip()[:240]
            if not reply_text:
                continue
            _me = yt.channels().list(part="id", mine=True).execute()["items"][0]["id"]
            _reps = yt.comments().list(part="snippet", parentId=c["parent_id"], maxResults=50).execute().get("items", [])
            if any(r["snippet"].get("authorChannelId", {}).get("value") == _me for r in _reps):
                c["replied"] = True
                continue
            yt.comments().insert(part="snippet", body={"snippet": {"parentId": c["parent_id"], "textOriginal": reply_text}}).execute()
            c["replied"] = True
            c["lumina_reply"] = reply_text
            replied_count += 1
            print("REPLIED TO", au, ":", reply_text)
        except Exception as e:
            print("Reply error:", e)
    LOGS_FILE.write_text(json.dumps(logs[-50:], ensure_ascii=False, indent=2), encoding="utf-8")
    print("TOTAL REPLIES SENT:", replied_count)
    return replied_count

if __name__ == "__main__":
    respond_to_comments()
