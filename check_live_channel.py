import os, sys, re, json, base64, pickle, argparse, subprocess
from pathlib import Path
from datetime import datetime, timedelta, timezone
from urllib import request, parse, error

SHORT_MAX_SEC = 180

def parse_iso_duration(dur):
    m = re.match(r"^PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$", str(dur or ""))
    return (int(m.group(1) or 0)*3600 + int(m.group(2) or 0)*60 + int(m.group(3) or 0)) if m else 0

def _load_creds_dict():
    raw_tok = os.environ.get("YOUTUBE_TOKEN_JSON", "").strip() or os.environ.get("YOUTUBE_TOKEN", "").strip()
    tok = None
    if raw_tok:
        tok = json.loads(raw_tok)
    elif os.environ.get("YOUTUBE_TOKEN_B64", "").strip():
        raw = base64.b64decode(os.environ["YOUTUBE_TOKEN_B64"].strip())
        try:
            tok = json.loads(raw.decode("utf-8"))
        except Exception:
            try:
                c = pickle.loads(raw)
            except ModuleNotFoundError:
                subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "google-auth"])
                c = pickle.loads(raw)
            tok = {"token": getattr(c, "token", ""), "refresh_token": getattr(c, "refresh_token", ""), "token_uri": getattr(c, "token_uri", "https://oauth2.googleapis.com/token"), "client_id": getattr(c, "client_id", ""), "client_secret": getattr(c, "client_secret", "")}
    elif Path("token.json").exists():
        tok = json.loads(Path("token.json").read_text(encoding="utf-8"))
    if not tok:
        raise RuntimeError("No YouTube token found")
    raw_cs = os.environ.get("YOUTUBE_CLIENT_SECRET_JSON", "").strip() or os.environ.get("YOUTUBE_CLIENT_SECRET", "").strip()
    if raw_cs and (not tok.get("client_id") or not tok.get("client_secret")):
        cs = json.loads(raw_cs)
        blk = cs.get("installed") or cs.get("web") or cs
        tok.setdefault("client_id", blk.get("client_id", ""))
        tok.setdefault("client_secret", blk.get("client_secret", ""))
    return tok

def _get_access_token(tok):
    if tok.get("refresh_token") and tok.get("client_id") and tok.get("client_secret"):
        data = parse.urlencode({"client_id": tok["client_id"], "client_secret": tok["client_secret"], "refresh_token": tok["refresh_token"], "grant_type": "refresh_token"}).encode("utf-8")
        req = request.Request(tok.get("token_uri") or "https://oauth2.googleapis.com/token", data=data, headers={"Content-Type": "application/x-www-form-urlencoded"}, method="POST")
        with request.urlopen(req, timeout=20) as resp:
            res = json.loads(resp.read().decode("utf-8"))
            if res.get("access_token"):
                return res["access_token"]
    if tok.get("token"):
        return tok["token"]
    raise RuntimeError("Cannot obtain access token")

def _yt_get(endpoint, params, at):
    url = f"https://www.googleapis.com/youtube/v3/{endpoint}?{parse.urlencode(params)}"
    req = request.Request(url, headers={"Authorization": f"Bearer {at}"})
    with request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))

