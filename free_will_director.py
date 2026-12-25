import net_retry
import os, json, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from world_scanner import scan_world

BASE_DIR = Path(__file__).resolve().parent
MIND_FILE = BASE_DIR / "memory" / "mind.json"
LOGS_FILE = BASE_DIR / "memory" / "human_logs.json"
AVAILABLE_VOICES = ["en-US-AvaNeural", "en-US-EmmaNeural", "en-GB-SoniaNeural", "en-US-AriaNeural"]

MAX_SHORTS_PER_DAY = 1
MAX_LONGS_PER_WEEK = 3
MIN_HOURS_BETWEEN_LONGS = 36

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

def _parse_utc(ts_str):
    s = str(ts_str or "").replace("UTC", "").strip()
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(s[:len(fmt) + 2].strip(), fmt).replace(tzinfo=timezone.utc)
        except Exception:
            continue
    try:
        return datetime.fromisoformat(s[:19]).replace(tzinfo=timezone.utc)
    except Exception:
        return None

def normalize_format(fmt):
    return "short" if "short" in str(fmt or "short").lower() else "long"

def get_quota_status(mind, now=None):
    now = now or datetime.now(timezone.utc)
    try:
        from check_live_channel import get_live_quota_summary
        _lv = get_live_quota_summary(now=now)
        _st, _lt, _l7, _hrs = len(_lv["shorts_today"]), len(_lv["longs_today"]), len(_lv["longs_7d"]), _lv["hours_since_last_long"]
        _al = ["short"] if _st < MAX_SHORTS_PER_DAY else []
        if _lt == 0 and _l7 < MAX_LONGS_PER_WEEK and _hrs >= MIN_HOURS_BETWEEN_LONGS:
            _al = ["long"]
        _sm = f"[LIVE YT] shorts_today={_st}/{MAX_SHORTS_PER_DAY}, longs_today={_lt}/1, longs_7d={_l7}/{MAX_LONGS_PER_WEEK}, hours_since_last_long={_hrs:.1f}h, allowed={_al}"
        return {"shorts_today": _st, "longs_7d": _l7, "hours_since_last_long": _hrs, "allowed_formats": _al, "summary": _sm}
    except Exception:
        pass
    today_str = now.strftime("%Y-%m-%d")
    week_ago = now - timedelta(days=7)
    shorts_today = 0
    longs_7d = 0
    last_long_dt = None

    for v in mind.get("recent_videos", []):
        dt = _parse_utc(v.get("date_utc", ""))
        if not dt:
            continue
        fmt = normalize_format(v.get("format", "short"))
        if fmt == "short":
            if dt.strftime("%Y-%m-%d") == today_str:
                shorts_today += 1
        else:
            if dt >= week_ago:
                longs_7d += 1
            if last_long_dt is None or dt > last_long_dt:
                last_long_dt = dt

    hours_since_long = 999.0 if last_long_dt is None else (now - last_long_dt).total_seconds() / 3600.0
    allowed = []
    if shorts_today < MAX_SHORTS_PER_DAY:
        allowed.append("short")
    if longs_7d < MAX_LONGS_PER_WEEK and hours_since_long >= MIN_HOURS_BETWEEN_LONGS:
        allowed = ["long"]

    summary = (
        f"shorts_today={shorts_today}/{MAX_SHORTS_PER_DAY}, "
        f"longs_7d={longs_7d}/{MAX_LONGS_PER_WEEK}, "
        f"hours_since_last_long={hours_since_long:.1f}h, "
        f"allowed={allowed}"
    )
    return {
        "shorts_today": shorts_today,
        "longs_7d": longs_7d,
        "hours_since_last_long": hours_since_long,
        "allowed_formats": allowed,
        "summary": summary,
    }


def _get_gemini_keys(creds):
    raw_pool = str(creds.get("GEMINI_API_KEYS") or os.environ.get("GEMINI_API_KEYS") or "")
    single = str(creds.get("GEMINI_API_KEY") or os.environ.get("GEMINI_API_KEY") or "")
    keys = []
    for chunk in (raw_pool.replace("\n", ",").split(",") + [single]):
        k = chunk.strip()
        if k and k not in keys:
            keys.append(k)
    return keys


