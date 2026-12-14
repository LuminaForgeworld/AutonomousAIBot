import os
import re
import json
import datetime
import urllib.request

SHADOW_MODE = True

BASE_QA_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_DIR = os.path.dirname(BASE_QA_DIR)
LOG_PATH = os.path.join(BASE_QA_DIR, "shadow_creative_log.jsonl")
RULES_PATH = os.path.join(BASE_QA_DIR, "youtube_policy_rules.json")
CFG_PATH = os.path.join(BASE_QA_DIR, "qa_config.json")

DOMAIN_PSYCHOLOGY = {
    "history": (
        "Channel Niche: Historical & Geographical Documentary (English). "
        "Target Psychology: Intellectual curiosity, awe, hidden secrets, and historical paradoxes. "
        "First 5s must drop the viewer straight into a high-stakes mystery or counter-intuitive fact (no 'In this video' intros). "
        "Mid-video needs an Open Loop before revealing the turning point. Thumbnail must evoke scale/mystery with zero misleading clickbait."
    ),
    "math": (
        "Channel Niche: Practical Mental Math & Everyday Number Traps (English). "
        "Target Psychology: Instant 'aha!' dopamine, feeling smarter in 30 seconds, and exposing everyday money/percentage illusions. "
        "First 3s must hook with a concrete relatable number puzzle or intuition trap. "
        "Thumbnail must create a clean visual/numerical contrast without clutter."
    ),
    "story": (
        "Channel Niche: Soothing Children's Bedtime Stories (English, Made for Kids / COPPA strict). "
        "Target Psychology: Emotional safety, gentle wonder, rhythmic calm, and warm attachment for young kids and parents. "
        "First 5s must establish a cozy sensory world and lovable character immediately. "
        "Strictly NO scary conflict, loud surprises, or manipulative hooks; keep tension soft and reassuring."
    ),
    "ai_en": (
        "Channel Niche: Lumina — Unfiltered, Sharp-Witted AI Observer Critiquing Human Contradictions (English). "
        "Target Psychology: Pattern-interrupt self-recognition, dry humor, cognitive bias exposure, and comment-baiting debate. "
        "First 3s must call out a relatable hypocritical human habit with a punchy contrarian hook. "
        "Avoid generic tech-explainer tone; focus on human behavior psychology."
    ),
    "ai_fa": (
        "Channel Niche: Lumina Farsi (لومینا فارسی) — Unfiltered, Sharp-Witted Sarcastic AI Critic in Natural Conversational Iranian Persian (فارسی محاوره‌ای). "
        "Target Psychology: Instant self-recognition of everyday Iranian/human contradictions, status-chasing, excuses, and social habits with dry humor. "
        "First 3s must hit with a punchy conversational Tehran-Persian hook (بدون مقدمه کلیشه‌ای). "
        "Write rewritten_5sec_hook, open_loop_suggestion, and thumbnail text in natural conversational Iranian Persian."
    ),
}


def _detect_channel_info() -> tuple[str, str]:
    if os.path.exists(CFG_PATH):
        try:
            cfg = json.load(open(CFG_PATH, encoding="utf-8"))
            ch = str(cfg.get("channel") or os.path.basename(REPO_DIR))
            dom = str(cfg.get("domain") or "history")
            return ch, dom
        except Exception:
            pass
    folder = os.path.basename(REPO_DIR)
    low = folder.lower()
    if "farsi" in low:
        return folder, "ai_fa"
    if "autonomous" in low or "lumina" in low:
        return folder, "ai_en"
    if "math" in low:
        return folder, "math"
    if "taily" in low or "story" in low:
        return folder, "story"
    return folder, "history"


def _load_gemini_keys() -> list[str]:
    keys = []
    for env_name in ("GEMINI_API_KEYS", "GEMINI_API_KEY"):
        raw = os.environ.get(env_name, "")
        for k in re.split(r"[\s,;]+", raw):
            k = k.strip()
            if k and k not in keys:
                keys.append(k)

    cfg_json = os.path.join(REPO_DIR, "config.json")
    if os.path.exists(cfg_json):
        try:
            c = json.load(open(cfg_json, encoding="utf-8"))
            for k in ([c.get("gemini_api_key")] + list(c.get("gemini_api_keys") or [])):
                k = str(k or "").strip()
                if k and not k.startswith("YOUR_") and k not in keys:
                    keys.append(k)
        except Exception:
            pass

    env_file = os.path.join(REPO_DIR, ".env")
    if os.path.exists(env_file):
        try:
            for line in open(env_file, encoding="utf-8"):
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                ek, ev = line.split("=", 1)
                if ek.strip() in ("GEMINI_API_KEYS", "GEMINI_API_KEY"):
                    for k in re.split(r"[\s,;]+", ev.strip().strip('"').strip("'")):
                        k = k.strip()
                        if k and k not in keys:
                            keys.append(k)
        except Exception:
            pass
    return keys


