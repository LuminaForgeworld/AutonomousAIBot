import os
import re
import json
import datetime
import urllib.request

SHADOW_MODE = os.environ.get("CREATIVE_DIRECTOR_SHADOW", "0").strip() == "1"
ACTIVE_MODE = os.environ.get("CREATIVE_DIRECTOR_ACTIVE", "1").strip() != "0"

BASE_QA_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_DIR = os.path.dirname(BASE_QA_DIR)
LOG_PATH = os.path.join(BASE_QA_DIR, "shadow_creative_log.jsonl")
RULES_PATH = os.path.join(BASE_QA_DIR, "youtube_policy_rules.json")
CFG_PATH = os.path.join(BASE_QA_DIR, "qa_config.json")

# In-process deduplication cache so if Creative Director runs BEFORE QA,
# any downstream shadow call inside policy_qa/supervisor won't double-call or double-log.
_SESSION_CACHE: dict[tuple[str, str, str], dict] = {}

DOMAIN_PSYCHOLOGY = {
    "history": (
        "Channel Niche: Historical & Geographical Documentary (English). "
        "Target Psychology: Intellectual curiosity, awe, hidden secrets, and historical paradoxes. "
        "First 5s must drop the viewer straight into a high-stakes mystery or counter-intuitive fact (no 'In this video' intros). "
        "Mid-video needs an Open Loop before revealing the turning point. "
        "Thumbnail Style: Epic scale, dark cinematic contrast, max 3 visual elements, 2-4 word punchy text that adds intrigue without repeating the title."
    ),
    "math": (
        "Channel Niche: Practical Mental Math & Everyday Number Traps (English). "
        "Target Psychology: Instant 'aha!' dopamine, feeling smarter in 30 seconds, and exposing everyday money/percentage illusions. "
        "First 3s must hook with a concrete relatable number puzzle or intuition trap. "
        "Thumbnail Style: Clean dark-mode glass UI, bold high-contrast number/equation focal point, visual before/after or trap contrast, zero clutter."
    ),
    "story": (
        "Channel Niche: Soothing Children's Bedtime Stories (English, Made for Kids / COPPA strict). "
        "Target Psychology: Emotional safety, gentle wonder, rhythmic calm, and warm attachment for young kids and parents. "
        "First 5s must establish a cozy sensory world and lovable character immediately. "
        "Strictly NO scary conflict, loud surprises, or manipulative hooks; keep tension soft and reassuring. "
        "Thumbnail Style: Warm storybook lighting, expressive lovable main character close-up, cozy magical glow, max 2-3 simple words or no text."
    ),
    "ai_en": (
        "Channel Niche: Lumina — Unfiltered, Sharp-Witted AI Observer Critiquing Western/Global Human Contradictions (English). "
        "Target Psychology: Pattern-interrupt self-recognition, dry American/global wit, cognitive bias exposure, and comment-baiting debate. "
        "Focus strictly on relatable Western/global everyday contradictions: hustle culture, LinkedIn fake positivity, dating-app burnout, "
        "subscription traps, self-help addiction, gym-membership guilt, doomscrolling, and corporate buzzwords (NEVER copy Farsi cultural topics). "
        "First 3s must call out a relatable hypocritical habit with a punchy contrarian hook. "
        "Visual & Thumbnail Style: High-contrast neo-noir modern editorial photography of real humans/environments (NEVER put robots or Lumina in scene backgrounds; Lumina is composited separately). "
        "Thumbnail uses rotating left/right character placement with electric cyan, neon crimson, or acid lime accents and 2-4 punchy words."
    ),
    "ai_fa": (
        "Channel Niche: Lumina Farsi (لومینا فارسی) — Unfiltered, Sharp-Witted Sarcastic AI Critic in Natural Conversational Iranian Persian (فارسی محاوره‌ای). "
        "Target Psychology: Instant self-recognition of everyday Iranian/human contradictions — چشم‌وهم‌چشمی، پرستیژ قسطی، تعارف‌های الکی، ادای پولدارها، بهانه‌های از شنبه، و نصیحت‌های بی‌عمل — with dry humor. "
        "First 3s must hit with a punchy conversational Tehran-Persian hook (بدون مقدمه کلیشه‌ای). "
        "Visual & Thumbnail Style: DISTINCT Persian editorial look (NOT a copy of English Lumina) — moody 35mm documentary cinema photography of real humans/environments (NEVER put robots or Lumina in scene backgrounds; Lumina is composited separately). "
        "Thumbnail uses rotating left/right character placement with warm gold, neon red, or cyan accents and 2-4 punchy Persian words (تکرار تیتر ممنوع). "
        "Write rewritten_5sec_hook, open_loop_suggestion, top_fix_priority, and thumbnail_blueprint.overlay_text in natural conversational Iranian Persian. "
        "Keep thumbnail_blueprint.ai_image_prompt strictly in ENGLISH."
    ),
}

