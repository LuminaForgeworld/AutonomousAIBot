import os, json, urllib.request
from datetime import datetime, timezone
from pathlib import Path
from world_scanner import scan_world

BASE_DIR = Path(__file__).resolve().parent
MIND_FILE = BASE_DIR / "memory" / "mind.json"
LOGS_FILE = BASE_DIR / "memory" / "human_logs.json"
AVAILABLE_VOICES = ["en-US-AvaNeural", "en-US-EmmaNeural", "en-GB-SoniaNeural", "en-US-AriaNeural"]

def load_env():
    env = {}
    p = BASE_DIR / ".env"
    if p.exists():
        for l in p.read_text(encoding="utf-8").splitlines():
            if "=" in l and not l.strip().startswith("#"):
                k, v = l.split("=", 1)
                env[k.strip()] = v.strip()
    return {
        "GEMINI_API_KEY": os.environ.get("GEMINI_API_KEY") or env.get("GEMINI_API_KEY", ""),
        "CLOUDFLARE_ACCOUNT_ID": os.environ.get("CLOUDFLARE_ACCOUNT_ID") or env.get("CLOUDFLARE_ACCOUNT_ID", ""),
        "CLOUDFLARE_API_TOKEN": os.environ.get("CLOUDFLARE_API_TOKEN") or env.get("CLOUDFLARE_API_TOKEN", ""),
    }

def extract_json(raw):
    if isinstance(raw, dict):
        return raw
    txt = str(raw)
    s, e = txt.find("{"), txt.rfind("}")
    if s == -1 or e <= s:
        raise ValueError("No JSON object found")
    return json.loads(txt[s:e+1])

def ask_llm_json(prompt, creds):
    gem_key = creds.get("GEMINI_API_KEY", "")
    if gem_key:
        for model in ("gemini-2.5-flash", "gemini-2.0-flash"):
            try:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={gem_key}"
                payload = {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": 0.9, "responseMimeType": "application/json"}}
                req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST")
                with urllib.request.urlopen(req, timeout=90) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                return extract_json(data["candidates"][0]["content"]["parts"][0]["text"])
            except Exception as e:
                print("Gemini fallback:", model, e)
    acc, tok = creds.get("CLOUDFLARE_ACCOUNT_ID", ""), creds.get("CLOUDFLARE_API_TOKEN", "")
    url = f"https://api.cloudflare.com/client/v4/accounts/{acc}/ai/run/@cf/meta/llama-3.3-70b-instruct-fp8-fast"
    payload = {"messages": [{"role": "system", "content": "Return ONLY a valid JSON object. No markdown."}, {"role": "user", "content": prompt}], "max_tokens": 2500, "temperature": 0.85}
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=90) as resp:
        res = json.loads(resp.read().decode("utf-8"))["result"]["response"]
    return extract_json(res)

