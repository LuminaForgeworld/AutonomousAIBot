import json, os, re, sys, urllib.request
from pathlib import Path

ERROR_MAP = [
    (r"GEMINI_API_KEY_EMPTY", "کلید GEMINI_API_KEY خالی است یا در GitHub Secrets ثبت نشده."),
    (r"HTTP_429|RESOURCE_EXHAUSTED|quota-fallback", "سهمیه API جمنای (یا کلودفلر) موقتاً پر شده است (خطای 429)."),
    (r"HTTP_403|API_KEY_INVALID|PERMISSION_DENIED", "کلید API نامعتبر است یا دسترسی آن بسته شده (خطای 403)."),
    (r"HTTP_404|NOT_FOUND", "مدل یا آدرس درخواستی در API پیدا نشد (خطای 404)."),
    (r"Fact/Math QA failed", "موتور کنترل کیفیت ریاضی/فرمول (Fact/Math QA) بین خروجی فرمول و عدد جدول اختلاف دید."),
    (r"invalid_grant|YT_REFRESH_TOKEN|youtube.*401|youtube.*403", "توکن یوتیوب منقضی شده یا دسترسی آپلود رد شده است."),
    (r"ModuleNotFoundError|No module named", "یکی از پکیج‌های پایتون در محیط GitHub Actions نصب نشده است."),
    (r"ffmpeg.*error|FFmpeg.*failed|MoviePy", "در مرحله رندر یا ترکیب ویدیو/صدا (FFmpeg) خطا رخ داد."),
    (r"Timeout|ReadTimedOut|ConnectionError|URLError", "ارتباط با سرور هوش مصنوعی یا شبکه با Timeout قطع شد."),
]

def diagnose(log_text: str) -> tuple[str, str, str]:
    lines = [ln.rstrip() for ln in log_text.splitlines() if ln.strip()]
    tail = "\n".join(lines[-40:])

    loc = "نامشخص"
    files = re.findall(r'File "([^"]+)", line (\d+)', tail)
    if files:
        fpath, lno = files[-1]
        short_f = fpath.replace("\\", "/").split("/")[-1]
        loc = f"{short_f} (خط {lno})"

    err_line = lines[-1] if lines else "لاگ خطا خالی است (احتمالاً خطا قبل از اجرای پایتون رخ داده)"
    for ln in reversed(lines[-15:]):
        if re.match(r"^[A-Za-z_]*Error:|^[A-Za-z_]*Exception:|RuntimeError:|AssertionError:", ln.strip()):
            err_line = ln.strip()
            break

    reason = "خطای غیرمنتظره در اجرای ورک‌فلو رخ داد (جزئیات فنی پایین را ببین)."
    for pat, msg in ERROR_MAP:
        if re.search(pat, tail, re.IGNORECASE):
            reason = msg
            break

    return loc, reason, err_line[:350]

def send_telegram(text: str) -> bool:
    tok = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    cid = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not tok or not cid:
        print("TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID missing; skipping notify.")
        return False
    url = f"https://api.telegram.org/bot{tok}/sendMessage"
    data = json.dumps({"chat_id": cid, "text": text, "disable_web_page_preview": True}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json; charset=utf-8"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            print(f"Telegram notify status={resp.status}")
            return resp.status == 200
    except Exception as e:
        print(f"Telegram notify failed: {e}")
        return False

def build_message(log_text: str) -> str:
    full_repo = os.environ.get("GITHUB_REPOSITORY", "")
    repo = full_repo.split("/")[-1] if full_repo else Path.cwd().name
    wf = os.environ.get("GITHUB_WORKFLOW", "Workflow")
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    run_url = f"https://github.com/{full_repo}/actions/runs/{run_id}" if (full_repo and run_id) else ""

    loc, reason, err_line = diagnose(log_text)
    msg = (
        f"❌ خطا در اجرای ربات {repo}\n"
        f"⚙️ ورک‌فلو: {wf}\n"
        f"📍 محل خطا: {loc}\n\n"
        f"🔎 علت احتمالی:\n{reason}\n\n"
        f"🧾 متن خطا:\n{err_line}"
    )
    if run_url:
        msg += f"\n\n🔗 مشاهده لاگ کامل:\n{run_url}"
    return msg

def main():
    log_path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("run.log")
    log_text = log_path.read_text(encoding="utf-8", errors="ignore") if log_path.exists() else ""
    msg = build_message(log_text)
    print(msg)
    send_telegram(msg)

if __name__ == "__main__":
    main()