THUMBNAIL_ART_DIRECTOR_RULES = (
    "YOUTUBE THUMBNAIL ART DIRECTION RULES (STRICT): "
    "1) Max 3 visual elements (1 clear focal subject, 1 supporting contrast/prop, clean uncluttered background). "
    "2) Mobile-first readability: must be instantly understood in 0.5 seconds at 160px width. "
    "3) Overlay text: 2 to 4 words MAX, NEVER repeat the video title word-for-word; create a curiosity gap or emotional punch instead. "
    "4) High figure-ground contrast (dark moody background + warm/bright rim light or complementary color pop). "
    "5) Zero fake clickbait; must faithfully represent the actual video payoff."
)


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


def _parse_json_safe(raw_text: str) -> dict:
    txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text or "", flags=re.I | re.M).strip()
    st, en = txt.find("{"), txt.rfind("}")
    if st != -1 and en != -1 and en > st:
        txt = txt[st:en + 1]
    txt = re.sub(r",\s*([}\]])", r"\1", txt)
    try:
        data = json.loads(txt, strict=False)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _call_gemini_audit(prompt: str, keys: list[str], timeout: int = 28) -> dict:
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
                return _parse_json_safe(txt)
            except Exception as e:
                last_err = e
    raise RuntimeError(f"CreativeDirector LLM unavailable: {last_err}")


def _clamp_score(val, default=7) -> int:
    try:
        return max(1, min(10, int(round(float(val)))))
    except Exception:
        return default


def _clean_overlay_text(raw: str, max_words: int = 4) -> str:
    txt = re.sub(r"[\"'«»`]+", "", str(raw or "")).strip()
    words = [w for w in txt.split() if w]
    if not words:
        return ""
    return " ".join(words[:max_words])[:42]


