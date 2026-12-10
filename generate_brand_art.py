import json, base64, urllib.request, urllib.error
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
MIND_FILE = BASE_DIR / "memory" / "mind.json"
OUT_DIR = BASE_DIR / "output"

def load_cf():
    env = {}
    for l in (BASE_DIR / ".env").read_text(encoding="utf-8").splitlines():
        if "=" in l and not l.strip().startswith("#"):
            k, v = l.split("=", 1)
            env[k.strip()] = v.strip()
    return env["CLOUDFLARE_ACCOUNT_ID"], env["CLOUDFLARE_API_TOKEN"]

def gen_image(acc, tok, prompt, out_path):
    attempts = [
        ("@cf/black-forest-labs/flux-1-schnell", {"prompt": prompt, "steps": 4}),
        ("@cf/stabilityai/stable-diffusion-xl-base-1.0", {"prompt": prompt}),
    ]
    for model, payload in attempts:
        try:
            url = f"https://api.cloudflare.com/client/v4/accounts/{acc}/ai/run/{model}"
            req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=120) as resp:
                raw = resp.read()
            try:
                j = json.loads(raw.decode("utf-8"))
                img_bytes = base64.b64decode(j["result"]["image"])
            except Exception:
                img_bytes = raw
            out_path.write_bytes(img_bytes)
            print("SAVED:", out_path, "model=", model, "bytes=", len(img_bytes))
            return
        except urllib.error.HTTPError as e:
            print("RETRY" , model, e.code, e.read().decode("utf-8", errors="ignore")[:200])
    raise RuntimeError("All image models failed")

def main():
    acc, tok = load_cf()
    mind = json.loads(MIND_FILE.read_text(encoding="utf-8"))
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    gen_image(acc, tok, mind["identity"]["profile_picture_prompt"], OUT_DIR / "profile_picture.png")
    gen_image(acc, tok, mind["identity"]["banner_prompt"], OUT_DIR / "banner.png")

if __name__ == "__main__":
    main()
