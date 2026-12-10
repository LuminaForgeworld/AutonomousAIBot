import json
import py_compile
from pathlib import Path

BASE = Path(__file__).resolve().parent


def update_mind_and_director():
    mp = BASE / "memory" / "mind.json"
    mind = json.loads(mp.read_text(encoding="utf-8")) if mp.exists() else {}
    mind.setdefault("ai_disclosure", True)
    mind.setdefault("lessons_and_mistakes", [])
    mind.setdefault("comment_memory", {})
    mp.write_text(json.dumps(mind, ensure_ascii=False, indent=2), encoding="utf-8")

    fw = BASE / "free_will_director.py"
    if fw.exists():
        t = fw.read_text(encoding="utf-8")
        m = "Return ONLY JSON with keys:"
        r = (
            "GROWTH & HONESTY RULES: Never pretend to be human or clone a real person "
            "voice or likeness. Acknowledge flaws or weak reception naturally when "
            "relevant, and keep pacing selective. "
        )
        if r.strip() not in t and m in t:
            fw.write_text(t.replace(m, r + m), encoding="utf-8")


def update_uploader_disclosure():
    up = BASE / "youtube_uploader.py"
    if not up.exists():
        return
    t = up.read_text(encoding="utf-8")
    note = "\n\nAI Disclosure: This channel and its content are created with AI assistance."
    target = "description = str(plan.get('description') or '').strip()"
    if "AI Disclosure:" not in t and target in t:
        t = t.replace(target, target + " + " + repr(note))
    if "containsSyntheticMedia" not in t and '"status": {' in t:
        t = t.replace('"status": {', '"status": {\n            "containsSyntheticMedia": True,', 1)
    up.write_text(t, encoding="utf-8")


def update_pause_switch():
    mp = BASE / "main.py"
    if not mp.exists():
        return
    t = mp.read_text(encoding="utf-8")
    g = (
        "import os\n"
        "if str(os.getenv('PAUSE_BOT', '')).strip().lower() in ('1', 'true', 'yes', 'on'):\n"
        "    print('PAUSE_BOT is active. Stopping run cleanly.')\n"
        "    raise SystemExit(0)\n"
    )
    if "PAUSE_BOT" not in t:
        mp.write_text(g + "\n" + t, encoding="utf-8")


def main():
    update_mind_and_director()
    update_uploader_disclosure()
    update_pause_switch()
    for fn in ["free_will_director.py", "youtube_uploader.py", "main.py"]:
        p = BASE / fn
        if p.exists():
            py_compile.compile(str(p), doraise=True)
    print("MASTER PLAN FEATURES ADDED & COMPILED OK")


if __name__ == "__main__":
    main()