def run_creative_director_shadow(
    title: str,
    script_text: str,
    visual_prompts: list[str] | None = None,
    mode: str = "long",
    channel: str | None = None,
    domain: str | None = None,
    timeout: int = 28,
    applied_changes: list[str] | None = None,
) -> dict:
    """
    Runs Audience Psychology, Retention & Thumbnail Art Direction analysis.
    Deduplicates per-process so calling before QA won't cause duplicate logs inside QA.
    """
    det_ch, det_dom = _detect_channel_info()
    ch = channel or det_ch
    dom = domain or det_dom
    cache_key = (ch, str(mode or "long").lower(), str(title or "").strip().lower()[:120])

    if cache_key in _SESSION_CACHE:
        return _SESSION_CACHE[cache_key]

    try:
        keys = _load_gemini_keys()
        if not keys:
            return {"shadow_mode": SHADOW_MODE, "status": "skipped_no_api_key"}

        psych_guide = DOMAIN_PSYCHOLOGY.get(dom, DOMAIN_PSYCHOLOGY["history"])
        live_policies = _load_live_policies(dom)
        vp_sample = " | ".join(str(x).strip() for x in (visual_prompts or [])[:4] if str(x).strip())[:600]

        prompt = (
            "You are a Master YouTube Audience Psychologist, Retention Strategist, and Thumbnail Art Director.\n"
            f"{psych_guide}\n"
            f"{THUMBNAIL_ART_DIRECTOR_RULES}\n"
            f"Live Synced YouTube Policy Guardrails (must obey): {live_policies or 'Standard YPP & COPPA rules'}\n\n"
            f"Analyze this planned {mode.upper()} video:\n"
            f"- Title: {(title or '').strip()[:180]}\n"
            f"- Script / Narration: {(script_text or '').strip()[:2600]}\n"
            f"- Visual Prompts Sample: {vp_sample}\n\n"
            "Return ONLY valid JSON with these exact keys:\n"
            "{\n"
            '  "hook_score": 7,\n'
            '  "retention_score": 7,\n'
            '  "ctr_potential": 7,\n'
            '  "thumbnail_score": 7,\n'
            '  "top_fix_priority": "Single highest-impact fix to boost views/retention on this specific video",\n'
            '  "rewritten_5sec_hook": "Concrete stronger opening line matching channel language/persona",\n'
            '  "open_loop_suggestion": "Specific mid-video curiosity gap line to prevent drop-off",\n'
            '  "high_ctr_thumbnail_idea": "Concise 1-sentence thumbnail concept summary",\n'
            '  "thumbnail_blueprint": {\n'
            '    "overlay_text": "MAX 2-4 words (never repeat title)",\n'
            '    "focal_subject": "Single unmistakable hero subject & facial expression/pose",\n'
            '    "layout_and_contrast": "Composition rule (e.g. split-screen, rule-of-thirds) + high-contrast color palette",\n'
            '    "ai_image_prompt": "Ready-to-use cinematic English image prompt with clean negative space for text, zero embedded text"\n'
            '  },\n'
            '  "psychological_diagnosis": "1-2 sentences on viewer psychology, pacing, or emotional trigger",\n'
            '  "policy_safe": true\n'
            "}"
        )

        analysis = _call_gemini_audit(prompt, keys, timeout=timeout)
        analysis["hook_score"] = _clamp_score(analysis.get("hook_score"))
        analysis["retention_score"] = _clamp_score(analysis.get("retention_score"))
        analysis["ctr_potential"] = _clamp_score(analysis.get("ctr_potential"))
        analysis["thumbnail_score"] = _clamp_score(analysis.get("thumbnail_score"), default=analysis["ctr_potential"])

        entry = {
            "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z"),
            "shadow_mode": SHADOW_MODE,
            "active_mode": ACTIVE_MODE,
            "applied_changes": list(applied_changes or []),
            "channel": ch,
            "domain": dom,
            "mode": mode,
            "original_title": (title or "").strip()[:180],
            "analysis": analysis,
        }
        _SESSION_CACHE[cache_key] = entry
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        print(
            f"[CREATIVE DIRECTOR] {ch} ({mode}) | "
            f"Hook:{analysis['hook_score']}/10 Ret:{analysis['retention_score']}/10 "
            f"CTR:{analysis['ctr_potential']}/10 Thumb:{analysis['thumbnail_score']}/10"
        )
        return entry
    except Exception as e:
        print(f"[CREATIVE DIRECTOR] non-blocking note: {e}")
        return {"shadow_mode": SHADOW_MODE, "status": "error", "detail": str(e)[:180]}


