from ai_fallback import ask_ai
import json
import os
from datetime import datetime, timezone
from pathlib import Path
import requests

QA_DIR = Path("qa_team")
QA_DIR.mkdir(exist_ok=True)
KNOWLEDGE_PATH = QA_DIR / "qa_knowledge.json"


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


def fetch_updated_rules() -> dict:
    prompt = 'Return ONLY valid JSON (no markdown) with updated YouTube 2026 policy and monetization QA checklist for Lumina. Keys: monetization_rules, copyright_and_ai_disclosure, shorts_retention_rules, forbidden_topics_or_words (all lists of strings).'
    raw = ask_ai(prompt, json_mode=True).strip()
    if raw.startswith('```'): raw = raw.split('```', 2)[1].lstrip('json').strip()
    return json.loads(raw)


def main():
    rules = fetch_updated_rules()
    data = {
        "updated_at_utc": datetime.now(timezone.utc).isoformat(),
        "rules": rules,
    }
    KNOWLEDGE_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print("Updated QA knowledge at", KNOWLEDGE_PATH)
    send_telegram("🛡️ دانش و قوانین پالیسی تیم QA لومینا (انگلیسی) با موفقیت آپدیت شد.")


if __name__ == "__main__":
    main()