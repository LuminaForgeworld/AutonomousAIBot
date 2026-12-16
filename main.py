import net_retry
import os
if str(os.getenv('PAUSE_BOT', '')).strip().lower() in ('1', 'true', 'yes', 'on'):
    print('PAUSE_BOT is active. Stopping run cleanly.')
    raise SystemExit(0)

import sys, json, shutil, urllib.request
from pathlib import Path
from free_will_director import (
    decide_and_script,
    record_video_memory,
    get_quota_status,
    normalize_format,
    MIND_FILE,
)
from qa_team.policy_qa import check_script_policy
from qa_team.creative_director import apply_creative_direction
from sound_engine import build_master_audio
from video_producer import render_video
from youtube_uploader import upload_video

BASE_DIR = Path(__file__).resolve().parent
WORK_DIR = BASE_DIR / "output" / "current_run"

SHORT_MIN_SEC, SHORT_MAX_SEC = 24.0, 175.0
LONG_MIN_SEC, LONG_MAX_SEC = 210.0, 510.0

def notify_telegram(msg):
    tok = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    cid = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not tok or not cid:
        return
    try:
        url = f"https://api.telegram.org/bot{tok}/sendMessage"
        data = json.dumps({"chat_id": cid, "text": msg}).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
        urllib.request.urlopen(req, timeout=15).read()
    except Exception as e:
        print("Telegram note:", e)

def run_pipeline(force_post=False, dry_run=False):
    mind = json.loads(MIND_FILE.read_text(encoding="utf-8"))
    quota = get_quota_status(mind)
    print("QUOTA STATUS:", quota["summary"])

    if dry_run:
        allowed_formats = ["short", "long"]
    else:
        allowed_formats = list(quota["allowed_formats"])
        if not allowed_formats:
            if not force_post:
                print("QUOTA REACHED (max 1 short/day, max 3 longs/week). Sleeping without API calls.")
                return None
            print("FORCE_POST override active despite full quota -> restricting to short.")
            allowed_formats = ["short"]

    recent_titles = [v.get("title", "") for v in mind.get("recent_videos", [])[-15:]]
    qa_feedback = ""
    plan = None
    for attempt in range(1, 4):
        forced_fmt = os.getenv("FORCE_FORMAT", "").strip().lower()
        if forced_fmt in ("short", "long"):
            allowed_formats = [forced_fmt]
            print("FORCE_FORMAT override ->", allowed_formats)
        plan = decide_and_script(force_post=force_post, qa_feedback=qa_feedback, allowed_formats=allowed_formats)
        if not plan.get("should_post_now") and not force_post:
            print("LUMINA DECIDED TO WAIT:", plan.get("decision_rationale", ""))
            return None
        plan = apply_creative_direction(plan, mode=normalize_format(plan.get('format', 'short')))
        qa = check_script_policy(plan, recent_titles=recent_titles, allowed_formats=allowed_formats)
        print("QA ATTEMPT", attempt, "approved=", qa.get("approved"), "value=", qa.get("value_score"), qa.get("reason"))
        if qa.get("approved"):
            break
        qa_feedback = (str(qa.get("reason", "")) + " " + str(qa.get("fix_suggestion", ""))).strip()
        if attempt == 3:
            raise RuntimeError(f"QA rejected after 3 attempts: {qa_feedback}")

    if WORK_DIR.exists():
        shutil.rmtree(WORK_DIR, ignore_errors=True)
    WORK_DIR.mkdir(parents=True, exist_ok=True)

    fmt = normalize_format(plan.get("format", "short"))
    plan["format"] = fmt
    print("BUILDING AUDIO:", plan.get("voice_name"), "| FORMAT:", fmt, "| TITLE:", plan.get("title"))
    audio_info = build_master_audio(plan.get("scenes", []), WORK_DIR, plan=plan)
    dur = float(audio_info["total_duration"])

    # Auto-fit Short duration safely under 175s if slightly long
    if fmt == "short" and dur > 56.5:
        print(f"Short audio slightly long ({dur:.1f}s) -> re-synthesizing faster (+14%) to fit under 58s...")
        plan["voice_rate"] = "+14%"
        audio_info = build_master_audio(plan.get("scenes", []), WORK_DIR, plan=plan)
        dur = float(audio_info["total_duration"])

    if fmt == "short" and not (SHORT_MIN_SEC <= dur <= SHORT_MAX_SEC):
        raise RuntimeError(f"Short duration out of safe bounds: {dur:.1f}s (allowed {SHORT_MIN_SEC}-{SHORT_MAX_SEC}s)")
    if fmt == "long" and not (LONG_MIN_SEC <= dur <= LONG_MAX_SEC):
        raise RuntimeError(f"Long duration out of safe bounds: {dur:.1f}s (allowed {LONG_MIN_SEC}-{LONG_MAX_SEC}s)")

    print("RENDERING VIDEO:", fmt, "| DUR:", round(dur, 1))
    media = render_video(plan, audio_info, WORK_DIR)

    if dry_run:
        art_dir = BASE_DIR / "output" / "test_artifact"
        if art_dir.exists():
            shutil.rmtree(art_dir, ignore_errors=True)
        art_dir.mkdir(parents=True, exist_ok=True)
        if media.get("video") and Path(media["video"]).exists():
            shutil.copy2(media["video"], art_dir / Path(media["video"]).name)
        if media.get("thumbnail") and Path(media["thumbnail"]).exists():
            shutil.copy2(media["thumbnail"], art_dir / Path(media["thumbnail"]).name)
        (art_dir / "test_plan.json").write_text(
            json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print("DRY RUN COMPLETE (ARTIFACT READY):", art_dir)
        return None

    vid = upload_video(media["video"], media["thumbnail"], plan)
    record_video_memory(plan, video_id=vid, duration_sec=dur)
    link = f"https://youtu.be/{vid}"
    print("PUBLISHED LIVE:", link)
    tit = plan.get("title", "")
    notify_telegram(f"🎬 ویدیوی جدید لومینا (انگلیسی) منتشر شد ({fmt} | {round(dur)} ثانیه):\n{tit}\n🔗 {link}")
    return vid

if __name__ == "__main__":
    run_pipeline(force_post="--force" in sys.argv, dry_run="--dry-run" in sys.argv)
