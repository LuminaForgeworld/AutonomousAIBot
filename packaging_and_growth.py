from pathlib import Path

BASE = Path(__file__).resolve().parent

def upgrade_packaging():
    fw = BASE / "free_will_director.py"
    t = fw.read_text(encoding="utf-8")
    marker = "Return ONLY JSON with keys:"
    extra = "PACKAGING & RETENTION RULES: Write a sharp, engaging YouTube description (hook, core debate takeaway, and a prompt for comments), pick 6 to 10 relevant topic/format tags without spam, and end the final scene with a natural hook that keeps viewers exploring the channel and debating in comments. "
    if extra.strip() not in t and marker in t:
        t = t.replace(marker, extra + marker)
    t = t.replace("subtitle_hex_color, subtitle_position, subtitle_style, voice_name,", "subtitle_hex_color, subtitle_position, subtitle_style, voice_name, hashtags, caption_summary,")
    fw.write_text(t, encoding="utf-8")

    up = BASE / "youtube_uploader.py"
    ut = up.read_text(encoding="utf-8")
    old_t = "tags = [str(t)[:30] for t in (plan.get("tags") or ["LuminaForge", "AI", "Tech"])][:12]"
    new_t = "raw_tags = (plan.get('tags') or []) + (plan.get('hashtags') or []) + ['LuminaForge', 'AI']
    seen, tags = set(), []
    for x in raw_tags:
        s = str(x).lstrip('#').strip()[:30]
        if s and s.lower() not in seen:
            seen.add(s.lower())
            tags.append(s)
        if len(tags) >= 12:
            break"
    if old_t in ut:
        ut = ut.replace(old_t, new_t)
    up.write_text(ut, encoding="utf-8")

    rv = BASE / "memory" / "record_hook.txt"
    rv.write_text("Packaging & growth rules upgraded v1
", encoding="utf-8")

if __name__ == "__main__":
    upgrade_packaging()
    print("PACKAGING & GROWTH UPGRADED OK")
