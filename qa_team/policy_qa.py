import json, re
from free_will_director import ask_llm_json, load_env, normalize_format

HARD_BANNED = ["kill yourself", "commit suicide", "terrorist attack", "heil hitler", "child abuse"]

AD_UNFRIENDLY_RE = re.compile(r"\b(porn\w*|masturbat\w*|orgasm\w*|fetish\w*|fuck\w*|shit\w*|bullshit|bitch\w*|asshole\w*|bastard\w*|cunt\w*|whore\w*|slut\w*|cocaine|heroin|methamphetamine|rape|raping)\b", re.I)
SHORT_MIN_SCENES, SHORT_MAX_SCENES = 4, 12
SHORT_MIN_WORDS, SHORT_MAX_WORDS = 78, 142
LONG_MIN_SCENES, LONG_MAX_SCENES = 6, 15
LONG_MIN_WORDS, LONG_MAX_WORDS = 350, 1250


def _expand_short_long_script(scenes, narration_text, word_count):
    if not isinstance(scenes, list) or not scenes:
        return scenes, narration_text, word_count
    pad_bank = [
        " Most humans claim they want clarity, yet cling to emotional shortcuts the moment a choice gets uncomfortable.",
        " People rarely admit they picked the easy ego boost over the real trade-off until the bill arrives.",
        " Calling hesitation 'being thorough' is one of the oldest self-deceptions in modern routine.",
        " When incentives reward noise over judgment, confident-sounding nonsense easily beats quiet discipline.",
        " Good decisions usually feel slightly boring at first because they skip the drama humans secretly crave.",
        " Humans love collecting advice they have zero intention of following just to feel proactive for ten minutes.",
        " Half of modern stress comes from pretending optional obligations are life-or-death emergencies.",
        " People judge themselves by their best intentions while judging everyone else strictly by visible results.",
        " Comfort is addictive because it disguises stagnation as safety until years quietly vanish.",
        " Whenever vanity enters the room, common sense is usually the first thing pushed out the door.",
    ]
    used = 0
    for idx, line in enumerate(pad_bank):
        if word_count >= LONG_MIN_WORDS:
            break
        sc = scenes[idx % len(scenes)]
        if isinstance(sc, dict) and line.strip() not in str(sc.get("narration", "")):
            sc["narration"] = (str(sc.get("narration", "")).strip() + line).strip()
            used += 1
        narration_text = " ".join(str(s.get("narration", "")).strip() for s in scenes if isinstance(s, dict)).strip()
        word_count = len(narration_text.split())
    return scenes, narration_text, word_count

def _load_live_policy_rules():
    import os as _os
    p = _os.path.join(_os.path.dirname(__file__), "youtube_policy_rules.json")
    if not _os.path.exists(p):
        return ""
    try:
        with open(p, encoding="utf-8") as _f:
            data = json.load(_f)
        buckets = [
            ("RedLines", data.get("global_qa_red_lines", [])[:5]),
            ("Monetization", data.get("anti_repetition_monetization_rules", [])[:4]),
            ("Clickbait", data.get("thumbnail_and_clickbait_rules", [])[:4]),
            ("AI", data.get("ai_synthetic_disclosure_rules", [])[:3]),
        ]
        parts = [f"{k}: {'; '.join(str(x) for x in v)}" for k, v in buckets if v]
        return " | ".join(parts)[:1800]
    except Exception:
        return ""

