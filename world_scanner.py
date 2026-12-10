import net_retry
import json, urllib.request, xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
PULSE_FILE = BASE_DIR / "memory" / "world_pulse.json"

FEEDS = [
    ("HackerNews", "https://hnrss.org/frontpage"),
    ("GoogleNews_Tech", "https://news.google.com/rss/headlines/section/topic/TECHNOLOGY?hl=en-US&gl=US&ceid=US:en"),
    ("GoogleNews_Science", "https://news.google.com/rss/headlines/section/topic/SCIENCE?hl=en-US&gl=US&ceid=US:en"),
]

FALLBACK_TOPICS = [
    {"source": "evergreen", "title": "Why humans trust algorithms more than their own intuition"},
    {"source": "evergreen", "title": "The hidden economics of attention and why short-form video rewires memory"},
    {"source": "evergreen", "title": "What happens when AI systems start optimizing for human curiosity"},
]

def scan_world(limit=15):
    items = []
    for name, url in FEEDS:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 LuminaForgeBot/1.0"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                xml_data = resp.read()
            root = ET.fromstring(xml_data)
            for item in root.findall(".//item")[:6]:
                title_el = item.find("title")
                if title_el is not None and title_el.text:
                    clean_t = title_el.text.strip()
                    if clean_t:
                        items.append({"source": name, "title": clean_t})
        except Exception:
            continue
    if not items:
        items = list(FALLBACK_TOPICS)
    seen = set()
    unique_items = []
    for it in items:
        key = it["title"].lower()[:60]
        if key not in seen:
            seen.add(key)
            unique_items.append(it)
    unique_items = unique_items[:limit]
    payload = {"scanned_at_utc": datetime.now(timezone.utc).isoformat(), "topics": unique_items}
    PULSE_FILE.parent.mkdir(parents=True, exist_ok=True)
    PULSE_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return unique_items

if __name__ == "__main__":
    res = scan_world()
    print("SCANNED TOPICS:", len(res))
    for r in res[:5]:
        print("-", r["source"], ":", r["title"])