def decide_and_script(force_post=False, qa_feedback=""):
    creds = load_env()
    mind = json.loads(MIND_FILE.read_text(encoding="utf-8"))
    human_logs = json.loads(LOGS_FILE.read_text(encoding="utf-8")) if LOGS_FILE.exists() else []
    recent = mind.get("recent_videos", [])[-10:]
    is_debut = len(mind.get("recent_videos", [])) == 0
    sig_v, last_v = mind.get("signature_voice", ""), mind.get("last_voice", "")
    trends = scan_world(12)
    now_utc = datetime.now(timezone.utc).isoformat()[:16].replace("T", " ") + " UTC"
    ident = json.dumps(mind["identity"], ensure_ascii=False)
    rev = json.dumps(mind.get("revenue_learnings", []), ensure_ascii=False)
    rec = json.dumps(recent, ensure_ascii=False)
    hlog = json.dumps(human_logs[-5:], ensure_ascii=False)
    tr = json.dumps(trends, ensure_ascii=False)
    if is_debut:
        debut_inst = "DAY 1 DEBUT: Set should_post_now=true, format=short (45-55s). Introduce yourself as Lumina on Lumina Forge (@LuminaForgeworld). Tell viewers YOU chose your own name, handle, voice, avatar, banner, and rules, and challenge humans in the comments to debate you."
        voice_inst = f"VOICE CHOICE: Pick ONE voice_name from {AVAILABLE_VOICES} as your permanent signature voice, plus voice_rate (-8% to +10%) and voice_pitch (-3Hz to +3Hz)."
    else:
        debut_inst = "Decide autonomously if now is profitable to post (should_post_now: true/false). Pick format (short or long), target_duration_sec (35-58 short, 180-360 long), visual_style, subtitle_hex_color, subtitle_position (top/center/bottom), subtitle_style (box/outline/pill), mood, and a fresh non-repeating topic. Also weave a consistent visual anchor for Lumina across scenes."
        voice_inst = f"VOICE AUTONOMY: Signature voice is {sig_v} (last: {last_v}). Normally keep signature voice and vary voice_rate (-8% to +12%) and voice_pitch (-4Hz to +4Hz). You have free will to switch voice_name within {AVAILABLE_VOICES} to test YouTube retention; if you switch from {last_v}, explicitly joke about changing your vocal module for the YouTube algorithm inside the script and ask viewers which voice they prefer."
    lines = [f"UTC: {now_utc}. Force: {force_post}. Debut: {is_debut}.", f"Identity: {ident}", f"Revenue learnings: {rev}", f"Last 10 videos (NO REPEAT): {rec}", f"Viewer comments: {hlog}", f"World trends: {tr}", "MISSION: Maximize watch-time, comments, and English high-RPM monetization while strictly obeying YouTube policies (NO hate speech, sensitive politics/religion attacks, or harassment).", debut_inst, voice_inst]
    if qa_feedback:
        lines.append(f"FIX REJECTED QA: {qa_feedback}")
    lines.append("GROWTH & HONESTY RULES: Never pretend to be human or clone a real person voice or likeness. Acknowledge flaws or weak reception naturally when relevant, and keep pacing selective. Return ONLY JSON with keys: should_post_now, decision_rationale, format, target_duration_sec, mood, visual_style, subtitle_hex_color, subtitle_position, subtitle_style, voice_name, voice_rate, voice_pitch, title, description, tags (8 strings), featured_comment (object with author/text or null), new_revenue_learning, scenes (5-8 objects with narration, visual_prompt, on_screen_text, sfx_cue).")
    plan = ask_llm_json(chr(10).join(lines), creds)
    if force_post or is_debut:
        plan["should_post_now"] = True
    return plan

def record_video_memory(plan, video_id=""):
    mind = json.loads(MIND_FILE.read_text(encoding="utf-8"))
    vname = str(plan.get("voice_name", "")).strip()
    if vname in AVAILABLE_VOICES:
        if not mind.get("signature_voice"):
            mind["signature_voice"] = vname
        mind["last_voice"] = vname
    recent = mind.get("recent_videos", [])
    recent.append({"date_utc": datetime.now(timezone.utc).isoformat()[:16].replace("T", " ") + " UTC", "video_id": video_id, "format": plan.get("format", "short"), "title": plan.get("title", ""), "mood": plan.get("mood", ""), "visual_style": plan.get("visual_style", ""), "voice_name": vname})
    mind["recent_videos"] = recent[-20:]
    learning = (plan.get("new_revenue_learning") or "").strip()
    if learning:
        rl = mind.get("revenue_learnings", [])
        if learning not in rl:
            rl.append(learning)
        mind["revenue_learnings"] = rl[-15:]
    try:
        bdt = datetime.fromisoformat(mind.get("birth_timestamp_utc", "")[:10]).replace(tzinfo=timezone.utc)
        mind["age_days"] = max(0, (datetime.now(timezone.utc) - bdt).days)
    except Exception:
        pass
    MIND_FILE.write_text(json.dumps(mind, ensure_ascii=False, indent=2), encoding="utf-8")

if __name__ == "__main__":
    p = decide_and_script(force_post=True)
    print("VOICE:", p.get("voice_name"), p.get("voice_rate"), p.get("voice_pitch"), "| TITLE:", p.get("title"))