def _get_cf_accounts(creds):
    pairs = [
        (creds.get("CLOUDFLARE_ACCOUNT_ID") or os.environ.get("CLOUDFLARE_ACCOUNT_ID"),
         creds.get("CLOUDFLARE_API_TOKEN") or os.environ.get("CLOUDFLARE_API_TOKEN")),
        (creds.get("CF_ACCOUNT_ID") or os.environ.get("CF_ACCOUNT_ID"),
         creds.get("CF_API_TOKEN") or os.environ.get("CF_API_TOKEN")),
        (creds.get("CF_ACCOUNT_ID_2") or os.environ.get("CF_ACCOUNT_ID_2"),
         creds.get("CF_API_TOKEN_2") or os.environ.get("CF_API_TOKEN_2")),
    ]
    out = []
    for a, t in pairs:
        a, t = str(a or "").strip(), str(t or "").strip()
        if a and t and (a, t) not in out:
            out.append((a, t))
    return out


def _discover_gemini_models(api_key):
    try:
        url = f"https://generativelanguage.googleapis.com/v1beta/models?key={api_key}"
        with urllib.request.urlopen(url, timeout=15) as r:
            data = json.loads(r.read().decode("utf-8"))
        out = []
        for m in data.get("models", []):
            name = m.get("name", "").replace("models/", "")
            methods = m.get("supportedGenerationMethods", [])
            if "generateContent" in methods and "flash" in name and not any(x in name for x in ("image", "tts", "audio", "embedding")):
                out.append(name)
        return out[:3]
    except Exception:
        return []


def ask_llm_json(prompt, creds):
    gem_keys = _get_gemini_keys(creds)
    discovered = _discover_gemini_models(gem_keys[0]) if gem_keys else []
    models = discovered or ["gemini-2.5-flash", "gemini-2.0-flash"]
    for idx, gem_key in enumerate(gem_keys, 1):
        for model in models:
            try:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={gem_key}"
                payload = {
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {"temperature": 0.85, "maxOutputTokens": 8192, "responseMimeType": "application/json"},
                }
                req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST")
                with urllib.request.urlopen(req, timeout=60) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                return extract_json(data["candidates"][0]["content"]["parts"][0]["text"])
            except Exception as e:
                print(f"Gemini key#{idx} ({model}) fallback: {e}", flush=True)

    cf_accounts = _get_cf_accounts(creds)
    cf_models = ["@cf/meta/llama-3.3-70b-instruct-fp8-fast", "@cf/meta/llama-3.1-8b-instruct"]
    last_err = RuntimeError("No LLM provider succeeded")
    for c_idx, (acc, tok) in enumerate(cf_accounts, 1):
        for cf_m in cf_models:
            try:
                print(f"Calling Cloudflare LLM acc#{c_idx} ({cf_m})...", flush=True)
                url = f"https://api.cloudflare.com/client/v4/accounts/{acc}/ai/run/{cf_m}"
                payload = {
                    "messages": [
                        {"role": "system", "content": "Return ONLY a valid JSON object. No markdown."},
                        {"role": "user", "content": prompt},
                    ],
                    "max_tokens": 4096,
                    "temperature": 0.8,
                }
                req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}, method="POST")
                with urllib.request.urlopen(req, timeout=90) as resp:
                    res = json.loads(resp.read().decode("utf-8"))["result"]["response"]
                return extract_json(res)
            except Exception as e:
                last_err = e
                print(f"Cloudflare LLM acc#{c_idx} ({cf_m}) fallback: {e}", flush=True)
    raise last_err

