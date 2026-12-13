import os, re, json, difflib, datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
HIST_PATH = Path(__file__).resolve().parent / 'recent_history.json'

STOPWORDS = {
    'the','a','an','and','or','but','if','in','on','at','to','for','of','with','by','from','as','is','are','was','were','be','been',
    'how','why','what','when','where','who','this','that','these','those','your','you','my','our','their','its','it','do','does','did',
    'can','could','will','would','should','not','no','into','about','than','vs','versus','shorts','short','pov','story','bedtime','kids',
    'در','به','از','که','با','برای','این','آن','یک','را','و','یا','تا','بر','است','هست','شد','می','شود','های','ها','چرا','چگونه','چطور'
}

def _norm(s: str) -> str:
    s = re.sub(r'[^a-zA-Z0-9%\u0600-\u06FF\s]', ' ', (s or '').lower())
    return re.sub(r'\s+', ' ', s).strip()

def _core_tokens(s: str) -> set:
    toks = _norm(s).split()
    return {t for t in toks if t not in STOPWORDS and (len(t) >= 2 or any(c.isdigit() for c in t))}

def _extract_titles(obj):
    out = []
    if isinstance(obj, str) and obj.strip():
        out.append(obj.strip())
    elif isinstance(obj, list):
        for item in obj:
            out.extend(_extract_titles(item))
    elif isinstance(obj, dict):
        for k in ('title', 'youtube_title', 'topic', 'name'):
            v = obj.get(k)
            if isinstance(v, str) and v.strip():
                out.append(v.strip())
        for k in ('recent_videos', 'topics', 'used_topics', 'history'):
            if k in obj:
                out.extend(_extract_titles(obj[k]))
    return out

def _load_hist():
    if HIST_PATH.exists():
        try:
            data = json.loads(HIST_PATH.read_text(encoding='utf-8'))
            if isinstance(data, list):
                return data[-150:]
        except Exception:
            pass
    return []

def _load_all_titles():
    titles = []
    for item in _load_hist():
        if isinstance(item, dict) and item.get('title'):
            titles.append(item['title'])
    extra_files = [
        BASE_DIR / 'used_topics.json',
        BASE_DIR / 'long_form' / 'used_long_topics.json',
        BASE_DIR / 'used_stories.json',
        BASE_DIR / 'topics_db.json',
        BASE_DIR / 'memory' / 'mind.json',
    ]
    import subprocess
    for fp in extra_files:
        if fp.exists():
            try:
                rel = fp.relative_to(base_dir).as_posix() if False else fp.relative_to(BASE_DIR).as_posix()
                res = subprocess.run(['git', '-C', str(BASE_DIR), 'show', f'HEAD:{rel}'], capture_output=True, text=True, encoding='utf-8')
                raw = res.stdout if res.returncode == 0 else ''
                if raw.strip():
                    titles.extend(_extract_titles(json.loads(raw)))
            except FileNotFoundError:
                try:
                    titles.extend(_extract_titles(json.loads(fp.read_text(encoding='utf-8'))))
                except Exception:
                    pass
            except Exception:
                pass
    seen, unique = set(), []
    for t in titles:
        nt = _norm(t)
        if nt and nt not in seen:
            seen.add(nt)
            unique.append(t)
    return unique[-250:]

def inspect_repetition(title: str, script_text: str = '', visual_prompts=None):
    hist = _load_hist()
    all_titles = _load_all_titles()
    nt = _norm(title)
    ct = _core_tokens(title)
    nh = _norm((script_text or '')[:180])
    s3 = ' '.join(nh.split()[:3])

    if not all_titles and not hist:
        return True, 'unique-first-entry'

    best_t, best_ov, match_title = 0.0, 0.0, ''
    best_shared = 0
    for old_t in all_titles:
        ot = _norm(old_t)
        if not nt or not ot:
            continue
        rt = difflib.SequenceMatcher(None, nt, ot).ratio()
        oc = _core_tokens(old_t)
        shared = len(ct & oc)
        denom = min(len(ct), len(oc)) or 1
        ov = shared / denom
        if rt > best_t:
            best_t = rt
            if rt >= 0.72:
                match_title = old_t[:55]
        if ov > best_ov or (ov == best_ov and shared > best_shared):
            best_ov, best_shared = ov, shared
            if ov >= 0.50 and shared >= 3:
                match_title = old_t[:55]

    best_h, same_openers = 0.0, 0
    for item in hist[-20:]:
        oh = _norm(item.get('hook', ''))
        if nh and oh:
            rh = difflib.SequenceMatcher(None, nh, oh).ratio()
            if rh > best_h:
                best_h = rh
    for item in hist[-5:]:
        if s3 and item.get('start3') == s3:
            same_openers += 1

    if best_t >= 0.72:
        return False, f'BLOCK: Repetitive title ({int(best_t*100)} pct match with {match_title})'
    if best_shared >= 3 and best_ov >= 0.50:
        return False, f'BLOCK: Duplicate concept ({best_shared} core terms / {int(best_ov*100)} pct overlap with {match_title})'
    if best_h >= 0.75:
        return False, f'BLOCK: Repetitive opening hook ({int(best_h*100)} pct match)'

    warns = []
    if best_t >= 0.58 or (best_shared >= 2 and best_ov >= 0.45):
        warns.append(f'similar topic (t={int(best_t*100)} pct, ov={int(best_ov*100)} pct)')
    if same_openers >= 3:
        warns.append(f'same 3-word opener repeated {same_openers}x recently')
    if warns:
        return True, 'WARN: ' + '; '.join(warns)
    return True, f'unique-ok (max_t={int(best_t*100)} pct, max_ov={int(best_ov*100)} pct)'

def record_entry(title: str, script_text: str = '', visual_prompts=None):
    hist = _load_hist()
    nh = _norm((script_text or '')[:180])
    entry = {
        'date': datetime.date.today().isoformat(),
        'title': (title or '').strip()[:120],
        'hook': (script_text or '').strip()[:180],
        'start3': ' '.join(nh.split()[:3]),
        'prompt_count': len(visual_prompts or []),
    }
    hist.append(entry)
    try:
        HIST_PATH.write_text(json.dumps(hist[-150:], indent=2, ensure_ascii=False), encoding='utf-8')
    except Exception:
        pass