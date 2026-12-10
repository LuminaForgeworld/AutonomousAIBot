import json, base64, textwrap, subprocess, urllib.request
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageOps
from free_will_director import load_env

def load_font(size):
    candidates = ["C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/segoeuib.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]
    for c in candidates:
        if Path(c).exists():
            return ImageFont.truetype(c, size)
    return ImageFont.load_default()

def parse_hex(h, default=(255, 110, 20)):
    try:
        s = str(h).strip().lstrip("#")
        if len(s) == 6:
            return tuple(int(s[i:i+2], 16) for i in (0, 2, 4))
    except Exception:
        pass
    return default

def gen_scene_image(prompt, style, out_path, size):
    creds = load_env()
    acc, tok = creds["CLOUDFLARE_ACCOUNT_ID"], creds["CLOUDFLARE_API_TOKEN"]
    full_prompt = f"{prompt}, {style}, cinematic lighting, ultra detailed, no text, no letters, no watermark"
    attempts = [("@cf/black-forest-labs/flux-1-schnell", {"prompt": full_prompt, "steps": 4}), ("@cf/stabilityai/stable-diffusion-xl-base-1.0", {"prompt": full_prompt})]
    raw_img = None
    for model, payload in attempts:
        try:
            url = f"https://api.cloudflare.com/client/v4/accounts/{acc}/ai/run/{model}"
            req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=120) as resp:
                raw = resp.read()
            try:
                img_bytes = base64.b64decode(json.loads(raw.decode("utf-8"))["result"]["image"])
            except Exception:
                img_bytes = raw
            tmp = out_path.with_suffix(".raw.png")
            tmp.write_bytes(img_bytes)
            raw_img = Image.open(tmp).convert("RGB")
            tmp.unlink(missing_ok=True)
            break
        except Exception:
            continue
    if raw_img is None:
        raw_img = Image.new("RGB", size, (22, 18, 28))
    fitted = ImageOps.fit(raw_img, size, Image.LANCZOS)
    fitted.save(out_path)
    return out_path

def make_overlay(size, text, accent_rgb, out_path, comment=None):
    w, h = size
    ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    dr = ImageDraw.Draw(ov)
    if comment and comment.get("text"):
        author = str(comment.get("author", "Viewer"))[:26]
        ctext = textwrap.fill(str(comment.get("text", ""))[:110], width=32 if w < h else 52)
        f_au = load_font(34 if w < h else 30)
        f_ct = load_font(38 if w < h else 34)
        pad = 28
        box_w = int(w * (0.86 if w < h else 0.62))
        bx = (w - box_w) // 2
        by = int(h * 0.08)
        dr.rounded_rectangle([bx, by, bx + box_w, by + 210], radius=24, fill=(15, 15, 22, 220), outline=accent_rgb + (255,), width=4)
        dr.text((bx + pad, by + 18), f"@{author} commented:", font=f_au, fill=accent_rgb + (255,))
        dr.multiline_text((bx + pad, by + 68), ctext, font=f_ct, fill=(245, 245, 250, 255), spacing=8)
    clean = str(text or "").strip()
    if clean:
        f_sub = load_font(62 if w < h else 54)
        wrapped = textwrap.fill(clean.upper(), width=18 if w < h else 34)
        bbox = dr.multiline_textbbox((0, 0), wrapped, font=f_sub, align="center", spacing=10)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        tx, ty = (w - tw) // 2, int(h * (0.74 if w < h else 0.78)) - th // 2
        dr.rounded_rectangle([tx - 26, ty - 18, tx + tw + 26, ty + th + 22], radius=20, fill=(10, 10, 14, 195))
        dr.multiline_text((tx + 3, ty + 3), wrapped, font=f_sub, fill=(0, 0, 0, 220), align="center", spacing=10)
        dr.multiline_text((tx, ty), wrapped, font=f_sub, fill=accent_rgb + (255,), align="center", spacing=10)
    ov.save(out_path)
    return out_path

def make_thumbnail(bg_path, title, accent_rgb, out_path):
    im = ImageOps.fit(Image.open(bg_path).convert("RGB"), (1280, 720), Image.LANCZOS)
    ov = Image.new("RGBA", (1280, 720), (0, 0, 0, 95))
    im = Image.alpha_composite(im.convert("RGBA"), ov).convert("RGB")
    dr = ImageDraw.Draw(im)
    f_tag = load_font(34)
    f_tit = load_font(72)
    dr.rounded_rectangle([48, 44, 340, 104], radius=14, fill=accent_rgb)
    dr.text((70, 56), "LUMINA FORGE", font=f_tag, fill=(10, 10, 14))
    wrapped = textwrap.fill(str(title)[:55].upper(), width=18)
    dr.multiline_text((56, 224), wrapped, font=f_tit, fill=(0, 0, 0), spacing=12)
    dr.multiline_text((50, 218), wrapped, font=f_tit, fill=(255, 255, 255), spacing=12)
    im.save(out_path, quality=95)
    return out_path

def render_video(plan, audio_info, work_dir):
    work_dir = Path(work_dir)
    is_short = str(plan.get("format", "short")).lower() == "short"
    w, h = (1080, 1920) if is_short else (1920, 1080)
    accent = parse_hex(plan.get("subtitle_hex_color", "#FF6B00"))
    style = str(plan.get("visual_style", "Fiery Metallic Cyberpunk"))
    scenes = plan.get("scenes", [])
    durations = audio_info["durations"]
    clips = []
    first_bg = None
    motions = [
        "z='min(zoom+0.0012,1.12)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'",
        "z='if(eq(on,1),1.12,max(1.0,zoom-0.0012))':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'",
        "z=1.10:x='on*0.6':y='ih/2-(ih/zoom/2)'",
        "z=1.10:x='max(0,iw-iw/zoom-on*0.6)':y='ih/2-(ih/zoom/2)'",
    ]
    for i, sc in enumerate(scenes):
        bg = gen_scene_image(sc.get("visual_prompt", "futuristic forge"), style, work_dir / f"bg_{i}.png", (w, h))
        if first_bg is None:
            first_bg = bg
        comm = plan.get("featured_comment") if i == 1 else None
        ov = make_overlay((w, h), sc.get("on_screen_text", ""), accent, work_dir / f"ov_{i}.png", comment=comm)
        dur = durations[i]
        frames = max(30, int(dur * 30) + 2)
        clip = work_dir / f"clip_{i}.mp4"
        mexpr = motions[i % len(motions)]
        fc = f"[0:v]zoompan={mexpr}:d={frames}:s={w}x{h}:fps=30[bg];[bg][1:v]overlay=0:0[v]"
        subprocess.run(["ffmpeg", "-y", "-i", str(bg), "-i", str(ov), "-filter_complex", fc, "-map", "[v]", "-t", f"{dur:.2f}", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast", str(clip)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        clips.append(clip)
    vlist = work_dir / "video_concat.txt"
    vlist.write_text(chr(10).join(f"file {chr(39)}{c.resolve().as_posix()}{chr(39)}" for c in clips), encoding="utf-8")
    merged = work_dir / "merged_video.mp4"
    subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(vlist), "-c", "copy", str(merged)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    final_mp4 = work_dir / "final_video.mp4"
    subprocess.run(["ffmpeg", "-y", "-i", str(merged), "-i", str(audio_info["master_audio"]), "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-shortest", str(final_mp4)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    thumb = make_thumbnail(first_bg, plan.get("title", "Lumina Forge"), accent, work_dir / "thumbnail.jpg")
    return {"video": final_mp4, "thumbnail": thumb}
