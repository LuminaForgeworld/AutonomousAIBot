import os
if str(os.getenv('PAUSE_BOT', '')).strip().lower() in ('1', 'true', 'yes', 'on'):
    print('PAUSE_BOT is active. Stopping run cleanly.')
    raise SystemExit(0)

import os, sys, json, shutil, urllib.request
from pathlib import Path
from free_will_director import decide_and_script, record_video_memory, MIND_FILE
from qa_team.policy_qa import check_script_policy
from sound_engine import build_master_audio
from video_producer import render_video
from youtube_uploader import upload_video

BASE_DIR = Path(__file__).resolve().parent
WORK_DIR = BASE_DIR / "output" / "current_run"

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

def run_pipeline(force_post=False, dry_run=False, test_mode=False):
    if test_mode:
        force_post = True
    mind = json.loads(MIND_FILE.read_text(encoding="utf-8"))
    recent_titles = [v.get("title", "") for v in mind.get("recent_videos", [])[-10:]]
    qa_feedback = ""
    plan = None
    for attempt in range(1, 4):
        plan = decide_and_script(force_post=force_post, qa_feedback=qa_feedback)
        if not plan.get("should_post_now") and not force_post:
            print("LUMINA DECIDED TO WAIT:", plan.get("decision_rationale", ""))
            return None
        qa = check_script_policy(plan, recent_titles=recent_titles)
        print("QA ATTEMPT", attempt, "approved=", qa.get("approved"), qa.get("reason"))
        if qa.get("approved"):
            break
        qa_feedback = (str(qa.get("reason", "")) + " " + str(qa.get("fix_suggestion", ""))).strip()
        if attempt == 3:
            raise RuntimeError(f"QA rejected after 3 attempts: {qa_feedback}")
    if WORK_DIR.exists():
        shutil.rmtree(WORK_DIR, ignore_errors=True)
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    print("BUILDING AUDIO:", plan.get("voice_name"), "| TITLE:", plan.get("title"))
    audio_info = build_master_audio(plan.get("scenes", []), WORK_DIR, plan=plan)
    print("RENDERING VIDEO:", plan.get("format"), "| DUR:", round(audio_info["total_duration"], 1))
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
    privacy = "private" if test_mode else "public"
    vid = upload_video(media["video"], media["thumbnail"], plan, privacy=privacy)
    link = f"https://youtu.be/{vid}"
    fmt, tit = plan.get("format", "short"), plan.get("title", "")
    if test_mode:
        print("TEST UPLOAD COMPLETE (PRIVATE):", link)
        notify_telegram(f"[TEST - PRIVATE] Lumina Forge ({fmt}): {tit} - {link}")
        return vid
    record_video_memory(plan, video_id=vid)
    print("PUBLISHED LIVE:", link)
    notify_telegram(f"Lumina Forge ({fmt}): {tit} - {link}")
    return vid

if __name__ == "__main__":
    run_pipeline(force_post="--force" in sys.argv, dry_run="--dry-run" in sys.argv, test_mode="--test" in sys.argv)
