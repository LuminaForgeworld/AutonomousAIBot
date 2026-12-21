import urllib.parse
import net_retry
import json, base64, textwrap, subprocess, urllib.request
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageFilter
from free_will_director import load_env, MIND_FILE
from sound_engine import get_duration

def load_font(size):
    for c in ("C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/segoeuib.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
        if Path(c).exists():
            return ImageFont.truetype(c, size)
    return ImageFont.load_default()

def parse_hex(h, default=(255, 138, 28)):
    try:
        s = str(h).strip().lstrip("#")
        if len(s) == 6:
            return tuple(int(s[i:i+2], 16) for i in (0, 2, 4))
    except Exception:
        pass
    return default

def _is_blank_or_dark(img):
    small = img.resize((32, 32)).convert("RGB")
    pixels = list(small.getdata())
    avg_luma = sum(0.299 * r + 0.587 * g + 0.114 * b for r, g, b in pixels) / len(pixels)
    return avg_luma < 8.0

def _fallback_scene_image(prompt, style, size):
    w, h = size
    im = Image.new("RGB", (w, h), (26, 20, 34))
    dr = ImageDraw.Draw(im)
    for y in range(0, h, 8):
        t = y / max(1, h)
        r = int(28 + 38 * t)
        g = int(20 + 24 * (1 - abs(t - 0.5) * 2))
        b = int(42 + 45 * (1 - t))
        dr.line([(0, y), (w, y)], fill=(r, g, b), width=8)
    cx, cy = w // 2, int(h * 0.45)
    rad = min(w, h) // 3
    for k in range(4, 0, -1):
        dr.ellipse(
            [cx - rad * k // 2, cy - rad * k // 2, cx + rad * k // 2, cy + rad * k // 2],
            outline=(255, 138, 28),
            width=3,
        )
    return im.filter(ImageFilter.GaussianBlur(radius=2))

import hashlib
import math
import struct
from PIL import ImageFilter

def _lumina_asset_pair(pose: str):
    ad = Path(__file__).resolve().parent / "assets"
    p = str(pose or "smirk").lower()
    for k in [p, "smirk", "mocking", "thinking", "warning", "shocked"]:
        c = ad / f"lumina_{k}.png"
        o = ad / f"lumina_{k}_open.png"
        if c.exists():
            return c, (o if o.exists() else c)
    return None, None

def _extract_voice_segments(audio_path: str, threshold: float = 0.22):
    try:
        raw = subprocess.check_output([
            "ffmpeg", "-v", "error", "-i", str(audio_path), "-ac", "1", "-ar", "8000", "-f", "s16le", "-"
        ])
        n = len(raw) // 2
        if n < 400:
            return []
        samples = struct.unpack("<" + "h" * n, raw)
        win = 400
        rms_list = []
        peak = 1.0
        for i in range(0, n, win):
            chunk = samples[i:i+win]
            if not chunk:
                break
            r = math.sqrt(sum(v * v for v in chunk) / len(chunk))
            rms_list.append(r)
            if r > peak:
                peak = r
        segs, in_seg, st = [], False, 0.0
        for idx, r in enumerate(rms_list):
            t = idx * 0.05
            talking = (r / peak) > threshold
            if talking and not in_seg:
                st, in_seg = t, True
            elif not talking and in_seg:
                segs.append((st, t))
                in_seg = False
        if in_seg:
            segs.append((st, len(rms_list) * 0.05))
        merged = []
        for a, b in segs:
            if merged and a - merged[-1][1] < 0.08:
                merged[-1] = (merged[-1][0], b)
            elif b - a >= 0.04:
                merged.append((a, b))
        return merged[:45]
    except Exception:
        return []

def _build_talk_enable_expr(segs):
    if not segs:
        return ""
    return "+".join(f"between(t,{a:.2f},{b:.2f})" for a, b in segs)

def gen_scene_image(prompt, style, out_path, size, include_character=True):
    import os, time
    creds = load_env()
    cf_pairs = [
        (creds.get('CLOUDFLARE_ACCOUNT_ID') or os.environ.get('CLOUDFLARE_ACCOUNT_ID'), creds.get('CLOUDFLARE_API_TOKEN') or os.environ.get('CLOUDFLARE_API_TOKEN')),
        (creds.get('CF_ACCOUNT_ID') or os.environ.get('CF_ACCOUNT_ID'), creds.get('CF_API_TOKEN') or os.environ.get('CF_API_TOKEN')),
        (creds.get('CF_ACCOUNT_ID_2') or os.environ.get('CF_ACCOUNT_ID_2'), creds.get('CF_API_TOKEN_2') or os.environ.get('CF_API_TOKEN_2')),
    ]
    accounts = []
    for a, t in cf_pairs:
        a, t = str(a or '').strip(), str(t or '').strip()
        if a and t and (a, t) not in accounts:
            accounts.append((a, t))
    anchor = ''
    if include_character and MIND_FILE.exists():
        try:
            anchor = json.loads(MIND_FILE.read_text(encoding='utf-8')).get('signature_visual_anchor', '')
        except Exception:
            anchor = ''
    clean_prompt = str(prompt or '').strip()
    for bad in ('smirking','smirk','smiling','smile','grinning','grin','lips','mouth'): clean_prompt = clean_prompt.replace(bad, '').replace(bad.capitalize(), '')
    if not include_character: clean_prompt = clean_prompt.replace('Lumina', 'a human').replace('lumina', 'a human')
    prefix = f'{anchor}, smooth featureless obsidian black metallic faceplate with NO mouth and NO lips. ' if anchor else ''
    full_prompt = (
        f'High-contrast neo-noir modern editorial film photograph depicting: {clean_prompt}. '
        f'Atmosphere and color grading: {style}, crisp cool urban lighting, dramatic shadows, shallow depth of field, authentic real-world cinema look. '
        'NEVER 3D CGI, NEVER plastic AI render, NEVER cartoon, NEVER sci-fi clutter. Clean framing, '
        'STRICTLY NO text, NO letters, NO words, NO numbers, NO charts, NO diagrams, NO watermark'
    )
    raw_img = None
    for model, payload, retries in [
        ('@cf/black-forest-labs/flux-1-schnell', {'prompt': full_prompt, 'steps': 8}, 4),
        ('@cf/bytedance/stable-diffusion-xl-lightning', {'prompt': full_prompt}, 2),
    ]:
        for acc_idx, (acc, tok) in enumerate(accounts, 1):
            for attempt in range(1, retries + 1):
                try:
                    print(f'Generating image via CF#{acc_idx} ({model}) try {attempt}/{retries}...', flush=True)
                    url = f'https://api.cloudflare.com/client/v4/accounts/{acc}/ai/run/{model}'
                    req = urllib.request.Request(url, data=json.dumps(payload).encode('utf-8'), headers={'Authorization': f'Bearer {tok}', 'Content-Type': 'application/json'}, method='POST')
                    with urllib.request.urlopen(req, timeout=90) as resp:
                        raw = resp.read()
                    try:
                        img_bytes = base64.b64decode(json.loads(raw.decode('utf-8'))['result']['image'])
                    except Exception:
                        img_bytes = raw
                    tmp = out_path.with_suffix('.raw.png')
                    tmp.write_bytes(img_bytes)
                    cand = Image.open(tmp).convert('RGB')
                    tmp.unlink(missing_ok=True)
                    if not _is_blank_or_dark(cand):
                        raw_img = cand
                        break
                    print(f'CF#{acc_idx} returned dark/blank image, retrying...', flush=True)
                except Exception as e:
                    print(f'CF#{acc_idx} ({model}) try {attempt}/{retries} note: {e}', flush=True)
                time.sleep(3 * attempt)
            if raw_img is not None:
                break
        if raw_img is not None:
            break
    if raw_img is None:
        raise RuntimeError(f'IMAGE_LOCK_FAILED: Cloudflare failed after all retries for scene: {clean_prompt[:60]}')
    ImageOps.fit(raw_img, size, Image.LANCZOS).save(out_path)
    try:
        from qa_team.vision_qa import inspect_image
        _vok, _vmsg = inspect_image(str(out_path), clean_prompt, mode='any', domain='ai_en')
        print(f'[VISION QA] ok={_vok} | {_vmsg}', flush=True)
    except Exception:
        pass
    time.sleep(1.5)
    return out_path

def make_overlay(size, text, accent_rgb, out_path, comment=None, pos="bottom", sub_style="box"):
    w, h = size
    is_vert = w < h
    ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    dr = ImageDraw.Draw(ov)
    pos_key = str(pos or "bottom").lower().strip()
    if pos_key not in ("top", "bottom"):
        pos_key = "bottom"

    if comment and comment.get("text"):
        author = str(comment.get("author", "Viewer")).lstrip("@").strip()[:24] or "Viewer"
        ctext = textwrap.fill(str(comment.get("text", "")).strip()[:105], width=28 if is_vert else 40)
        f_au, f_ct = load_font(28 if is_vert else 24), load_font(30 if is_vert else 26)
        cbbox = dr.multiline_textbbox((0, 0), ctext, font=f_ct, spacing=8)
        ctw, cth = cbbox[2] - cbbox[0], cbbox[3] - cbbox[1]
        aubbox = dr.textbbox((0, 0), f"@{author}:", font=f_au)
        auw, auh = aubbox[2] - aubbox[0], aubbox[3] - aubbox[1]
        pad_x, pad_y = 26, 20
        box_w = min(int(w * (0.88 if is_vert else 0.44)), max(ctw, auw) + pad_x * 2)
        box_h = auh + cth + pad_y * 2 + 16
        bx = (w - box_w) // 2 if is_vert else int(w * 0.03)
        by = int(h * 0.09) if is_vert else int(h * 0.04)
        if pos_key == "top" and is_vert:
            by = int(h * 0.22)
        dr.rounded_rectangle([bx, by, bx + box_w, by + box_h], radius=20, fill=(14, 14, 20, 228), outline=accent_rgb + (255,), width=3)
        dr.text((bx + pad_x - aubbox[0], by + pad_y - aubbox[1]), f"@{author}:", font=f_au, fill=accent_rgb + (255,))
        dr.multiline_text((bx + pad_x - cbbox[0], by + pad_y + auh + 12 - cbbox[1]), ctext, font=f_ct, fill=(248, 248, 252, 255), spacing=8)

    clean = "".join(c for c in str(text or "").strip() if ord(c) < 128).strip()
    if clean:
        max_box_w = int(w * (0.86 if is_vert else 0.72))
        pad_x, pad_y = (30, 20) if is_vert else (36, 22)
        fs = 50 if is_vert else 44
        wrap_w = 16 if is_vert else 30
        while fs >= 28:
            f_sub = load_font(fs)
            wrapped = textwrap.fill(clean.upper(), width=wrap_w)
            bbox = dr.multiline_textbbox((0, 0), wrapped, font=f_sub, align="center", spacing=10)
            tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
            if tw + pad_x * 2 <= max_box_w:
                break
            fs -= 3
        box_w = tw + pad_x * 2
        box_h = th + pad_y * 2
        bx = (w - box_w) // 2
        if pos_key == "top":
            by = int(h * (0.10 if is_vert else 0.05))
        else:
            by = int(h * (0.76 if is_vert else 0.85)) - box_h // 2
        by = max(20, min(h - box_h - 20, by))
        st = str(sub_style or "box").lower().strip()
        if st != "outline":
            rad = min(box_h // 2, 28) if st == "pill" else 20
            dr.rounded_rectangle([bx, by, bx + box_w, by + box_h], radius=rad, fill=(10, 11, 16, 220), outline=accent_rgb + (235,), width=2)
        draw_x = bx + pad_x - bbox[0]
        draw_y = by + pad_y - bbox[1]
        dr.multiline_text((draw_x + 2, draw_y + 3), wrapped, font=f_sub, fill=(0, 0, 0, 235), align="center", spacing=10)
        dr.multiline_text((draw_x, draw_y), wrapped, font=f_sub, fill=(250, 250, 252, 255), align="center", spacing=10)
    ov.save(out_path)
    return out_path

def _short_thumbnail_hook(plan):
    raw = str(plan.get("thumbnail_hook") or "").strip()
    if not raw:
        words = [w.strip(".,!?:;\"\'()[]{}") for w in str(plan.get("title", "HUMAN IRONY")).split() if w.strip(".,!?:;\"\'()[]{}")]
        raw = " ".join(words[:3]) if words else "HUMAN IRONY"
    parts = raw.upper().split()
    return " ".join(parts[:4])[:28]

def _apply_side_vignette(im_rgb, side="left", max_alpha=190, fade_width=760):
    w, h = im_rgb.size
    grad = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gdr = ImageDraw.Draw(grad)
    if side == "right":
        start_x = max(0, w - fade_width)
        for x in range(start_x, w):
            t = (x - start_x) / float(max(1, w - start_x))
            alpha = int(max_alpha * (t ** 1.35))
            gdr.line([(x, 0), (x, h)], fill=(8, 10, 16, alpha))
    else:
        end_x = min(w, fade_width)
        for x in range(0, end_x):
            t = (end_x - x) / float(max(1, end_x))
            alpha = int(max_alpha * (t ** 1.35))
            gdr.line([(x, 0), (x, h)], fill=(8, 10, 16, alpha))
    return Image.alpha_composite(im_rgb.convert("RGBA"), grad)

def _split_thumb_lines(text):
    words = [w for w in str(text or "").strip().split() if w]
    if not words:
        return ["TRUTH"]
    if len(words) == 1:
        return [words[0]]
    if len(words) == 2:
        return [words[0], words[1]]
    mid = (len(words) + 1) // 2
    return [" ".join(words[:mid]), " ".join(words[mid:])]

def _render_gradient_text_layer(size, pos, text, font, top_rgb, bot_rgb, stroke_w):
    w, h = size
    mask = Image.new("L", (w, h), 0)
    mdr = ImageDraw.Draw(mask)
    mdr.text(pos, text, font=font, fill=255)
    bbox = mdr.textbbox(pos, text, font=font)
    y0, y1 = max(0, bbox[1]), min(h, bbox[3])
    grad = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gdr = ImageDraw.Draw(grad)
    span = max(1, y1 - y0)
    for y in range(y0, y1 + 1):
        t = (y - y0) / float(span)
        r = int(top_rgb[0] + (bot_rgb[0] - top_rgb[0]) * t)
        g = int(top_rgb[1] + (bot_rgb[1] - top_rgb[1]) * t)
        b = int(top_rgb[2] + (bot_rgb[2] - top_rgb[2]) * t)
        gdr.line([(bbox[0], y), (bbox[2], y)], fill=(r, g, b, 255))
    fill_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    fill_layer.paste(grad, (0, 0), mask)
    stroke_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sdr = ImageDraw.Draw(stroke_layer)
    sdr.text(pos, text, font=font, fill=(10, 12, 18, 255), stroke_width=stroke_w, stroke_fill=(10, 12, 18, 255))
    return Image.alpha_composite(stroke_layer, fill_layer)

def make_thumbnail(bg_path, title, accent_rgb, out_path, text_side="left", palette=None):
    im_rgb = ImageOps.fit(Image.open(bg_path).convert("RGB"), (1280, 720), Image.LANCZOS)
    base = _apply_side_vignette(im_rgb, side=text_side, max_alpha=190, fade_width=760)
    lines = [ln.upper() for ln in _split_thumb_lines(str(title)[:38])]

    if text_side == "right":
        col_left, col_right = 610, 1225
    else:
        col_left, col_right = 55, 670
    target_w = col_right - col_left
    col_center = (col_left + col_right) // 2
    stroke_w = 8
    tmp_dr = ImageDraw.Draw(base)

    line_specs = []
    for ln in lines:
        fs = 138
        fnt = load_font(fs)
        while fs > 64:
            fnt = load_font(fs)
            b = tmp_dr.textbbox((0, 0), ln, font=fnt, stroke_width=stroke_w)
            if (b[2] - b[0]) <= target_w:
                break
            fs -= 4
        b = tmp_dr.textbbox((0, 0), ln, font=fnt, stroke_width=stroke_w)
        line_specs.append((ln, fnt, b, b[2] - b[0], b[3] - b[1]))

    gap = 22
    total_h = sum(sp[4] for sp in line_specs) + gap * (len(line_specs) - 1)
    start_y = max(95, (720 - total_h) // 2)

    glow_layer = Image.new("RGBA", (1280, 720), (0, 0, 0, 0))
    extrude_layer = Image.new("RGBA", (1280, 720), (0, 0, 0, 0))
    fg_layer = Image.new("RGBA", (1280, 720), (0, 0, 0, 0))
    gdr = ImageDraw.Draw(glow_layer)
    edr = ImageDraw.Draw(extrude_layer)

    top_accent, bot_accent, glow_rgb = palette or ((90, 240, 255), (0, 165, 225), (0, 210, 255))

    cur_y = start_y
    for idx, (ln, fnt, b, lw, lh) in enumerate(line_specs):
        x = col_center - (lw // 2) - b[0]
        y = cur_y - b[1]
        glow_col = (0, 0, 0, 235) if idx == 0 else (glow_rgb[0], glow_rgb[1], glow_rgb[2], 140)
        gdr.text((x, y + 8), ln, font=fnt, fill=glow_col, stroke_width=stroke_w + 10, stroke_fill=glow_col)
        for d in range(8, 0, -2):
            edr.text((x + d // 2, y + d), ln, font=fnt, fill=(8, 10, 16, 220), stroke_width=stroke_w, stroke_fill=(8, 10, 16, 220))
        top_c, bot_c = ((255, 255, 255), (220, 226, 236)) if idx == 0 else (top_accent, bot_accent)
        line_img = _render_gradient_text_layer((1280, 720), (x, y), ln, fnt, top_c, bot_c, stroke_w)
        fg_layer = Image.alpha_composite(fg_layer, line_img)
        cur_y += lh + gap

    glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(radius=16))
    out_im = Image.alpha_composite(base, glow_layer)
    out_im = Image.alpha_composite(out_im, extrude_layer)
    out_im = Image.alpha_composite(out_im, fg_layer).convert("RGB")
    out_im.save(out_path, quality=95)
    return out_path

def build_lumina_thumbnail(plan, first_bg, accent_rgb, out_path):
    is_short = "short" in str(plan.get("format", "short")).lower()
    style = str(plan.get("visual_style", "High-Contrast Neo-Noir Editorial"))
    t_prompt = str(plan.get("thumbnail_prompt") or "").strip()
    src_bg = first_bg

    if not is_short and t_prompt:
        cand_path = out_path.with_name("thumb_scene_raw.png")
        bg_prompt = (
            f"{t_prompt}, clean atmospheric storytelling background, moody neo-noir lighting, "
            f"subtle depth of field, NO human face in foreground, strictly zero text, no letters, no watermark"
        )
        try:
            gen_scene_image(bg_prompt, style, cand_path, (1280, 720), include_character=False)
            if cand_path.exists():
                src_bg = cand_path
        except Exception:
            pass

    pose_cycle = ["smirk", "mocking", "warning", "shocked", "thinking"]
    palettes = [
        ((90, 240, 255), (0, 165, 225), (0, 210, 255)),   # Electric Cyan
        ((255, 85, 100), (210, 20, 50), (255, 45, 70)),   # Neon Crimson
        ((190, 255, 90), (110, 205, 30), (150, 235, 50)), # Acid Lime
        ((235, 242, 255), (165, 185, 215), (140, 180, 240)), # Ice Silver
    ]
    seed_val = int(hashlib.md5(str(plan.get("title") or plan.get("topic") or out_path.stem).encode("utf-8")).hexdigest()[:8], 16)
    state_file = Path(__file__).resolve().parent / "memory" / "thumb_state.json"
    last_state = {}
    try:
        if state_file.exists():
            last_state = json.loads(state_file.read_text(encoding="utf-8"))
    except Exception:
        last_state = {}

    last_side = str(last_state.get("text_side") or "")
    last_pose = str(last_state.get("pose") or "")
    last_pal = int(last_state.get("palette_idx", -1))

    text_side = ("left" if last_side == "right" else "right") if last_side in ("left", "right") else ("left" if seed_val % 2 == 0 else "right")
    avail_poses = [p for p in pose_cycle if p != last_pose] or pose_cycle
    pose = avail_poses[seed_val % len(avail_poses)]
    avail_pals = [idx for idx in range(len(palettes)) if idx != last_pal] or list(range(len(palettes)))
    pal_idx = avail_pals[(seed_val // 3) % len(avail_pals)]
    palette = palettes[pal_idx]

    try:
        state_file.parent.mkdir(parents=True, exist_ok=True)
        state_file.write_text(json.dumps({"text_side": text_side, "pose": pose, "palette_idx": pal_idx}, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass

    char_closed, _ = _lumina_asset_pair(pose)
    if char_closed and char_closed.exists():
        canvas = ImageOps.fit(Image.open(src_bg).convert("RGBA"), (1280, 720), Image.LANCZOS)
        ch = Image.open(char_closed).convert("RGBA")
        target_h = 700
        scale = target_h / float(max(1, ch.height))
        ch = ch.resize((max(1, int(ch.width * scale)), target_h), Image.LANCZOS)
        cx = 22 if text_side == "right" else (1280 - ch.width - 22)
        cy = 720 - ch.height

        glow_rgb = palette[2]
        backlight = Image.new("RGBA", (1280, 720), (0, 0, 0, 0))
        bdr = ImageDraw.Draw(backlight)
        gx, gy = cx + ch.width // 2, cy + int(ch.height * 0.42)
        bdr.ellipse((gx - 290, gy - 320, gx + 290, gy + 320), fill=(glow_rgb[0], glow_rgb[1], glow_rgb[2], 135))
        backlight = backlight.filter(ImageFilter.GaussianBlur(radius=95))

        canvas = Image.alpha_composite(canvas, backlight)
        canvas.alpha_composite(ch, (cx, cy))
        raw_bg = out_path.with_name("thumb_lumina_comp.png")
        canvas.convert("RGB").save(raw_bg, quality=95)
        return make_thumbnail(raw_bg, _short_thumbnail_hook(plan), accent_rgb, out_path, text_side=text_side, palette=palette)

    return make_thumbnail(src_bg, _short_thumbnail_hook(plan), accent_rgb, out_path, text_side=text_side, palette=palette)

def render_video(plan, audio_info, work_dir):
    q, work_dir = chr(39), Path(work_dir)
    is_short = "short" in str(plan.get("format", "short")).lower()
    w, h = (1080, 1920) if is_short else (1920, 1080)
    accent = parse_hex(plan.get("subtitle_hex_color", "#FF8A1C"))
    sub_pos, sub_style = plan.get("subtitle_position", "bottom"), plan.get("subtitle_style", "box")
    style = str(plan.get("visual_style", "Sharp Editorial Satire"))
    z_step = 0.0026 if is_short else 0.0013
    z_max = 1.18 if is_short else 1.12
    p_step = 1.6 if is_short else 0.7
    motions = [
        f"z={q}min(zoom+{z_step},{z_max}){q}:x={q}iw/2-(iw/zoom/2){q}:y={q}ih/2-(ih/zoom/2){q}",
        f"z={q}if(eq(on,1),{z_max},max(1.0,zoom-{z_step})){q}:x={q}iw/2-(iw/zoom/2){q}:y={q}ih/2-(ih/zoom/2){q}",
        f"z=1.14:x={q}on*{p_step}{q}:y={q}ih/2-(ih/zoom/2){q}",
        f"z=1.14:x={q}max(0,iw-iw/zoom-on*{p_step}){q}:y={q}ih/2-(ih/zoom/2){q}",
    ]
    clips, first_bg = [], None
    for i, sc in enumerate(plan.get("scenes", [])):
        _vp = sc.get("visual_prompt", "ironic human behavior observed from outside")
        _vp = f"{_vp}. STRICT: absolutely no text, no words, no letters, no numbers, no UI menus, no readable screens, no watermarks."
        bg = gen_scene_image(_vp, style, work_dir / f"bg_{i}.png", (w, h), include_character=False)
        if first_bg is None:
            first_bg = bg
        dur = float(audio_info["durations"][i])
        clip = work_dir / f"clip_{i}.mp4"
        frames = max(45, int(round(dur * 30)) + 15)
        nar_words = str(sc.get("narration") or sc.get("on_screen_text") or "").strip().split()
        chunk_sz = 4 if is_short else 7
        chunks = [" ".join(nar_words[k:k+chunk_sz]) for k in range(0, len(nar_words), chunk_sz)] if nar_words else [str(sc.get("on_screen_text", ""))]
        if len(chunks) > 10:
            step_c = max(1, len(nar_words) // 10)
            chunks = [" ".join(nar_words[k:k+step_c]) for k in range(0, len(nar_words), step_c)][:10]
        ov_paths = []
        if i == 1 and plan.get("featured_comment") and (plan.get("featured_comment") or {}).get("text"):
            ov_p = make_overlay((w, h), "", accent, work_dir / f"ov_{i}_comment.png", comment=plan.get("featured_comment"), pos=sub_pos, sub_style=sub_style)
            ov_paths.append(ov_p)
        cmd = ["ffmpeg", "-y", "-i", str(bg)]
        for ov_p in ov_paths:
            cmd.extend(["-i", str(ov_p)])
        fc_parts = [f"[0:v]zoompan={motions[i % len(motions)]}:d={frames}:s={w}x{h}:fps=30,vignette=PI/5,format=rgba[v0]"]
        step_t = dur / max(1, len(ov_paths))
        for ci in range(len(ov_paths)):
            st_t = ci * step_t
            en_t = (ci + 1) * step_t + 0.05
            fc_parts.append(f"[{ci+1}:v]format=rgba[ov{ci}]")
            fc_parts.append(f"[v{ci}][ov{ci}]overlay=0:0:enable={q}between(t,{st_t:.3f},{en_t:.3f}){q}[v{ci+1}]")
        show_lumina = (not is_short) and ((i == 0) or (i % 3 == 0))
        pose_cycle = ["smirk", "mocking", "thinking", "warning", "shocked"]
        ch_c, ch_o = _lumina_asset_pair(sc.get("character_pose") or sc.get("emotion") or pose_cycle[i % len(pose_cycle)])
        master_aud = audio_info.get("master_audio")
        segs = _extract_voice_segments(master_aud) if (show_lumina and ch_c and master_aud and Path(master_aud).exists()) else []
        talk_expr = _build_talk_enable_expr(segs)
        cur_label = f"v{len(ov_paths)}"
        if show_lumina and ch_c and ch_c.exists():
            idx_c = 1 + len(ov_paths)
            idx_o = 2 + len(ov_paths)
            cmd.extend(["-loop", "1", "-t", f"{dur:.3f}", "-i", str(ch_c)])
            cmd.extend(["-loop", "1", "-t", f"{dur:.3f}", "-i", str(ch_o if (ch_o and ch_o.exists()) else ch_c)])
            ch_h = int(h * 0.56)
            ch_x = "W-w-32" if (i % 2 == 0) else "32"
            ch_y = "H-h+12+8*sin(t*2.4)"
            fc_parts.append(f"[{idx_c}:v]format=rgba,scale=-1:{ch_h}[lc]")
            fc_parts.append(f"[{idx_o}:v]format=rgba,scale=-1:{ch_h}[lo]")
            if talk_expr:
                fc_parts.append(f"[{cur_label}][lc]overlay=x={q}{ch_x}{q}:y={q}{ch_y}{q}:enable={q}not({talk_expr}){q}:shortest=1[l1]")
                fc_parts.append(f"[l1][lo]overlay=x={q}{ch_x}{q}:y={q}{ch_y}{q}:enable={q}{talk_expr}{q}:shortest=1[l2]")
            else:
                fc_parts.append(f"[{cur_label}][lc]overlay=x={q}{ch_x}{q}:y={q}{ch_y}{q}:shortest=1[l2]")
            cur_label = "l2"
        fc_parts.append(f"[{cur_label}]format=yuv420p[v]")
        cmd.extend([
            "-filter_complex", ";".join(fc_parts), "-map", "[v]",
            "-t", f"{dur:.3f}", "-r", "30",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast",
            str(clip)
        ])
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        clips.append(clip)

    merged = work_dir / "merged_video.mp4"
    xfade_ok = False
    if len(clips) > 1:
        try:
            td = 0.40
            transitions = ["dissolve", "smoothleft", "smoothright", "fadeblack", "wipeleft", "slidedown", "slideup"]
            cmd_xf = ["ffmpeg", "-y"]
            for c in clips:
                cmd_xf.extend(["-i", str(c)])
            fc_xf = []
            for idx in range(len(clips)):
                pad = td if idx < len(clips) - 1 else 0.65
                fc_xf.append(f"[{idx}:v]tpad=stop_mode=clone:stop_duration={pad:.2f}[p{idx}]")
            prev = "[p0]"
            offset = max(0.2, float(audio_info["durations"][0]))
            for idx in range(1, len(clips)):
                tr = transitions[(idx - 1) % len(transitions)]
                out_lbl = f"[xf{idx}]" if idx < len(clips) - 1 else "[vout]"
                fc_xf.append(f"{prev}[p{idx}]xfade=transition={tr}:duration={td:.2f}:offset={offset:.3f}{out_lbl}")
                prev = out_lbl
                offset += max(0.2, float(audio_info["durations"][idx]))
            cmd_xf.extend([
                "-filter_complex", ";".join(fc_xf), "-map", "[vout]",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast", str(merged)
            ])
            subprocess.run(cmd_xf, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            xfade_ok = merged.exists() and merged.stat().st_size > 10000
        except Exception:
            xfade_ok = False
    if not xfade_ok:
        vlist = work_dir / "video_concat.txt"
        vlist.write_text(chr(10).join(f"file {q}{c.resolve().as_posix()}{q}" for c in clips), encoding="utf-8")
        subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(vlist), "-c", "copy", str(merged)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    final_mp4 = work_dir / "final_video.mp4"
    import sys as _sys
    _here = str(Path(__file__).resolve().parent)
    if _here not in _sys.path:
        _sys.path.insert(0, _here)
    from sub_karaoke import mux_with_karaoke
    mux_with_karaoke(
        merged_mp4=merged,
        audio_path=audio_info["master_audio"],
        scenes=plan.get("scenes", []),
        durations=audio_info["durations"],
        scene_words=audio_info.get("scene_words"),
        work_dir=work_dir,
        final_mp4=final_mp4,
        size=(w, h),
        accent_rgb=accent,
        rtl=False,
        is_short=is_short,
    )

    final_dur = get_duration(final_mp4)
    expected_dur = float(audio_info["total_duration"])
    if final_dur < max(3.0, expected_dur * 0.85):
        raise RuntimeError(f"Video duration mismatch: final={final_dur:.2f}s vs audio={expected_dur:.2f}s")
    print(f"FINAL VIDEO VERIFIED: {w}x{h} | {final_dur:.2f}s")
    is_short = "short" in str(plan.get("format", "short")).lower()
    thumb = None if is_short else build_lumina_thumbnail(plan, first_bg, accent, work_dir / "thumbnail.jpg")
    return {"video": final_mp4, "thumbnail": thumb}
