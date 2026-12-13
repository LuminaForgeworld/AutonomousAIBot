import os
import requests

GEMINI_MODELS = [
    "gemini-3-flash-preview",
    "gemini-flash-latest",
    "gemini-3.5-flash-lite",
    "gemini-3.5-flash-lite",
]

CF_MODELS = [
    "@cf/meta/llama-3.3-70b-instruct-fp8-fast",
    "@cf/meta/llama-3.1-8b-instruct",
]


def ask_ai(prompt: str, json_mode: bool = False) -> str:
    errors = []

    # 1. Try Gemini fallback chain
    raw_keys = (os.getenv("GEMINI_API_KEY") or "") + "," + (os.getenv("GEMINI_API_KEYS") or "")
    g_keys = [k.strip() for k in raw_keys.replace(chr(10), ",").replace(";", ",").split(",") if k.strip()]
    for gemini_key in dict.fromkeys(g_keys):
        for model in GEMINI_MODELS:
            try:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={gemini_key}"
                payload = {"contents": [{"parts": [{"text": prompt}]}]}
                if json_mode:
                    payload["generationConfig"] = {"responseMimeType": "application/json"}
                r = requests.post(url, json=payload, timeout=45)
                if r.status_code == 200:
                    text = r.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
                    print(f"[AI] Success via Gemini: {model}")
                    return text
                errors.append(f"Gemini/{model}: HTTP {r.status_code}")
            except Exception as e:
                errors.append(f"Gemini/{model}: {e}")

    # 2. Fallback to Cloudflare Workers AI
    cf_id = (os.getenv("CLOUDFLARE_ACCOUNT_ID") or os.getenv("CF_ACCOUNT_ID") or "").strip()
    cf_token = (os.getenv("CLOUDFLARE_API_TOKEN") or os.getenv("CF_API_TOKEN") or "").strip()
    if cf_id and cf_token:
        headers = {"Authorization": f"Bearer {cf_token}"}
        for model in CF_MODELS:
            try:
                url = f"https://api.cloudflare.com/client/v4/accounts/{cf_id}/ai/run/{model}"
                r = requests.post(
                    url,
                    headers=headers,
                    json={"messages": [{"role": "user", "content": prompt}], "max_tokens": 1024},
                    timeout=60,
                )
                if r.status_code == 200:
                    res = r.json().get("result", {})
                    text = (res.get("response") or "").strip()
                    if text:
                        print(f"[AI] Success via Cloudflare: {model}")
                        return text
                errors.append(f"CF/{model}: HTTP {r.status_code}")
            except Exception as e:
                errors.append(f"CF/{model}: {e}")

    raise RuntimeError("All AI providers failed: " + " | ".join(errors))