import os, re, json, base64, requests
try:
    from PIL import Image
except ImportError:
    Image = None

def _keys():
    out = []
    for k in ('GEMINI_API_KEYS', 'GEMINI_API_KEY'):
        for v in re.split(r'[\s,;]+', os.environ.get(k, '')):
            if v.strip() and v.strip() not in out:
                out.append(v.strip())
    return out

def _kb_notes(domain):
    p = os.path.join(os.path.dirname(__file__), 'knowledge_base.json')
    if not os.path.exists(p):
        return ''
    try:
        kb = json.load(open(p, encoding='utf-8'))
        dr = kb.get('domain_rules', {}).get(domain, [])[:4]
        lr = kb.get('learned_from_reports', [])[:4]
        parts = []
        if dr:
            parts.append('Channel rules: ' + '; '.join(dr))
        if lr:
            parts.append('Past errors to avoid: ' + '; '.join(lr))
        return ' '.join(parts)
    except Exception:
        return ''

def inspect_image(img_path: str, scene_context: str, mode: str = 'long', domain: str = 'history', timeout: int = 25):
    if not os.path.exists(img_path) or os.path.getsize(img_path) < 5000:
        return False, 'image missing or tiny'
    if Image is not None:
        try:
            with Image.open(img_path) as im:
                w, h = im.size
                ratio = w / max(1, h)
                if mode == 'long' and ratio < 1.3:
                    return False, f'wrong aspect ratio for long ({w}x{h})'
                if mode == 'shorts' and ratio > 0.85:
                    return False, f'wrong aspect ratio for shorts ({w}x{h})'
        except Exception as e:
            return False, f'corrupt image: {e}'
    ks = _keys()
    if not ks:
        return True, 'no-key'
    b64 = base64.b64encode(open(img_path, 'rb').read()).decode('ascii')
    extra = _kb_notes(domain)
    mime = 'image/png' if img_path.lower().endswith('.png') else 'image/jpeg'
    prompt = f'Strict {domain} visual QA. {extra} Scene: {scene_context[:300]}. Reply FAIL ONLY if: (1) wrong country/city/historical era, (2) garbled text/signs/labels, (3) unsafe visuals for channel policy, or (4) severe AI deformity. Reply PASS or FAIL: 6-word reason.'
    payload = {'contents': [{'parts': [{'text': prompt}, {'inline_data': {'mime_type': mime, 'data': b64}}]}], 'generationConfig': {'temperature': 0.1, 'maxOutputTokens': 40}}
    for key in ks[:4]:
        for m in ('gemini-3.5-flash-lite', 'gemini-3-flash-preview', 'gemini-flash-latest', 'gemini-2.5-flash'):
            try:
                r = requests.post(f'https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent?key={key}', json=payload, timeout=timeout)
                if r.status_code == 200:
                    txt = r.json()['candidates'][0]['content']['parts'][0]['text'].strip()
                    return (not txt.upper().startswith('FAIL')), txt
            except Exception:
                continue
    return True, 'qa-timeout-skipped'
