import time
import urllib.error
import urllib.request

_ORIG_URLOPEN = urllib.request.urlopen


def _extract_url(target):
    if isinstance(target, urllib.request.Request):
        return target.full_url
    return str(target)


def _retrying_urlopen(*args, **kwargs):
    req_url = _extract_url(args[0]) if args else ""
    delays = [2, 5]
    last_err = None
    for attempt in range(len(delays) + 1):
        try:
            return _ORIG_URLOPEN(*args, **kwargs)
        except urllib.error.HTTPError as e:
            last_err = e
            if e.code == 429 and "generativelanguage.googleapis.com" in req_url:
                try:
                    e.close()
                except Exception:
                    pass
                print("[HTTP 429] Gemini quota -> switching immediately to next key/fallback...", flush=True)
                raise
            if e.code in (429, 500, 502, 503, 504) and attempt < len(delays):
                try:
                    e.close()
                except Exception:
                    pass
                wait_s = delays[attempt]
                print(f"[HTTP {e.code}] Temporary busy; retry {attempt + 1}/{len(delays)} in {wait_s}s...", flush=True)
                time.sleep(wait_s)
                continue
            raise
        except urllib.error.URLError as e:
            last_err = e
            if attempt < len(delays):
                wait_s = delays[attempt]
                print(f"[URLError] {e.reason}; retry {attempt + 1}/{len(delays)} in {wait_s}s...", flush=True)
                time.sleep(wait_s)
                continue
            raise
    raise last_err


urllib.request.urlopen = _retrying_urlopen