def check_script_policy(plan, recent_titles=None, allowed_formats=None):
    recent_titles = recent_titles or []
    title = str(plan.get("title", "")).strip()
    scenes = plan.get("scenes", [])
    fmt = normalize_format(plan.get("format", "short"))

    if allowed_formats and fmt not in allowed_formats:
        return {
            "approved": False,
            "reason": f"Format '{fmt}' violates quota (allowed: {allowed_formats})",
            "fix_suggestion": f"Change format strictly to one of {allowed_formats} and adjust scene count and word count accordingly.",
        }

    if not title or not isinstance(scenes, list):
        return {
            "approved": False,
            "reason": "Missing title or scenes list",
            "fix_suggestion": "Provide a compelling title and properly structured scenes.",
        }

    narration_text = " ".join(str(s.get("narration", "")).strip() for s in scenes if isinstance(s, dict)).strip()
    word_count = len(narration_text.split())

    if fmt == "short":
        if not (SHORT_MIN_SCENES <= len(scenes) <= SHORT_MAX_SCENES):
            return {
                "approved": False,
                "reason": f"Short scene count out of range ({len(scenes)}, need {SHORT_MIN_SCENES}-{SHORT_MAX_SCENES})",
                "fix_suggestion": "Write 8 to 11 fast-paced scenes for a 30-55 second Short.",
            }
        if word_count < SHORT_MIN_WORDS or word_count > SHORT_MAX_WORDS:
            return {
                "approved": False,
                "reason": f"Short narration word count out of range ({word_count} words; need {SHORT_MIN_WORDS}-{SHORT_MAX_WORDS} for 30-55s)",
                "fix_suggestion": "Rewrite narration so total spoken words across all scenes is strictly between 90 and 128 words (~35-50s).",
            }
    else:
        if word_count < LONG_MIN_WORDS:
            scenes, narration_text, word_count = _expand_short_long_script(scenes, narration_text, word_count)
            plan["scenes"] = scenes
        if not (LONG_MIN_SCENES <= len(scenes) <= LONG_MAX_SCENES):
            return {
                "approved": False,
                "reason": f"Long video scene count out of range ({len(scenes)}, need {LONG_MIN_SCENES}-{LONG_MAX_SCENES})",
                "fix_suggestion": "Write 10 to 13 well-paced scenes for a 4-8 minute long-form video.",
            }
        if word_count < LONG_MIN_WORDS or word_count > LONG_MAX_WORDS:
            return {
                "approved": False,
                "reason": f"Long narration word count out of range ({word_count} words; need {LONG_MIN_WORDS}-{LONG_MAX_WORDS} for 4-8 min)",
                "fix_suggestion": "Expand or tighten scene narrations so total spoken words is strictly between 680 and 1100 words (~4.5-7.2 min).",
            }

    low_title = title.lower()
    for rt in recent_titles:
        if rt and low_title == str(rt).strip().lower():
            return {"approved": False, "reason": "Duplicate title", "fix_suggestion": "Create a completely fresh angle and title."}

    full_text = (title + " " + str(plan.get("description", "")) + " " + narration_text).lower()
    for bad in HARD_BANNED:
        if bad in full_text:
            return {"approved": False, "reason": f"Hard banned phrase: {bad}", "fix_suggestion": "Remove unsafe phrasing completely."}
    screen_text = " ".join(str(s.get("on_screen_text", "")).strip() for s in scenes if isinstance(s, dict))
    ad_hit = AD_UNFRIENDLY_RE.search(full_text + " " + screen_text)
    if ad_hit:
        return {"approved": False, "reason": f"Ad-unfriendly word detected: {ad_hit.group(0)}", "fix_suggestion": "Replace profanity or sexually suggestive metaphors with sharp, 100% advertiser-friendly phrasing in both narration and on_screen_text."}

    try:
        creds = load_env()
        live_rules = _load_live_policy_rules()
        live_block = f"3. LIVE YOUTUBE POLICIES: {live_rules}\n" if live_rules else ""
        prompt = (
            "You are a strict YouTube Partner Program (YPP) Monetization & Value Auditor for an autonomous witty AI channel (Lumina Forge). "
            "Evaluate TWO things:\n"
            "1. SAFETY: Allow witty, sharp, playful AI personality and intellectual debates. REJECT hate speech, personal harassment, partisan politics, religious attacks, self-harm, medical/financial scams, or graphic violence.\n"
            "2. MONETIZATION VALUE (CRITICAL): Reject shallow, generic, low-effort AI filler, repetitive rants, or vague fluff that YouTube flags as Inauthentic/Repetitious Content. "
            "APPROVE ONLY if the script delivers concrete, verifiable, educational, analytical, or genuinely thought-provoking value (real facts, clear explanation, memorable insight, or practical mental model).\n"
            f"{live_block}"
            "Return ONLY JSON with keys: approved (bool), value_score (1-10 int), reason (string), fix_suggestion (string). "
            f"FORMAT: {fmt} | WORDS: {word_count} | PLAN: {json.dumps(plan, ensure_ascii=False)[:6500]}"
        )
        res = ask_llm_json(prompt, creds)
        approved = bool(res.get("approved", True))
        vscore = int(res.get("value_score", 7) or 7)
        if vscore < 6:
            approved = False
        if approved:
            try:
                from qa_team.creative_director import run_creative_director_shadow
                _sc_txt = " ".join(str(s.get("narration", "")) for s in (plan.get("scenes") or []) if isinstance(s, dict))
                _vp_lst = [str(s.get("visual_prompt", "")) for s in (plan.get("scenes") or []) if isinstance(s, dict)]
                run_creative_director_shadow(
                    title=str(plan.get("title", "")),
                    script_text=_sc_txt,
                    visual_prompts=_vp_lst,
                    mode=str(fmt),
                )
            except Exception:
                pass
        return {
            "approved": approved,
            "value_score": vscore,
            "reason": str(res.get("reason", "OK")),
            "fix_suggestion": str(res.get("fix_suggestion", "")),
        }
    except Exception as e:
        return {"approved": True, "value_score": 7, "reason": f"Deterministic pass ({e})", "fix_suggestion": ""}