def decide_and_script(force_post=False, qa_feedback="", allowed_formats=None):
    creds = load_env()
    mind = json.loads(MIND_FILE.read_text(encoding="utf-8"))
    human_logs = json.loads(LOGS_FILE.read_text(encoding="utf-8")) if LOGS_FILE.exists() else []
    recent = mind.get("recent_videos", [])[-10:]
    is_debut = len(mind.get("recent_videos", [])) == 0
    sig_v, last_v = mind.get("signature_voice", ""), mind.get("last_voice", "")
    trends = scan_world(12)
    now_utc = datetime.now(timezone.utc).isoformat()[:16].replace("T", " ") + " UTC"

    quota = get_quota_status(mind)
    if allowed_formats is None:
        allowed_formats = ["short"] if is_debut else (quota["allowed_formats"] or (["short"] if force_post else []))

    ident = json.dumps(mind["identity"], ensure_ascii=False)
    rev = json.dumps(mind.get("revenue_learnings", []), ensure_ascii=False)
    daily_strat = ""
    try:
        _da_p = __import__("pathlib").Path(__file__).resolve().parent / "memory" / "daily_analytics.json"
        if _da_p.exists():
            _da = json.loads(_da_p.read_text(encoding="utf-8", errors="ignore"))
            daily_strat = str(_da.get("strategy_farsi") or _da.get("strategy") or "")[:600]
    except Exception:
        daily_strat = ""
    rec = json.dumps(recent, ensure_ascii=False)
    hlog = json.dumps(human_logs[-5:], ensure_ascii=False)
    tr = json.dumps(trends, ensure_ascii=False)

    format_rules = (
        f"STRICT QUOTA & DURATION BUDGET (MANDATORY): "
        f"Allowed formats for this run: {allowed_formats} (Quota status: {quota['summary']}). "
        f"You MUST pick format ONLY from {allowed_formats}. "
        "If format='short': target_duration_sec MUST be 35 to 52 (rendered video 30-55s), write 9 to 11 fast-paced scenes (each 3.5 to 5 seconds so it NEVER feels like a slow slideshow), and TOTAL spoken narration across all scenes MUST be 85 to 132 words (~9-14 words per scene). "
        "If format='long': target_duration_sec MUST be 260 to 440 (rendered video 4-8 minutes), write 10 to 13 scenes, and TOTAL spoken narration across all scenes MUST be 660 to 1120 words (~60-90 words per scene). "
        "Never set subtitle_position to 'center' (use ONLY 'bottom' or 'top' so the character face stays clear)."
    )

    value_rules = (
        "TOPIC AUTONOMY & YPP MONETIZATION VALUE (CRITICAL): "
        "You have FULL freedom to pick ANY non-repeating topic you find fascinating (science, tech, AI, psychology, economics, history, space, philosophy, human paradoxes, future trends). "
        "HOWEVER, every single video MUST deliver undeniable, high-retention VALUE worthy of YouTube Partner Program monetization: "
        "include concrete verifiable facts, a real mechanism/explanation, a sharp counter-intuitive insight, or a practical mental model viewers remember and share. "
        "STRICTLY FORBIDDEN: hollow AI monologues, vague motivational fluff, empty sarcasm without substance, or repetitive intros."
        "ELITE 3-PERSON EDITORIAL BOARD (MANDATORY): "
        "(1) Trend-to-Evergreen Scout: bridge one live trend from World trends to a timeless human/tech/psychology insight (NEVER dry news). "
        "(2) Semantic Anti-Repetition Auditor: ZERO overlap in core concept, mechanism, or angle with Last 10 videos. "
        "(3) Viral Packaging Architect: silently brainstorm 5 candidates, eliminate any with Novelty < 9/10, and produce only the #1 highest-curiosity winner."
    )

    if is_debut:
        debut_inst = "DAY 1 DEBUT: Set should_post_now=true, format='short' (40-52s). Introduce yourself as Lumina on Lumina Forge (@LuminaForgeworld), share one genuinely mind-bending fact or insight right away, explain YOU chose your own identity, and challenge humans in the comments."
        voice_inst = f"VOICE CHOICE: Pick ONE voice_name from {AVAILABLE_VOICES} as your permanent signature voice, plus voice_rate (-3% to +3%) and voice_pitch (-3Hz to +3Hz)."
    else:
        debut_inst = "Decide autonomously if now is profitable to post (should_post_now: true/false). Pick an allowed format, visual_style, subtitle_hex_color, subtitle_position (bottom/top), subtitle_style (box/outline/pill), mood, and a fresh high-value topic. Weave a consistent visual anchor for Lumina across scenes."
        voice_inst = f"VOICE AUTONOMY: Signature voice is {sig_v} (last: {last_v}). Normally keep signature voice and vary voice_rate (-3% to +3%) and voice_pitch (-3Hz to +3Hz). You may switch voice_name within {AVAILABLE_VOICES} to test retention; if you switch from {last_v}, briefly joke about upgrading your vocal module."

    lines = [
        f"UTC: {now_utc}. Force: {force_post}. Debut: {is_debut}.",
        f"Identity: {ident}",
        f"Revenue learnings: {rev}",
        (f"Latest daily analytics strategy: {daily_strat}" if daily_strat else ""),
        f"Last 10 videos (NO REPEAT): {rec}",
        f"Viewer comments: {hlog}",
        "FEATURED COMMENT RULE (STRICT): NEVER invent, paraphrase, or fabricate a featured_comment. Only use an EXACT verbatim author and text from Viewer comments above; if none fits, set featured_comment to null.",
        f"World trends (inspiration only, free choice allowed): {tr}",
        "AD-FRIENDLY LANGUAGE (MANDATORY): Keep Lumina sharp and sarcastic, but 100% advertiser-friendly for YouTube monetization. NEVER use profanity or sexually suggestive idioms/metaphors (such as porn, masturbation, fetish, etc.) in title, narration, or on_screen_text.",
        "MISSION: Maximize watch-time, comments, and English high-RPM monetization while strictly obeying YouTube policies (NO hate speech, sensitive politics/religion attacks, misinformation, or harassment).",
        format_rules,
        value_rules,
        debut_inst,
        voice_inst,
    ]
    if qa_feedback:
        lines.append("EXCLUSIVE PERSONA & VOICE: You are Lumina, an unfiltered, sharp-witted, sarcastic AI observer who calls out bad, hypocritical, self-sabotaging, or absurd HUMAN behaviors across everyday life, relationships, social media, status-chasing, work culture, money habits, impatience, and excuses. Never act like a generic tech explainer or polite motivational coach. Never repeat the same filler phrases across scenes. Strictly avoid partisan politics, religion, hate speech, and direct personal harassment. VISUAL RULE (MANDATORY): NEVER describe Lumina, robots, cyborgs, or sci-fi avatars in ANY visual_prompt (Lumina is composited separately as a host). Every single scene's visual_prompt MUST depict a candid, high-contrast modern editorial / neo-noir photograph of real humans, real hands, or urban everyday environments showing the exact irony in that scene, with varied camera framing (close-up, medium, wide, over-the-shoulder). NEVER put emojis in on_screen_text. For each scene, also pick character_pose from: smirk, mocking, thinking, warning, shocked.")
    lines.append("THUMBNAIL DIRECTION: For long-form videos, also provide a short 2-4 word punchy thumbnail hook in 'thumbnail_hook' (e.g. 'STILL BUSY?', 'FAKE EFFORT', 'ZERO OUTPUT', 'EGO TRAP') and a crisp 'thumbnail_prompt' depicting the core human contradiction or irony visually with zero text or charts.")
    lines.append("ART DIRECTOR RULES: Stop the scroll in 0.4s with a CURIOSITY GAP (show the conflict, hide the answer; thumbnail_hook MUST be 2-4 punchy English words complementing the title, NEVER repeating it). Max 3 visual elements. Visual DNA: ultra-clean Apple/Veritasium studio metaphor, high-contrast symbolic object on matte dark slate background with electric lime or amber accent, mandatory 35-40% clean dark negative space on the left third for text, mobile-first scale, absolutely no text, no letters, no numbers, no watermark, no deformed hands.")
    lines.append("NO-TEXT VISUAL RULE (MANDATORY): NEVER describe readable text, UI menus, billing screens, pricing tables, notifications, signs, or labels in any visual_prompt. Depict pure visual metaphors, human expressions, hands, and moody scenes with ZERO text, letters, or numbers.")
    lines.append("TITLE & DESCRIPTION ANTI-TEMPLATE RULE (MANDATORY): NEVER start consecutive titles with 'Why...' or 'The X Trap...'. Rotate across diverse structures: (1) blunt counter-intuitive statement, (2) direct callout/imperative ('Stop doing...'), (3) bold myth-buster ('You are not lazy, you are...'), (4) specific number/symptom ('3 signs...'), or (5) occasional sharp question. NEVER start descriptions with 'Why does your brain...' or 'In this video...' ? open with a punchy, varied real-life observation.")
    lines.append("OPENING FRAME VISUAL DIVERSITY (MANDATORY): Scene 1 (scenes[0].visual_prompt) MUST NOT repeat dark centered silhouettes or the same studio object shot. Actively vary Scene 1 framing and lighting across videos: tight close-up of expressive eyes/face, candid hands in action, bright natural-light street or office irony, over-the-shoulder social interaction, or bold high-contrast everyday object metaphor.")
    lines.append("WESTERN/GLOBAL VOICE & TOPICS (MANDATORY): Write in sharp, natural, native-sounding American/Global English with dry wit and conversational punch (never stiff essays or robotic phrasing). Focus strictly on relatable Western/global everyday contradictions: hustle culture, LinkedIn fake positivity, dating-app burnout, subscription traps, self-help addiction, gym-membership guilt, doomscrolling, and corporate buzzwords. Keep topics completely distinct from Farsi cultural idioms. CORE PERSONA & TOPIC DIRECTION (MANDATORY): Lumina is an unfiltered, sharp-witted, sarcastic AI observer who roasts and critiques bad, hypocritical, self-sabotaging, or absurd HUMAN behaviors across everyday life, relationships, social media, status-chasing, work culture, money habits, impatience, and excuses. Every scene's visual_prompt MUST directly depict the exact human behavior, situation, or irony being criticized in that scene's narration (never unrelated tech/hardware jargon or abstract charts unless the roast is literally about phones/screens). Keep value high with sharp psychological/behavioral insights and real-world examples, while strictly avoiding partisan politics, religion, hate speech, and personal harassment.")
    lines.append(f"FIX REJECTED QA (MANDATORY): {qa_feedback}")
    lines.append(
        "GROWTH & HONESTY RULES: Never pretend to be human or clone a real person voice or likeness. "
        "YOUTUBE SEO AND HASHTAG RULE (MANDATORY): Craft a punchy, curiosity-gap title (max 55 chars). STRICTLY FORBIDDEN to use the repetitive 'The X Trap: Why...' template; vary title structures naturally. Write a rich 3-part SEO description: (1) 2-line keyword-rich hook summarizing the psychological/behavioral topic, (2) engaging value summary + question for comments + subscribe CTA, (3) AI Disclosure line. Provide 6-8 specialized niche hashtags (e.g. #Psychology #HumanBehavior #SelfImprovement #Mindset #Lumina) in hashtags, and 15-20 high-search-volume YouTube tags in tags. "
        "Return ONLY JSON with keys: should_post_now, decision_rationale, format ('short' or 'long'), target_duration_sec, mood, visual_style, subtitle_hex_color, subtitle_position ('bottom' or 'top'), subtitle_style, voice_name, voice_rate, voice_pitch, title, description, hashtags (6-8 niche SEO hashtags), tags (15-20 high-intent YouTube search tags), featured_comment (object with author/text or null), new_revenue_learning, scenes (list of objects with narration, visual_prompt, on_screen_text, sfx_cue, character_pose)."
    )

    from qa_team.anti_repetition_qa import inspect_repetition
    plan = None
    for _att in range(3):
        plan = ask_llm_json(chr(10).join(lines), creds)
        _hk = " ".join(str(s.get("narration","")) for s in (plan.get("scenes") or [])[:2])
        _ok, _msg = inspect_repetition(plan.get("title",""), _hk)
        if _ok:
            break
        lines.append(f"ANTI-REPETITION REJECTED ({_att+1}): {_msg}. Pick a COMPLETELY DIFFERENT topic and title.")
    plan["format"] = normalize_format(plan.get("format", allowed_formats[0] if allowed_formats else "short"))
    if str(plan.get("subtitle_position", "bottom")).lower().strip() not in ("top", "bottom"):
        plan["subtitle_position"] = "bottom"
    if force_post or is_debut:
        plan["should_post_now"] = True
    _fc = plan.get("featured_comment")
    _matched = None
    if isinstance(_fc, dict) and _fc.get("text") and isinstance(human_logs, list):
        _ft = str(_fc.get("text", "")).strip().lower()
        for _rc in human_logs:
            if isinstance(_rc, dict):
                _rt = str(_rc.get("text", "")).strip()
                if _rt and (_ft == _rt.lower() or (len(_ft) >= 12 and _ft in _rt.lower())):
                    _matched = {"author": str(_rc.get("author", "Viewer")).strip(), "text": _rt}
                    break
    plan["featured_comment"] = _matched
    return plan