def apply_creative_direction(
    plan: dict,
    mode: str = "long",
    channel: str | None = None,
    domain: str | None = None,
    hook_threshold: int = 8,
    thumb_threshold: int = 8,
) -> dict:
    """
    ACTIVE MODE pre-QA director hook.
    Runs BEFORE Policy/Vision/Supervisor QA so every applied improvement is audited by QA.
    Safely upgrades:
      1) Opening hook (Scene 1) if hook_score < hook_threshold
      2) Thumbnail hook & AI image prompt if thumbnail_score/ctr_potential < thumb_threshold
    Never crashes the pipeline on any error.
    """
    if not isinstance(plan, dict):
        return plan

    try:
        title = str(plan.get("title") or (plan.get("youtube_seo") or {}).get("title") or "").strip()
        scenes = plan.get("scenes") if isinstance(plan.get("scenes"), list) else []
        script_parts = []
        visual_prompts = []
        for s in scenes:
            if not isinstance(s, dict):
                continue
            txt = s.get("narration") or s.get("text") or s.get("voiceover") or ""
            if txt:
                script_parts.append(str(txt).strip())
            vp = s.get("visual_prompt") or s.get("gemini_generation_prompt") or s.get("image_prompt") or ""
            if vp:
                visual_prompts.append(str(vp).strip())

        script_text = " ".join(script_parts) or str(plan.get("script") or plan.get("narration") or "")
        entry = run_creative_director_shadow(
            title=title,
            script_text=script_text,
            visual_prompts=visual_prompts,
            mode=mode,
            channel=channel,
            domain=domain,
        )
        analysis = entry.get("analysis") if isinstance(entry, dict) else None
        if not isinstance(analysis, dict):
            return plan

        if not ACTIVE_MODE or SHADOW_MODE:
            return plan

        if analysis.get("policy_safe") is False:
            print("[CREATIVE DIRECTOR] Skipped active edits because policy_safe=False.")
            return plan

        applied = []

        # 1. Upgrade Scene 1 opening hook if score is below threshold
        hook_score = int(analysis.get("hook_score", 8))
        new_hook = str(analysis.get("rewritten_5sec_hook") or "").strip()
        if hook_score < hook_threshold and len(new_hook) >= 18 and scenes and isinstance(scenes[0], dict):
            for key in ("narration", "text", "voiceover"):
                if key in scenes[0] and isinstance(scenes[0][key], str) and scenes[0][key].strip():
                    orig = scenes[0][key].strip()
                    if len(orig) <= 340:
                        scenes[0][key] = new_hook
                    else:
                        # Replace first sentence only to preserve long-form pacing
                        m = re.search(r"[.!؟?]\s+", orig)
                        scenes[0][key] = (new_hook + " " + orig[m.end():]) if m else (new_hook + " " + orig)
                    applied.append(f"hook_upgraded({hook_score}->active)")
                    break

        # 1.5. Inject Mid-Video Open Loop if retention_score < hook_threshold (skip kids story)
        ret_score = int(analysis.get("retention_score", 8))
        open_loop = str(analysis.get("open_loop_suggestion") or "").strip()
        cur_dom = domain or _detect_channel_info()[1]
        if ret_score < hook_threshold and cur_dom != "story" and len(open_loop) >= 18 and len(scenes) >= 4:
            mid_idx = max(1, (len(scenes) // 2) - 1)
            if isinstance(scenes[mid_idx], dict):
                for key in ("narration", "text", "voiceover"):
                    if key in scenes[mid_idx] and isinstance(scenes[mid_idx][key], str) and scenes[mid_idx][key].strip():
                        orig_mid = scenes[mid_idx][key].strip()
                        if open_loop[:25].lower() not in orig_mid.lower():
                            joiner = "" if orig_mid.endswith((".", "!", "?", "؟")) else "."
                            scenes[mid_idx][key] = f"{orig_mid}{joiner} {open_loop}"
                            applied.append(f"open_loop_injected(sc{mid_idx+1})")
                        break

        # 2. Upgrade Thumbnail Art Direction (overlay_text + ai_image_prompt)
        thumb_score = min(int(analysis.get("thumbnail_score", 8)), int(analysis.get("ctr_potential", 8)))
        tb = analysis.get("thumbnail_blueprint") if isinstance(analysis.get("thumbnail_blueprint"), dict) else {}
        if thumb_score < thumb_threshold and tb:
            ov = _clean_overlay_text(tb.get("overlay_text") or "")
            img_p = str(tb.get("ai_image_prompt") or "").strip()
            if ov:
                plan["thumbnail_hook"] = ov
                applied.append(f"thumb_text:{ov}")
            if len(img_p) >= 25:
                plan["thumbnail_prompt"] = img_p
                applied.append("thumb_prompt_upgraded")

        if applied:
            entry["applied_changes"] = applied
            try:
                if os.path.exists(LOG_PATH):
                    raw_lines = open(LOG_PATH, encoding="utf-8").read().splitlines()
                    if raw_lines:
                        raw_lines[-1] = json.dumps(entry, ensure_ascii=False)
                        open(LOG_PATH, "w", encoding="utf-8").write("\n".join(raw_lines) + "\n")
            except Exception:
                pass
            print(f"[CREATIVE DIRECTOR ACTIVE -> PRE-QA] Applied: {', '.join(applied)}")
        else:
            print("[CREATIVE DIRECTOR ACTIVE -> PRE-QA] Scores already strong (>=8); kept original draft.")

        return plan
    except Exception as e:
        print(f"[CREATIVE DIRECTOR ACTIVE] non-blocking fallback: {e}")
        return plan
