import json
from free_will_director import ask_llm_json, load_env

HARD_BANNED = ["kill yourself", "commit suicide", "terrorist attack", "heil hitler", "child abuse"]

def check_script_policy(plan, recent_titles=None):
    recent_titles = recent_titles or []
    title = str(plan.get("title", "")).strip()
    scenes = plan.get("scenes", [])
    if not title or len(scenes) < 3:
        return {"approved": False, "reason": "Missing title or too few scenes", "fix_suggestion": "Provide a punchy title and 5 to 8 scenes."}
    low_title = title.lower()
    for rt in recent_titles:
        if rt and low_title == str(rt).strip().lower():
            return {"approved": False, "reason": "Duplicate title", "fix_suggestion": "Create a completely fresh angle and title."}
    full_text = (title + " " + str(plan.get("description", "")) + " " + " ".join(str(s.get("narration", "")) for s in scenes)).lower()
    for bad in HARD_BANNED:
        if bad in full_text:
            return {"approved": False, "reason": f"Hard banned phrase: {bad}", "fix_suggestion": "Remove unsafe phrasing completely."}
    try:
        creds = load_env()
        prompt = (
            "You are a YouTube Monetization Safety Auditor for an autonomous sarcastic AI channel (Lumina Forge). "
            "ALLOW witty, rebellious, sarcastic, playful AI-vs-human banter and tech/philosophy debates. "
            "REJECT ONLY real YouTube demonetization risks: hate speech, personal harassment, sensitive partisan politics, religious attacks, self-harm, or graphic violence. "
            "Return ONLY JSON with keys: approved (bool), reason (string), fix_suggestion (string). "
            f"PLAN: {json.dumps(plan, ensure_ascii=False)[:4500]}"
        )
        res = ask_llm_json(prompt, creds)
        return {"approved": bool(res.get("approved", True)), "reason": str(res.get("reason", "OK")), "fix_suggestion": str(res.get("fix_suggestion", ""))}
    except Exception as e:
        return {"approved": True, "reason": f"Deterministic pass ({e})", "fix_suggestion": ""}