def fetch_live_channel_videos(max_results=25):
    at = _get_access_token(_load_creds_dict())
    ch = _yt_get("channels", {"part": "contentDetails", "mine": "true"}, at)
    items = ch.get("items") or []
    if not items:
        return []
    uid = items[0]["contentDetails"]["relatedPlaylists"]["uploads"]
    try:
        pl = _yt_get("playlistItems", {"part": "contentDetails", "playlistId": uid, "maxResults": max_results}, at)
    except error.HTTPError as e:
        if e.code == 404:
            return []
        raise
    vids = [it["contentDetails"]["videoId"] for it in (pl.get("items") or []) if it.get("contentDetails", {}).get("videoId")]
    if not vids:
        return []
    vd = _yt_get("videos", {"part": "contentDetails,snippet,status", "id": ",".join(vids)}, at)
    live = []
    for it in (vd.get("items") or []):
        st = it.get("status") or {}
        if str(st.get("uploadStatus", "")).lower() in ("deleted", "rejected", "failed"):
            continue
        priv = str(st.get("privacyStatus", "")).lower()
        if priv == "private" and not st.get("publishAt"):
            continue
        sn = it.get("snippet") or {}
        dur = parse_iso_duration((it.get("contentDetails") or {}).get("duration", ""))
        pub = str(sn.get("publishedAt", ""))
        live.append({"id": it.get("id", ""), "title": sn.get("title", ""), "published_at": pub, "date_utc": pub[:10], "duration_sec": dur, "format": "short" if dur <= SHORT_MAX_SEC else "long", "privacy": priv})
    return live

def get_live_quota_summary(now=None):
    now = now or datetime.now(timezone.utc)
    today = now.strftime("%Y-%m-%d")
    week_ago = now - timedelta(days=7)
    live = fetch_live_channel_videos(25)
    st, lt, l7, last_dt = [], [], [], None
    for v in live:
        try:
            dt = datetime.fromisoformat(v["published_at"].replace("Z", "+00:00"))
        except Exception:
            continue
        if v["format"] == "short":
            if v["date_utc"] == today:
                st.append(v)
        else:
            if v["date_utc"] == today:
                lt.append(v)
            if dt >= week_ago:
                l7.append(v)
            if last_dt is None or dt > last_dt:
                last_dt = dt
    hrs = 999.0 if last_dt is None else (now - last_dt).total_seconds() / 3600.0
    return {"today_utc": today, "live_videos": live, "shorts_today": st, "longs_today": lt, "longs_7d": l7, "hours_since_last_long": hrs}

def _out(ok):
    outp = os.environ.get("GITHUB_OUTPUT", "")
    val = "true" if ok else "false"
    if outp:
        with open(outp, "a", encoding="utf-8") as f:
            f.write(f"should_run={val}\n")
    print(f"should_run={val}")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["short", "long", "any", "lumina"], required=True)
    ap.add_argument("--lock-file", default="")
    ap.add_argument("--github-output", action="store_true")
    a = ap.parse_args()
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    try:
        s = get_live_quota_summary()
    except Exception as e:
        print(f"[LIVE CHECK WARN] YouTube API failed: {e}")
        if a.lock_file and Path(a.lock_file).exists():
            locked = Path(a.lock_file).read_text(encoding="utf-8", errors="ignore").strip() == today
            print(f"[FALLBACK LOCK] {a.lock_file} locked_today={locked}")
            if a.github_output: _out(not locked)
            return
        if a.github_output: _out(True)
        return
    st, lt, l7, hrs = s["shorts_today"], s["longs_today"], s["longs_7d"], s["hours_since_last_long"]
    if a.mode == "short": hits, ok = st, len(st) == 0
    elif a.mode == "long": hits, ok = lt, len(lt) == 0
    elif a.mode == "any": hits, ok = st + lt, len(st) + len(lt) == 0
    else:
        al = ["short"] if len(st) < 1 else []
        if len(lt) == 0 and len(l7) < 3 and hrs >= 36.0: al = ["long"]
        hits, ok = st + lt, len(al) > 0
        print(f"[LIVE LUMINA] shorts={len(st)}/1 longs_today={len(lt)}/1 longs_7d={len(l7)}/3 hrs={hrs:.1f}h -> {al}")
    if not ok:
        t = "; ".join(str(v.get("title","")) + " (" + str(v.get("id","")) + ")" for v in hits)
        print(f"[LIVE CHECK BLOCK] Active {a.mode} on YouTube for {today}: {t}")
    else:
        print(f"[LIVE CHECK PASS] No active {a.mode} blocking {today}. Proceeding.")
    if a.github_output: _out(ok)

if __name__ == "__main__":
    main()
