import time
import urllib.error
import urllib.request

_ORIG_URLOPEN = urllib.request.urlopen


def _retrying_urlopen(*args, **kwargs):
    delays = [6, 15, 30, 50]
    last_err = None
    for attempt in range(len(delays) + 1):
        try:
            return _ORIG_URLOPEN(*args, **kwargs)
        except urllib.error.HTTPError as e:
            last_err = e
            if e.code in (429, 500, 502, 503, 504) and attempt < len(delays):
                retry_after = 0
                try:
                    ra = e.headers.get("Retry-After") if e.headers else None
                    if ra and str(ra).strip().isdigit():
                        retry_after = min(int(str(ra).strip()), 60)
                except Exception:
                    retry_after = 0
                try:
                    e.close()
                except Exception:
                    pass
                wait_s = max(delays[attempt], retry_after)
                print(f"[HTTP {e.code}] Rate limit hit; waiting {wait_s}s before retry {attempt + 1}/{len(delays)}...")
                time.sleep(wait_s)
                continue
            raise
        except urllib.error.URLError as e:
            last_err = e
            if attempt < len(delays):
                wait_s = delays[attempt]
                print(f"[URLError] {e.reason}; waiting {wait_s}s before retry {attempt + 1}/{len(delays)}...")
                time.sleep(wait_s)
                continue
            raise
    raise last_err


urllib.request.urlopen = _retrying_urlopen
