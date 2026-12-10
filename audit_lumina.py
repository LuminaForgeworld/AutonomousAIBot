import json, shutil, py_compile, importlib
from pathlib import Path

BASE = Path(__file__).resolve().parent
errors = []

def check(cond, msg):
    if not cond:
        errors.append(msg)
        print("[FAIL]", msg)
    else:
        print("[OK]  ", msg)

for pyf in sorted(BASE.rglob("*.py")):
    if "__pycache__" in str(pyf):
        continue
    try:
        py_compile.compile(str(pyf), doraise=True)
        check(True, f"Syntax: {pyf.relative_to(BASE)}")
    except Exception as e:
        check(False, f"Syntax {pyf.name}: {e}")

mind = json.loads((BASE / "memory" / "mind.json").read_text(encoding="utf-8"))
ident = mind.get("identity", {})
check(bool(ident.get("channel_id")), "mind.json has channel_id")
check(ident.get("youtube_handle") == "@LuminaForgeworld", "mind.json handle synced")

gi = (BASE / ".gitignore").read_text(encoding="utf-8")
for sec in (".env", "client_secret.json", "youtube_token.json"):
    check(sec in gi, f".gitignore protects {sec}")

for mod in ("world_scanner", "free_will_director", "sound_engine", "video_producer", "youtube_uploader", "comment_miner", "comment_responder", "qa_team.policy_qa", "main"):
    try:
        importlib.import_module(mod)
        check(True, f"Import: {mod}")
    except Exception as e:
        check(False, f"Import {mod}: {e}")

check(shutil.which("ffmpeg") is not None, "FFmpeg available")
check(shutil.which("ffprobe") is not None, "FFprobe available")

wf_dir = BASE / ".github" / "workflows"
for wname in ("lumina_heartbeat.yml", "lumina_comments.yml"):
    wp = wf_dir / wname
    ok = wp.exists() and "YOUTUBE_TOKEN_JSON" in wp.read_text(encoding="utf-8")
    check(ok, f"Workflow ready: {wname}")

check((BASE / "youtube_token.json").exists(), "Local youtube_token.json ready")
print(f"=== LUMINA 7-LAYER AUDIT DONE | ERRORS={len(errors)} ===")
raise SystemExit(1 if errors else 0)