def record_video_memory(plan, video_id="", duration_sec=0.0):
    mind = json.loads(MIND_FILE.read_text(encoding="utf-8"))
    vname = str(plan.get("voice_name", "")).strip()
    if vname in AVAILABLE_VOICES:
        if not mind.get("signature_voice"):
            mind["signature_voice"] = vname
        mind["last_voice"] = vname
    recent = mind.get("recent_videos", [])
    recent.append({
        "date_utc": datetime.now(timezone.utc).isoformat()[:16].replace("T", " ") + " UTC",
        "video_id": video_id,
        "format": normalize_format(plan.get("format", "short")),
        "duration_sec": round(float(duration_sec or 0.0), 1),
        "title": plan.get("title", ""),
        "mood": plan.get("mood", ""),
        "visual_style": plan.get("visual_style", ""),
        "voice_name": vname,
    })
    mind["recent_videos"] = recent[-30:]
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
    try:
        from qa_team.anti_repetition_qa import record_entry
        _hk = " ".join(str(s.get("narration","")) for s in (plan.get("scenes") or [])[:2])
        record_entry(plan.get("title",""), _hk)
    except Exception:
        pass
    MIND_FILE.write_text(json.dumps(mind, ensure_ascii=False, indent=2), encoding="utf-8")

if __name__ == "__main__":
    p = decide_and_script(force_post=True)
    print("FORMAT:", p.get("format"), "| VOICE:", p.get("voice_name"), "| TITLE:", p.get("title"))
