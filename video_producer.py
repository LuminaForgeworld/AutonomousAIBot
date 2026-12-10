import array
import base64
import json
import math
import os
import subprocess
import textwrap
import time
import urllib.request
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

BASE_DIR = Path(__file__).resolve().parent
MIND_FILE = BASE_DIR / "memory" / "mind.json"


def load_env():
    env = dict(os.environ)
    env_file = BASE_DIR / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    return env


def parse_hex(hex_str, default=(255, 138, 28)):
    s = str(hex_str or "").strip().lstrip("#")
    if len(s) == 6:
        try:
            return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
        except Exception:
            pass
    return default


def load_font(size):
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/segoeui.ttf",
    ]
    for fp in candidates:
        if Path(fp).exists():
            try:
                return ImageFont.truetype(fp, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def get_duration(media_path):
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(media_path),
    ]
    out = subprocess.check_output(cmd, stderr=subprocess.DEVNULL).decode("utf-8").strip()
    return float(out)


def _is_blank_or_dark(img):
    small = img.resize((32, 32)).convert("L")
    px = list(small.getdata())
    avg = sum(px) / max(1, len(px))
    return avg < 14 or (max(px) - min(px)) < 12


def _fallback_scene_image(prompt, style, size):
    w, h = size
    im = Image.new("RGB", (w, h), (12, 14, 22))
    dr = ImageDraw.Draw(im)
    for y in range(0, h, 8):
        t = y / max(1, h)
        r = int(16 + 26 * t)
        g = int(18 + 20 * (1 - abs(t - 0.5) * 2))
        b = int(32 + 36 * (1 - t))
        dr.line([(0, y), (w, y)], fill=(r, g, b), width=8)
    cx, cy = w // 2, int(h * 0.48)
    rad = min(w, h) // 3
    for k in range(4, 0, -1):
        dr.ellipse(
            [cx - rad * k // 2, cy - rad * k // 2, cx + rad * k // 2, cy + rad * k // 2],
            outline=(255, 138, 28),
            width=3,
        )
    return im.filter(ImageFilter.GaussianBlur(radius=2))


def extract_audio_envelope(audio_path, fps=30):
    sample_rate = 3000
    samples_per_frame = max(1, sample_rate // fps)
    try:
        raw = subprocess.check_output(
            [
                "ffmpeg", "-v", "error", "-i", str(audio_path),
                "-ac", "1", "-ar", str(sample_rate), "-f", "s16le", "-",
            ],
            stderr=subprocess.DEVNULL,
        )
        pcm = array.array("h")
        pcm.frombytes(raw[: len(raw) - (len(raw) % 2)])
        rms_vals = []
        for i in range(0, len(pcm), samples_per_frame):
            chunk = pcm[i : i + samples_per_frame]
            if not chunk:
                break
            sq = sum(int(x) * int(x) for x in chunk) / len(chunk)
            rms_vals.append(math.sqrt(sq))
        if not rms_vals:
            return [0.25]
        sorted_v = sorted(rms_vals)
        peak = sorted_v[int(len(sorted_v) * 0.95)] or max(rms_vals) or 1.0
        env = []
        smooth = 0.15
        for v in rms_vals:
            norm = min(1.0, max(0.0, v / peak))
            smooth = smooth * 0.45 + norm * 0.55
            env.append(smooth)
        return env
    except Exception:
        return [0.35]


def _draw_neural_orb_frame(box_size, amp, t_sec, accent_rgb, is_hud=False):
    im = Image.new("RGBA", (box_size, box_size), (0, 0, 0, 0))
    cx = cy = box_size // 2
    base_r = box_size * (0.23 if is_hud else 0.21)
    pulse_r = base_r * (1.0 + 0.34 * amp + 0.04 * math.sin(t_sec * 3.2))

    # 1. Soft multi-layer ambient glow aura
    glow = Image.new("RGBA", (box_size, box_size), (0, 0, 0, 0))
    gdr = ImageDraw.Draw(glow)
    for layer in range(5, 0, -1):
        rr = int(pulse_r * (1.0 + layer * (0.22 + 0.10 * amp)))
        alpha = int((26 + 34 * amp) * (6 - layer) / 5)
        gdr.ellipse(
            [cx - rr, cy - rr, cx + rr, cy + rr],
            fill=accent_rgb + (min(165, alpha),),
        )
    glow = glow.filter(ImageFilter.GaussianBlur(radius=max(8, box_size // 18)))
    im = Image.alpha_composite(im, glow)
    dr = ImageDraw.Draw(im)

    # 2. Outer dashed telemetry ring
    outer_r = int(base_r * 1.68 + amp * 12)
    segments = 24
    rot1 = t_sec * 0.55
    for s in range(segments):
        if s % 2 == 1:
            continue
        a0 = math.degrees(rot1 + (2 * math.pi * s / segments))
        a1 = a0 + (360.0 / segments) * 0.65
        dr.arc(
            [cx - outer_r, cy - outer_r, cx + outer_r, cy + outer_r],
            start=a0,
            end=a1,
            fill=accent_rgb + (135,),
            width=max(2, box_size // 170),
        )

    # 3. Counter-rotating synaptic orbital rings + glowing nodes
    for ring_idx, (mult, speed, nodes) in enumerate([(1.36, -0.9, 6), (1.14, 1.35, 8)]):
        rr = int(base_r * mult + amp * (10 - ring_idx * 3))
        dr.ellipse(
            [cx - rr, cy - rr, cx + rr, cy + rr],
            outline=accent_rgb + (165 if ring_idx else 115,),
            width=max(2, box_size // 190),
        )
        for n in range(nodes):
            ang = t_sec * speed + (2 * math.pi * n / nodes)
            nx = cx + math.cos(ang) * rr
            ny = cy + math.sin(ang) * rr
            nr = max(3, int((box_size / 95) * (0.85 + 0.65 * amp)))
            dr.ellipse([nx - nr, ny - nr, nx + nr, ny + nr], fill=(245, 248, 255, 235))

    # 4. Audio-reactive harmonic wave ring around core
    wave_pts = []
    n_pts = 48
    for k in range(n_pts):
        theta = 2 * math.pi * k / n_pts
        ripple = (
            math.sin(theta * 6 + t_sec * 9.0) * 0.55
            + math.cos(theta * 10 - t_sec * 6.5) * 0.45
        )
        wr = pulse_r * (1.03 + amp * 0.24 * ripple)
        wave_pts.append((cx + math.cos(theta) * wr, cy + math.sin(theta) * wr))
    wave_pts.append(wave_pts[0])
    dr.line(wave_pts, fill=(255, 245, 230, 225), width=max(2, box_size // 150))

    # 5. Inner luminous AI core sphere
    core_r = int(pulse_r * 0.78)
    dr.ellipse(
        [cx - core_r, cy - core_r, cx + core_r, cy + core_r],
        fill=accent_rgb + (235,),
        outline=(255, 255, 255, 220),
        width=max(2, box_size // 160),
    )
    hot_r = int(core_r * (0.48 + 0.18 * amp))
    dr.ellipse(
        [cx - hot_r, cy - hot_r, cx + hot_r, cy + hot_r],
        fill=(255, 250, 242, 230),
    )
    return im


def _render_orb_overlay_clip(box_size, dur, env, start_sec, accent_rgb, out_mov, fps=30, is_hud=False):
    total_frames = max(1, int(round(dur * fps)))
    cmd = [
        "ffmpeg", "-y",
        "-f", "rawvideo", "-vcodec", "rawvideo",
        "-pix_fmt", "rgba", "-s", f"{box_size}x{box_size}", "-r", str(fps),
        "-i", "-",
        "-c:v", "png",
        str(out_mov),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    env_len = max(1, len(env))
    try:
        for f in range(total_frames):
            t_global = start_sec + (f / fps)
            idx = min(env_len - 1, int(t_global * fps))
            amp = env[idx]
            frame_im = _draw_neural_orb_frame(box_size, amp, t_global, accent_rgb, is_hud=is_hud)
            proc.stdin.write(frame_im.tobytes())
    finally:
        if proc.stdin:
            proc.stdin.close()
        proc.wait()
    if proc.returncode != 0:
        raise RuntimeError(f"Failed rendering neural orb stream: {out_mov}")
    return out_mov


def _build_short_stage_bg(size, accent_rgb, scene_idx, total_scenes, out_path):
    w, h = size
    im = Image.new("RGB", (w, h), (7, 9, 15))
    dr = ImageDraw.Draw(im)
    for y in range(0, h, 6):
        t = y / max(1, h)
        dist_mid = 1.0 - abs(t - 0.43) * 1.6
        glow_k = max(0.0, dist_mid)
        r = int(7 + accent_rgb[0] * 0.11 * glow_k)
        g = int(9 + accent_rgb[1] * 0.11 * glow_k)
        b = int(15 + accent_rgb[2] * 0.13 * glow_k + 12 * (1 - t))
        dr.line([(0, y), (w, y)], fill=(r, g, b), width=6)

    # Subtle neural grid lines
    grid_col = (22, 27, 40)
    for gx in range(90, w, 180):
        dr.line([(gx, 0), (gx, h)], fill=grid_col, width=1)
    for gy in range(160, h, 220):
        dr.line([(0, gy), (w, gy)], fill=grid_col, width=1)

    # Top AI Identity Pill
    pill_w, pill_h = 440, 56
    px = (w - pill_w) // 2
    py = 76
    dr.rounded_rectangle(
        [px, py, px + pill_w, py + pill_h],
        radius=28,
        fill=(14, 18, 28),
        outline=accent_rgb,
        width=2,
    )
    dr.ellipse([px + 22, py + 19, px + 40, py + 37], fill=accent_rgb)
    dr.text(
        (px + 54, py + 14),
        f"LUMINA CORE // {scene_idx + 1:02d}/{total_scenes:02d}",
        font=load_font(24),
        fill=(240, 244, 252),
    )
    im.save(out_path)
    return out_path


def gen_scene_image(prompt, style, out_path, size):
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
    full_prompt = (
        f"{anchor}. Scene depicting: {clean_prompt}. Visual mood/style: {style}. "
        "Cinematic lighting, expressive human body language or ironic situation, clean visual composition, "
        "STRICTLY NO text, NO letters, NO words, NO numbers, NO charts, NO diagrams, NO watermark"
    )
    raw_img = None
    for model, payload in [
        ("@cf/black-forest-labs/flux-1-schnell", {"prompt": full_prompt, "steps": 4}),
        ("@cf/stabilityai/stable-diffusion-xl-base-1.0", {"prompt": full_prompt}),
    ]:
        for acc_idx, (acc, tok) in enumerate(accounts, 1):
            try:
                print(f"Generating scene image via CF#{acc_idx} ({model})...", flush=True)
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
        raw_img = _fallback_scene_image(clean_prompt, style, size)
    ImageOps.fit(raw_img, size, Image.LANCZOS).save(out_path)
    time.sleep(1.5)
    return out_path


def make_overlay(size, text, accent_rgb, out_path, comment=None, pos="bottom", sub_style="box", hud_box=None):
    w, h = size
    is_vert = w < h
    ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    dr = ImageDraw.Draw(ov)
    pos_key = str(pos or "bottom").lower().strip()
    if pos_key not in ("top", "bottom"):
        pos_key = "bottom"

    # Holographic AI Host Frame in Long-Form Mode
    if hud_box and not is_vert:
        hx, hy, hs = hud_box
        dr.rounded_rectangle(
            [hx - 10, hy - 36, hx + hs + 10, hy + hs + 10],
            radius=20,
            fill=(10, 13, 22, 205),
            outline=accent_rgb + (225,),
            width=2,
        )
        dr.ellipse([hx + 6, hy - 24, hx + 20, hy - 10], fill=accent_rgb + (255,))
        dr.text((hx + 28, hy - 28), "LUMINA AI", font=load_font(20), fill=(240, 244, 252, 245))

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
        by = int(h * 0.10) if is_vert else int(h * 0.04)
        if is_vert:
            by = 165
        dr.rounded_rectangle([bx, by, bx + box_w, by + box_h], radius=20, fill=(14, 14, 20, 225), outline=accent_rgb + (255,), width=3)
        dr.text((bx + pad_x, by + pad_y), f"@{author}:", font=f_au, fill=accent_rgb + (255,))
        dr.multiline_text((bx + pad_x, by + pad_y + auh + 10), ctext, font=f_ct, fill=(248, 248, 252, 255), spacing=6)

    clean = str(text or "").strip()
    if clean:
        f_sub = load_font(56 if is_vert else 48)
        wrapped = textwrap.fill(clean.upper(), width=17 if is_vert else 32)
        bbox = dr.multiline_textbbox((0, 0), wrapped, font=f_sub, align="center", spacing=8)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        if tw + 80 > w:
            f_sub = load_font(44 if is_vert else 38)
            wrapped = textwrap.fill(clean.upper(), width=20 if is_vert else 36)
            bbox = dr.multiline_textbbox((0, 0), wrapped, font=f_sub, align="center", spacing=8)
            tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        tx = max(36, (w - tw) // 2)
        if is_vert:
            ty = int(h * 0.75) - th // 2
        elif pos_key == "top":
            ty = int(h * 0.06)
        else:
            ty = int(h * 0.85) - th // 2
        st = str(sub_style or "box").lower().strip()
        if st != "outline":
            rad = 999 if st == "pill" else 18
            dr.rounded_rectangle(
                [max(16, tx - 26), max(16, ty - 16), min(w - 16, tx + tw + 26), min(h - 16, ty + th + 16)],
                radius=rad,
                fill=(10, 10, 16, 218),
                outline=accent_rgb + (225,),
                width=2,
            )
        dr.multiline_text((tx + 3, ty + 3), wrapped, font=f_sub, fill=(0, 0, 0, 235), align="center", spacing=8)
        dr.multiline_text((tx, ty), wrapped, font=f_sub, fill=accent_rgb + (255,), align="center", spacing=8)
    ov.save(out_path)
    return out_path


def _short_thumbnail_hook(plan):
    raw = str(plan.get("thumbnail_hook") or "").strip()
    if not raw:
        words = [w.strip(chr(34)+chr(39)+'.,!?:;()[]{}') for w in str(plan.get('title', 'HUMAN IRONY')).split() if w.strip(chr(34)+chr(39)+'.,!?:;()[]{}')]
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
    im = Image.alpha_composite(im.convert("RGBA"), Image.new("RGBA", (1280, 720), (0, 0, 0, 85))).convert("RGBA")
    orb = _draw_neural_orb_frame(280, 0.72, 1.4, accent_rgb, is_hud=True)
    im.alpha_composite(orb, (940, 220))
    im = im.convert("RGB")
    dr = ImageDraw.Draw(im)
    dr.rounded_rectangle([44, 40, 320, 96], radius=14, fill=accent_rgb)
    dr.text((64, 52), "LUMINA FORGE", font=load_font(30), fill=(10, 10, 14))
    wrapped = textwrap.fill(str(title)[:52].upper(), width=18)
    dr.multiline_text((48, 216), wrapped, font=load_font(64), fill=(0, 0, 0), spacing=10)
    dr.multiline_text((44, 212), wrapped, font=load_font(64), fill=(255, 255, 255), spacing=10)
    im.save(out_path, quality=95)
    return out_path


def render_video(plan, audio_info, work_dir):
    q, work_dir = chr(39), Path(work_dir)
    is_short = "short" in str(plan.get("format", "short")).lower()
    w, h = (1080, 1920) if is_short else (1920, 1080)
    accent = parse_hex(plan.get("subtitle_hex_color", "#FF8A1C"))
    sub_pos, sub_style = plan.get("subtitle_position", "bottom"), plan.get("subtitle_style", "box")
    style = str(plan.get("visual_style", "Sharp Editorial Satire"))
    scenes = plan.get("scenes", [])
    env = extract_audio_envelope(audio_info["master_audio"], fps=30)

    motions = [
        f"z={q}min(zoom+0.0012,1.12){q}:x={q}iw/2-(iw/zoom/2){q}:y={q}ih/2-(ih/zoom/2){q}",
        f"z={q}if(eq(on,1),1.12,max(1.0,zoom-0.0012)){q}:x={q}iw/2-(iw/zoom/2){q}:y={q}ih/2-(ih/zoom/2){q}",
        f"z=1.10:x={q}on*0.6{q}:y={q}ih/2-(ih/zoom/2){q}",
        f"z=1.10:x={q}max(0,iw-iw/zoom-on*0.6){q}:y={q}ih/2-(ih/zoom/2){q}",
    ]

    orb_size = 540 if is_short else 250
    orb_x = (w - orb_size) // 2 if is_short else (w - orb_size - 42)
    orb_y = int(h * 0.43) - (orb_size // 2) if is_short else 64
    hud_box = None if is_short else (orb_x, orb_y, orb_size)

    clips, first_bg = [], None
    elapsed_sec = 0.0
    for i, sc in enumerate(scenes):
        dur = float(audio_info["durations"][i])
        if is_short:
            bg = _build_short_stage_bg((w, h), accent, i, len(scenes), work_dir / f"bg_{i}.png")
        else:
            bg = gen_scene_image(
                sc.get("visual_prompt", "ironic human behavior observed from outside"),
                style,
                work_dir / f"bg_{i}.png",
                (w, h),
            )
        if first_bg is None:
            first_bg = bg

        ov = make_overlay(
            (w, h),
            sc.get("on_screen_text", ""),
            accent,
            work_dir / f"ov_{i}.png",
            comment=(plan.get("featured_comment") if i == 1 else None),
            pos=sub_pos,
            sub_style=sub_style,
            hud_box=hud_box,
        )
        orb_mov = _render_orb_overlay_clip(
            orb_size, dur, env, elapsed_sec, accent, work_dir / f"orb_{i}.mov", fps=30, is_hud=(not is_short)
        )
        clip = work_dir / f"clip_{i}.mp4"
        if is_short:
            fc = (
                f"[0:v]scale={w}:{h},format=rgba[bg];"
                f"[1:v]format=rgba[ov];"
                f"[2:v]format=rgba[orb];"
                f"[bg][orb]overlay={orb_x}:{orb_y}:eof_action=repeat[s1];"
                f"[s1][ov]overlay=0:0:eof_action=repeat,format=yuv420p[v]"
            )
        else:
            frames = max(45, int(round(dur * 30)) + 15)
            fc = (
                f"[0:v]zoompan={motions[i % len(motions)]}:d={frames}:s={w}x{h}:fps=30,format=rgba[bg];"
                f"[1:v]format=rgba[ov];"
                f"[2:v]format=rgba[orb];"
                f"[bg][ov]overlay=0:0:eof_action=repeat[s1];"
                f"[s1][orb]overlay={orb_x}:{orb_y}:eof_action=repeat,format=yuv420p[v]"
            )
        subprocess.run(
            [
                "ffmpeg", "-y", "-i", str(bg), "-i", str(ov), "-i", str(orb_mov),
                "-filter_complex", fc, "-map", "[v]",
                "-t", f"{dur:.3f}", "-r", "30",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast",
                str(clip),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        clips.append(clip)
        elapsed_sec += dur

    vlist = work_dir / "video_concat.txt"
    vlist.write_text(chr(10).join(f"file {q}{c.resolve().as_posix()}{q}" for c in clips), encoding="utf-8")
    merged = work_dir / "merged_video.mp4"
    subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(vlist), "-c", "copy", str(merged)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    final_mp4 = work_dir / "final_video.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(merged), "-i", str(audio_info["master_audio"]),
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "copy", "-c:a", "copy", "-movflags", "+faststart", "-shortest",
            str(final_mp4),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    final_dur = get_duration(final_mp4)
    expected_dur = float(audio_info["total_duration"])
    if final_dur < max(3.0, expected_dur * 0.85):
        raise RuntimeError(f"Video duration mismatch: final={final_dur:.2f}s vs audio={expected_dur:.2f}s")
    print(f"FINAL VIDEO VERIFIED: {w}x{h} | {final_dur:.2f}s", flush=True)
    return {"video": final_mp4, "thumbnail": build_lumina_thumbnail(plan, first_bg, accent, work_dir / "thumbnail.jpg")}
