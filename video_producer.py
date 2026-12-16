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
        f'{prefix}Scene depicting: {clean_prompt}, sharp focus, crisp fine detail, clean edges, high-detail 3D render. '
        f'Lighting/color mood: {style}. '
        'LOCKED RENDER STYLE: Consistent 3D stylized Arcane-style cinematic render, painterly 3D textures, dramatic rim lighting, NEVER photorealistic photo, NEVER flat 2D cartoon. Clean visual composition, '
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
        ctext = textwrap.fill(str(comment.get("text", "")).strip()[:105], width=30 if is_vert else 42)
        f_au, f_ct = load_font(28 if is_vert else 24), load_font(32 if is_vert else 28)
        cbbox = dr.multiline_textbbox((0, 0), ctext, font=f_ct, spacing=6)
        ctw, cth = cbbox[2] - cbbox[0], cbbox[3] - cbbox[1]
        aubbox = dr.textbbox((0, 0), f"@{author}:", font=f_au)
        auw, auh = aubbox[2] - aubbox[0], aubbox[3] - aubbox[1]
        pad_x, pad_y = 24, 18
        box_w = min(int(w * (0.86 if is_vert else 0.44)), max(ctw, auw) + pad_x * 2 + 12)
        box_h = auh + cth + pad_y * 2 + 14
        bx = (w - box_w) // 2 if is_vert else int(w * 0.03)
        by = int(h * 0.09) if is_vert else int(h * 0.04)
        if pos_key == "top" and is_vert:
            by = int(h * 0.22)
        dr.rounded_rectangle([bx, by, bx + box_w, by + box_h], radius=20, fill=(14, 14, 20, 225), outline=accent_rgb + (255,), width=3)
        dr.text((bx + pad_x, by + pad_y), f"@{author}:", font=f_au, fill=accent_rgb + (255,))
        dr.multiline_text((bx + pad_x, by + pad_y + auh + 10), ctext, font=f_ct, fill=(248, 248, 252, 255), spacing=6)

    clean = str(text or "").strip()
    if clean:
        f_sub = load_font(54 if is_vert else 48)
        clean = "".join(c for c in clean if ord(c) < 128).strip(); wrapped = textwrap.fill(clean.upper(), width=16 if is_vert else 32)
        bbox = dr.multiline_textbbox((0, 0), wrapped, font=f_sub, align="center", spacing=8)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        if tw + 80 > w:
            f_sub = load_font(42 if is_vert else 38)
            wrapped = textwrap.fill(clean.upper(), width=18 if is_vert else 36)
            bbox = dr.multiline_textbbox((0, 0), wrapped, font=f_sub, align="center", spacing=8)
            tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        tx = max(36, (w - tw) // 2)
        if pos_key == "top":
            ty = int(h * (0.11 if is_vert else 0.06))
        else:
            ty = int(h * (0.76 if is_vert else 0.84)) - th // 2
        st = str(sub_style or "box").lower().strip()
        if st != "outline":
            rad = 999 if st == "pill" else 18
            dr.rounded_rectangle([max(16, tx - 26), max(16, ty - 16), min(w - 16, tx + tw + 26), min(h - 16, ty + th + 16)], radius=rad, fill=(10, 10, 16, 210), outline=accent_rgb + (220,), width=2)
        dr.multiline_text((tx + 3, ty + 3), wrapped, font=f_sub, fill=(0, 0, 0, 235), align="center", spacing=8)
        dr.multiline_text((tx, ty), wrapped, font=f_sub, fill=accent_rgb + (255,), align="center", spacing=8)
    ov.save(out_path)
    return out_path


def _short_thumbnail_hook(plan):
    raw = str(plan.get("thumbnail_hook") or "").strip()
    if not raw:
        words = [w.strip(".,!?:;\"\'()[]{}") for w in str(plan.get("title", "HUMAN IRONY")).split() if w.strip(".,!?:;\"\'()[]{}")]
        raw = " ".join(words[:3]) if words else "HUMAN IRONY"
    parts = raw.upper().split()
    return " ".join(parts[:4])[:28]

def build_lumina_thumbnail(plan, first_bg, accent_rgb, out_path):
    is_short = "short" in str(plan.get("format", "short")).lower()
    style = str(plan.get("visual_style", "Sharp Editorial Satire"))
    t_prompt = str(plan.get("thumbnail_prompt") or "").strip()
    src_bg = first_bg
    if not is_short and t_prompt:
        cand_path = out_path.with_name("thumb_scene_raw.png")
        gen_scene_image(t_prompt, style, cand_path, (1280, 720))
        if cand_path.exists():
            src_bg = cand_path
    return make_thumbnail(src_bg, _short_thumbnail_hook(plan), accent_rgb, out_path)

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

def _apply_left_vignette(im_rgb, max_alpha=225, fade_end_x=780):
    w, h = im_rgb.size
    grad = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gdr = ImageDraw.Draw(grad)
    for x in range(0, min(w, fade_end_x)):
        t = x / float(fade_end_x)
        alpha = int(max_alpha * ((1.0 - t) ** 1.45))
        gdr.line([(x, 0), (x, h)], fill=(8, 10, 16, alpha))
    return Image.alpha_composite(im_rgb.convert("RGBA"), grad).convert("RGB")

def make_thumbnail(bg_path, title, accent_rgb, out_path):
    im = ImageOps.fit(Image.open(bg_path).convert("RGB"), (1280, 720), Image.LANCZOS)
    im = _apply_left_vignette(im, max_alpha=225, fade_end_x=780)
    dr = ImageDraw.Draw(im)
    lines = [ln.upper() for ln in _split_thumb_lines(str(title)[:40])]
    font_size = 118
    fnt = load_font(font_size)
    while font_size > 64:
        fnt = load_font(font_size)
        max_w = max(dr.textbbox((0, 0), ln, font=fnt, stroke_width=4)[2] for ln in lines)
        if max_w <= 610:
            break
        font_size -= 6
    line_boxes = [dr.textbbox((0, 0), ln, font=fnt, stroke_width=4) for ln in lines]
    line_heights = [b[3] - b[1] for b in line_boxes]
    gap = 18
    total_h = sum(line_heights) + gap * (len(lines) - 1)
    start_y = max(110, (720 - total_h) // 2)
    x = 56
    # Minimal editorial accent bar above headline
    dr.rounded_rectangle([x, start_y - 30, x + 88, start_y - 20], radius=5, fill=accent_rgb)
    cur_y = start_y
    for idx, ln in enumerate(lines):
        color = (255, 255, 255) if idx == 0 else accent_rgb
        dr.text((x + 6, cur_y + 7), ln, font=fnt, fill=(0, 0, 0), stroke_width=5, stroke_fill=(0, 0, 0))
        dr.text((x, cur_y), ln, font=fnt, fill=color, stroke_width=4, stroke_fill=(10, 12, 18))
        cur_y += line_heights[idx] + gap
    im.save(out_path, quality=95)
    return out_path

def render_video(plan, audio_info, work_dir):
    q, work_dir = chr(39), Path(work_dir)
    is_short = "short" in str(plan.get("format", "short")).lower()
    w, h = (1080, 1920) if is_short else (1920, 1080)
    accent = parse_hex(plan.get("subtitle_hex_color", "#FF8A1C"))
    sub_pos, sub_style = plan.get("subtitle_position", "bottom"), plan.get("subtitle_style", "box")
    style = str(plan.get("visual_style", "Sharp Editorial Satire"))
    motions = [
        f"z={q}min(zoom+0.0012,1.12){q}:x={q}iw/2-(iw/zoom/2){q}:y={q}ih/2-(ih/zoom/2){q}",
        f"z={q}if(eq(on,1),1.12,max(1.0,zoom-0.0012)){q}:x={q}iw/2-(iw/zoom/2){q}:y={q}ih/2-(ih/zoom/2){q}",
        f"z=1.10:x={q}on*0.6{q}:y={q}ih/2-(ih/zoom/2){q}",
        f"z=1.10:x={q}max(0,iw-iw/zoom-on*0.6){q}:y={q}ih/2-(ih/zoom/2){q}",
    ]
    clips, first_bg = [], None
    for i, sc in enumerate(plan.get("scenes", [])):
        bg = gen_scene_image(sc.get("visual_prompt", "ironic human behavior observed from outside"), style, work_dir / f"bg_{i}.png", (w, h), include_character=(i == 0))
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
        for ci, c_txt in enumerate(chunks):
            ov_p = make_overlay((w, h), c_txt, accent, work_dir / f"ov_{i}_{ci}.png", comment=(plan.get("featured_comment") if (i == 1 and ci == 0) else None), pos=sub_pos, sub_style=sub_style)
            ov_paths.append(ov_p)
        cmd = ["ffmpeg", "-y", "-i", str(bg)]
        for ov_p in ov_paths:
            cmd.extend(["-i", str(ov_p)])
        fc_parts = [f"[0:v]zoompan={motions[i % len(motions)]}:d={frames}:s={w}x{h}:fps=30,format=rgba[v0]"]
        step_t = dur / max(1, len(ov_paths))
        for ci in range(len(ov_paths)):
            st_t = ci * step_t
            en_t = (ci + 1) * step_t + 0.05
            fc_parts.append(f"[{ci+1}:v]format=rgba[ov{ci}]")
            fc_parts.append(f"[v{ci}][ov{ci}]overlay=0:0:enable={q}between(t,{st_t:.3f},{en_t:.3f}){q}[v{ci+1}]")
        fc_parts.append(f"[v{len(ov_paths)}]format=yuv420p[v]")
        cmd.extend([
            "-filter_complex", ";".join(fc_parts), "-map", "[v]",
            "-t", f"{dur:.3f}", "-r", "30",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast",
            str(clip)
        ])
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        clips.append(clip)

    vlist = work_dir / "video_concat.txt"
    vlist.write_text(chr(10).join(f"file {q}{c.resolve().as_posix()}{q}" for c in clips), encoding="utf-8")
    merged = work_dir / "merged_video.mp4"
    subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(vlist), "-c", "copy", str(merged)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    final_mp4 = work_dir / "final_video.mp4"
    subprocess.run([
        "ffmpeg", "-y", "-i", str(merged), "-i", str(audio_info["master_audio"]),
        "-map", "0:v:0", "-map", "1:a:0",
        "-c:v", "copy", "-c:a", "copy", "-movflags", "+faststart", "-shortest",
        str(final_mp4)
    ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    final_dur = get_duration(final_mp4)
    expected_dur = float(audio_info["total_duration"])
    if final_dur < max(3.0, expected_dur * 0.85):
        raise RuntimeError(f"Video duration mismatch: final={final_dur:.2f}s vs audio={expected_dur:.2f}s")
    print(f"FINAL VIDEO VERIFIED: {w}x{h} | {final_dur:.2f}s")
    return {"video": final_mp4, "thumbnail": build_lumina_thumbnail(plan, first_bg, accent, work_dir / "thumbnail.jpg")}