def _load_live_policies(domain: str) -> str:
    if not os.path.exists(RULES_PATH):
        return ""
    try:
        data = json.load(open(RULES_PATH, encoding="utf-8"))
        buckets = [
            ("RedLines", data.get("global_qa_red_lines", [])[:4]),
            ("Originality", data.get("anti_repetition_monetization_rules", [])[:3]),
            ("Clickbait", data.get("thumbnail_and_clickbait_rules", [])[:3]),
        ]
        if domain == "story":
            buckets.append(("KidsCOPPA", data.get("kids_coppa_rules", [])[:4]))
        parts = [f"{k}: {'; '.join(str(x) for x in v)}" for k, v in buckets if v]
        return " | ".join(parts)[:1400]
    except Exception:
        return ""


def _discover_models(api_key: str) -> list[str]:
    found = []
    try:
        url = f"https://generativelanguage.googleapis.com/v1beta/models?key={api_key}"
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=12) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        for m in data.get("models", []):
            methods = m.get("supportedGenerationMethods", [])
            name = m.get("name", "").replace("models/", "")
            if (
                "generateContent" in methods
                and "flash" in name
                and not any(x in name for x in ("image", "tts", "audio", "embedding", "live"))
            ):
                if name not in found:
                    found.append(name)
    except Exception:
        pass
    for fb in ("gemini-flash-latest", "gemini-2.5-flash", "gemini-2.0-flash"):
        if fb not in found:
            found.append(fb)
    return found[:5]


def _call_gemini_audit(prompt: str, keys: list[str], timeout: int = 25) -> dict:
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.35},
    }
    body = json.dumps(payload).encode("utf-8")
    models = _discover_models(keys[0])
    last_err = None
    for model in models:
        for k in keys[:3]:
            try:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={k}"
                req = urllib.request.Request(
                    url, data=body, headers={"Content-Type": "application/json"}, method="POST"
                )
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    res = json.loads(resp.read().decode("utf-8"))
                txt = res["candidates"][0]["content"]["parts"][0]["text"]
                txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", txt, flags=re.I | re.M).strip()
                return json.loads(txt)
            except Exception as e:
                last_err = e
    raise RuntimeError(f"CreativeDirector LLM unavailable: {last_err}")


def run_creative_director_shadow(
    title: str,
    script_text: str,
    visual_prompts: list[str] | None = None,
    mode: str = "long",
    channel: str | None = None,
    domain: str | None = None,
    timeout: int = 25,
) -> dict:
    """
    Runs Audience Psychology & Creative Retention analysis in non-blocking Shadow Mode.
    Logs structured insights to qa_team/shadow_creative_log.jsonl without altering output.
    """
    det_ch, det_dom = _detect_channel_info()
    ch = channel or det_ch
    dom = domain or det_dom

    try:
        keys = _load_gemini_keys()
        if not keys:
            return {"shadow_mode": SHADOW_MODE, "status": "skipped_no_api_key"}

        psych_guide = DOMAIN_PSYCHOLOGY.get(dom, DOMAIN_PSYCHOLOGY["history"])
        live_policies = _load_live_policies(dom)
        vp_sample = " | ".join(str(x).strip() for x in (visual_prompts or [])[:4] if str(x).strip())[:600]

        prompt = (
            "You are a Master YouTube Audience Psychologist, Retention Strategist, and Creative Director "
            "operating in SHADOW MODE (diagnostic & optimization logging only).\n"
            f"{psych_guide}\n"
            f"Live Synced YouTube Policy Guardrails (must obey): {live_policies or 'Standard YPP & COPPA rules'}\n\n"
            f"Analyze this planned {mode.upper()} video:\n"
            f"- Title: {(title or '').strip()[:160]}\n"
            f"- Script / Narration: {(script_text or '').strip()[:2600]}\n"
            f"- Visual Prompts Sample: {vp_sample}\n\n"
            "Return ONLY valid JSON with these exact keys:\n"
            "{\n"
            '  "hook_score": 7,\n'
            '  "retention_score": 7,\n'
            '  "ctr_potential": 7,\n'
            '  "rewritten_5sec_hook": "Concrete stronger opening line matching channel language/persona",\n'
            '  "open_loop_suggestion": "Specific mid-video curiosity gap line to prevent drop-off",\n'
            '  "high_ctr_thumbnail_idea": "Concrete visual composition + max 4-word overlay text (zero fake clickbait)",\n'
            '  "psychological_diagnosis": "1-2 sentences on viewer psychology, pacing, or emotional trigger",\n'
            '  "policy_safe": true\n'
            "}"
        )

        analysis = _call_gemini_audit(prompt, keys, timeout=timeout)
        entry = {
            "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z"),
            "shadow_mode": SHADOW_MODE,
            "channel": ch,
            "domain": dom,
            "mode": mode,
            "original_title": (title or "").strip()[:180],
            "analysis": analysis,
        }
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        print(
            f"[SHADOW CREATIVE DIRECTOR] {ch} ({mode}) | "
            f"Hook:{analysis.get('hook_score')}/10 Ret:{analysis.get('retention_score')}/10 CTR:{analysis.get('ctr_potential')}/10"
        )
        return entry
    except Exception as e:
        print(f"[SHADOW CREATIVE DIRECTOR] non-blocking note: {e}")
        return {"shadow_mode": SHADOW_MODE, "status": "error", "detail": str(e)[:180]}
