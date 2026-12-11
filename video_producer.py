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

def gen_scene_image(prompt, style, out_path, size):
    import os, time
    creds = load_env()
    cf_pairs = [
        (creds.get("CLOUDFLARE_ACCOUNT_ID") or os.environ.get("CLOUDFLARE_ACCOUNT_ID"),
         creds.get("CLOUDFLARE_API_TOKEN") or os.environ.get("CLOUDFLARE_API_TOKEN")),
        (creds.get("CF_ACCOUNT_ID") or os.environ.get("CF_ACCOUNT_ID"),
         creds.get("CF_API_TOKEN") or os.environ.get("CF_API_TOKEN")),
        (creds.get("CF_ACCOUNT_ID_2") or os.environ.get("CF_ACCOUNT_ID_2"),
         creds.get("CF_API_TOKEN_2") or os.environ.get("CF_API_TOKEN_2")),
    ]
    accounts = []
    for a, t in cf_pairs:
        a, t = str(a or "").strip(), str(t or "").strip()
        if a and t and (a, t) not in accounts:
            accounts.append((a, t))

    anchor = ""
    if MIND_FILE.exists():
        try:
            anchor = json.loads(MIND_FILE.read_text(encoding="utf-8")).get("signature_visual_anchor", "")
        except Exception:
            anchor = ""
    clean_prompt = str(prompt or "").strip()
    prompt = f"{prompt}, sharp focus, crisp fine detail, clean edges, high-detail 3D render"; full_prompt = (
        f"{anchor}. Scene depicting: {clean_prompt}. Lighting/color mood: {style}. "
        "LOCKED RENDER STYLE: Consistent 3D stylized Arcane-style cinematic render, painterly 3D textures, dramatic rim lighting, NEVER photorealistic photo, NEVER flat 2D cartoon. Cinematic lighting, expressive human body language or ironic situation, clean visual composition, "
        "STRICTLY NO text, NO letters, NO words, NO numbers, NO charts, NO diagrams, NO watermark"
    )
    raw_img = None
    for model, payload in [
        ("@cf/black-forest-labs/flux-1-schnell", {"prompt": full_prompt, "steps": 8}),
        ("@cf/bytedance/stable-diffusion-xl-lightning", {"prompt": full_prompt}),
        ("@cf/lykon/dreamshaper-8-lcm", {"prompt": full_prompt}),
    ]:
        for acc_idx, (acc, tok) in enumerate(accounts, 1):
            try:
                print(f"Generating image via CF#{acc_idx} ({model})...", flush=True)
                url = f"https://api.cloudflare.com/client/v4/accounts/{acc}/ai/run/{model}"
                req = urllib.request.Request(
                    url,
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=90) as resp:
                    raw = resp.read()
                try:
                    img_bytes = base64.b64decode(json.loads(raw.decode("utf-8"))["result"]["image"])
                except Exception:
                    img_bytes = raw
                tmp = out_path.with_suffix(".raw.png")
                tmp.write_bytes(img_bytes)
                cand = Image.open(tmp).convert("RGB")
                tmp.unlink(missing_ok=True)
                if not _is_blank_or_dark(cand):
                    raw_img = cand
                    break
            except Exception as e:
                print(f"CF#{acc_idx} ({model}) image note: {e}", flush=True)
                continue
        if raw_img is not None:
            break
    if raw_img is None:
        try:
            print("Generating image via Pollinations fallback...", flush=True)
            pw, ph = (768, 1344) if size[0] < size[1] else (1344, 768)
            qs = urllib.parse.urlencode({"width": pw, "height": ph, "model": "flux", "nologo": "true", "enhance": "true"})
            purl = f"https://image.pollinations.ai/prompt/{urllib.parse.quote(full_prompt)}?{qs}"
            raw = None
            for attempt in range(1, 4):
                try:
                    preq = urllib.request.Request(f"{purl}{chr(38)}seed={int(time.time()) + attempt}", headers={"User-Agent": "Mozilla/5.0"})
                    with urllib.request.urlopen(preq, timeout=90) as resp:
                        raw = resp.read()
                    if raw:
                        break
                except Exception as pe:
                    print(f"Pollinations retry {attempt}/3 note: {pe}", flush=True)
                    time.sleep(6 * attempt)
            if not raw:
                raise RuntimeError("Pollinations returned empty response")
            tmp = out_path.with_suffix(".raw.png")
            tmp.write_bytes(raw)
            cand = Image.open(tmp).convert("RGB")
            tmp.unlink(missing_ok=True)
            if not _is_blank_or_dark(cand):
                raw_img = cand
        except Exception as e:
            print(f"Pollinations fallback note: {e}", flush=True)
    if raw_img is None:
        raise RuntimeError(f"IMAGE_LOCK_FAILED: no real image generated for scene: {clean_prompt[:60]}")
    ImageOps.fit(raw_img, size, Image.LANCZOS).save(out_path)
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
        wrapped = textwrap.fill(clean.upper(), width=16 if is_vert else 32)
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

def make_thumbnail(bg_path, title, accent_rgb, out_path):
    im = ImageOps.fit(Image.open(bg_path).convert("RGB"), (1280, 720), Image.LANCZOS)
    im = Image.alpha_composite(im.convert("RGBA"), Image.new("RGBA", (1280, 720), (0, 0, 0, 85))).convert("RGB")
    dr = ImageDraw.Draw(im)
    dr.rounded_rectangle([44, 40, 320, 96], radius=14, fill=accent_rgb)
    dr.text((64, 52), "LUMINA FORGE", font=load_font(30), fill=(10, 10, 14))
    wrapped = textwrap.fill(str(title)[:52].upper(), width=20)
    dr.multiline_text((48, 216), wrapped, font=load_font(62), fill=(0, 0, 0), spacing=10)
    dr.multiline_text((44, 212), wrapped, font=load_font(62), fill=(255, 255, 255), spacing=10)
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
        bg = gen_scene_image(sc.get("visual_prompt", "ironic human behavior observed from outside"), style, work_dir / f"bg_{i}.png", (w, h))
        if first_bg is None:
            first_bg = bg
        ov = make_overlay((w, h), sc.get("on_screen_text", ""), accent, work_dir / f"ov_{i}.png", comment=(plan.get("featured_comment") if i == 1 else None), pos=sub_pos, sub_style=sub_style)
        dur = float(audio_info["durations"][i])
        clip = work_dir / f"clip_{i}.mp4"
        frames = max(45, int(round(dur * 30)) + 15)
        fc = f"[0:v]zoompan={motions[i % len(motions)]}:d={frames}:s={w}x{h}:fps=30,format=rgba[bg];[1:v]format=rgba[ov];[bg][ov]overlay=0:0:eof_action=repeat,format=yuv420p[v]"
        subprocess.run([
            "ffmpeg", "-y", "-i", str(bg), "-i", str(ov),
            "-filter_complex", fc, "-map", "[v]",
            "-t", f"{dur:.3f}", "-r", "30",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast",
            str(clip)
        ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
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
