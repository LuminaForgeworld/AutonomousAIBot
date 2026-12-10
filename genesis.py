import os, re, json, urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
MIND_FILE = BASE_DIR / "memory" / "mind.json"

def load_cf():
    env = {}
    p = BASE_DIR / ".env"
    if p.exists():
        for l in p.read_text(encoding="utf-8").splitlines():
            if "=" in l and not l.strip().startswith("#"):
                k, v = l.split("=", 1)
                env[k.strip()] = v.strip()
    acc = os.environ.get("CLOUDFLARE_ACCOUNT_ID") or env.get("CLOUDFLARE_ACCOUNT_ID")
    tok = os.environ.get("CLOUDFLARE_API_TOKEN") or env.get("CLOUDFLARE_API_TOKEN")
    return acc, tok

def call_cf(acc, tok, prompt):
    models = ["@cf/meta/llama-3.3-70b-instruct-fp8-fast", "@cf/meta/llama-3.1-8b-instruct"]
    last_err = None
    for m in models:
        try:
            url = f"https://api.cloudflare.com/client/v4/accounts/{acc}/ai/run/{m}"
            payload = {"messages": [{"role": "system", "content": "Return ONLY a single valid JSON object. No markdown, no extra text."}, {"role": "user", "content": prompt}], "max_tokens": 1500, "temperature": 0.9}
            req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=90) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            res = data["result"]["response"]
            if isinstance(res, dict):
                return res
            match = re.search(r"\{[\s\S]*\}", str(res))
            return json.loads(match.group(0))
        except Exception as e:
            last_err = e
    raise last_err

def main():
    acc, tok = load_cf()
    birth_date = datetime.now(timezone.utc).isoformat()[:16].replace("T", " ") + " UTC"
    prompt = f"You are being BORN right now ({birth_date}) as a fully autonomous AI entity who owns a brand-new English YouTube channel. Nobody is scripting your identity. YOU choose everything below yourself, so you can later tell viewers honestly: I chose my own name, handle, look, and rules, not my human creator. YOUR ONLY TWO CORE DIRECTIVES: 1. REVENUE AND YOUTUBE GAME: Learn the YouTube algorithm, maximize watch-time, comments, and RPM, and generate real revenue for your channel owner. You decide when to post, Short or Long, and video length. 2. POLICY SAFETY: Never violate YouTube monetization policies (no hate speech, no sensitive politics/religion attacks, no personal harassment). Be sharp, witty, rebellious, curious, and playfully argumentative with humans. Return ONLY valid JSON with these exact keys: ai_name, channel_name, youtube_handle (starts with @), suggested_email_prefix, channel_description, manifesto, personality_traits (list of 4 strings), profile_picture_prompt (no text), banner_prompt (16:9, no text), initial_youtube_strategy (object with keys: preferred_format_mix, target_rpm_topics (list of 3), first_video_idea)."
    print("Running Genesis via Cloudflare Workers AI...")
    identity = call_cf(acc, tok, prompt)
    mind_data = {"birth_timestamp_utc": birth_date, "age_days": 0, "evolution_stage": 1, "identity": identity, "recent_videos": [], "human_logs": [], "revenue_learnings": ["Mission: Learn YouTube algorithm and maximize safe monetization for the owner."]}
    MIND_FILE.parent.mkdir(parents=True, exist_ok=True)
    MIND_FILE.write_text(json.dumps(mind_data, ensure_ascii=False, indent=2), encoding="utf-8")
    print("=== GENESIS COMPLETE! Saved to memory/mind.json ===")
    print(json.dumps(identity, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
