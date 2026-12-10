import json, base64, textwrap, subprocess, urllib.request
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageOps
from free_will_director import load_env, MIND_FILE

def load_font(size):
    for c in ("C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/segoeuib.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
        if Path(c).exists(): return ImageFont.truetype(c, size)
    return ImageFont.load_default()

def parse_hex(h, default=(255, 138, 28)):
    try:
        s = str(h).strip().lstrip("#")
        if len(s) == 6: return tuple(int(s[i:i+2], 16) for i in (0, 2, 4))
    except Exception: pass
    return default

def gen_scene_image(prompt, style, out_path, size):
    creds = load_env()
    acc, tok = creds["CLOUDFLARE_ACCOUNT_ID"], creds["CLOUDFLARE_API_TOKEN"]
    anchor = "" if not MIND_FILE.exists() else json.loads(MIND_FILE.read_text(encoding="utf-8")).get("signature_visual_anchor", "")
    full_prompt = f"{anchor}. {prompt}. Style: {style}. Dramatic lighting, NO text, NO letters, NO words, NO watermark"
    raw_img = None
    for model, payload in [("@cf/black-forest-labs/flux-1-schnell", {"prompt": full_prompt, "steps": 4}), ("@cf/stabilityai/stable-diffusion-xl-base-1.0", {"prompt": full_prompt})]:
        try:
            url = f"https://api.cloudflare.com/client/v4/accounts/{acc}/ai/run/{model}"
            req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=120) as resp: raw = resp.read()
            try: img_bytes = base64.b64decode(json.loads(raw.decode("utf-8"))["result"]["image"])
            except Exception: img_bytes = raw
            tmp = out_path.with_suffix(".raw.png"); tmp.write_bytes(img_bytes); raw_img = Image.open(tmp).convert("RGB"); tmp.unlink(missing_ok=True); break
        except Exception: continue
    if raw_img is None: raw_img = Image.new("RGB", size, (22, 18, 28))
    ImageOps.fit(raw_img, size, Image.LANCZOS).save(out_path)
    return out_path

def make_overlay(size, text, accent_rgb, out_path, comment=None, pos="bottom", sub_style="box"):
    w, h = size
    ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    dr = ImageDraw.Draw(ov)
    pos_key = str(pos or "bottom").lower().strip()
    if pos_key not in ("top", "center", "bottom"): pos_key = "bottom"
    if comment and comment.get("text"):
        author = str(comment.get("author", "Viewer"))[:24]
        ctext = textwrap.fill(str(comment.get("text", ""))[:105], width=28 if w < h else 48)
        f_au, f_ct = load_font(30 if w < h else 28), load_font(34 if w < h else 30)
        box_w = int(w * (0.84 if w < h else 0.58))
        bx, by = (w - box_w) // 2, int(h * 0.66) if pos_key == "top" else int(h * 0.08)
        dr.rounded_rectangle([bx, by, bx + box_w, by + 195], radius=22, fill=(14, 14, 20, 225), outline=accent_rgb + (255,), width=3)
        dr.text((bx + 24, by + 16), f"@{author}:", font=f_au, fill=accent_rgb + (255,))
        dr.multiline_text((bx + 24, by + 56), ctext, font=f_ct, fill=(248, 248, 252, 255), spacing=6)
    clean = str(text or "").strip()
    if clean:
        f_sub = load_font(52 if w < h else 48)
        wrapped = textwrap.fill(clean.upper(), width=16 if w < h else 32)
        bbox = dr.multiline_textbbox((0, 0), wrapped, font=f_sub, align="center", spacing=8)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        if tw + 72 > w:
            f_sub = load_font(42 if w < h else 40)
            wrapped = textwrap.fill(clean.upper(), width=18 if w < h else 34)
            bbox = dr.multiline_textbbox((0, 0), wrapped, font=f_sub, align="center", spacing=8)
            tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        tx = max(36, (w - tw) // 2)
        ty = int(h * 0.14) if pos_key == "top" else (int(h * 0.48) - th // 2 if pos_key == "center" else int(h * 0.78) - th // 2)
        st = str(sub_style or "box").lower().strip()
        if st != "outline":
            rad = 999 if st == "pill" else 18
            dr.rounded_rectangle([max(16, tx-24), max(16, ty-16), min(w-16, tx+tw+24), min(h-16, ty+th+16)], radius=rad, fill=(10, 10, 16, 205), outline=accent_rgb + (210,), width=2)
        dr.multiline_text((tx + 3, ty + 3), wrapped, font=f_sub, fill=(0, 0, 0, 235), align="center", spacing=8)
        dr.multiline_text((tx, ty), wrapped, font=f_sub, fill=accent_rgb + (255,), align="center", spacing=8)
    ov.save(out_path); return out_path

def make_thumbnail(bg_path, title, accent_rgb, out_path):
    im = ImageOps.fit(Image.open(bg_path).convert("RGB"), (1280, 720), Image.LANCZOS)
    im = Image.alpha_composite(im.convert("RGBA"), Image.new("RGBA", (1280, 720), (0, 0, 0, 85))).convert("RGB")
    dr = ImageDraw.Draw(im)
    dr.rounded_rectangle([44, 40, 320, 96], radius=14, fill=accent_rgb)
    dr.text((64, 52), "LUMINA FORGE", font=load_font(30), fill=(10, 10, 14))
    wrapped = textwrap.fill(str(title)[:52].upper(), width=20)
    dr.multiline_text((48, 216), wrapped, font=load_font(62), fill=(0, 0, 0), spacing=10)
    dr.multiline_text((44, 212), wrapped, font=load_font(62), fill=(255, 255, 255), spacing=10)
    im.save(out_path, quality=95); return out_path

def render_video(plan, audio_info, work_dir):
    q, work_dir = chr(39), Path(work_dir)
    w, h = (1080, 1920) if str(plan.get("format", "short")).lower() == "short" else (1920, 1080)
    accent = parse_hex(plan.get("subtitle_hex_color", "#FF8A1C"))
    sub_pos, sub_style = plan.get("subtitle_position", "bottom"), plan.get("subtitle_style", "box")
    style = str(plan.get("visual_style", "Fiery Metallic Cyberpunk"))
    motions = [f"z={q}min(zoom+0.0012,1.12){q}:x={q}iw/2-(iw/zoom/2){q}:y={q}ih/2-(ih/zoom/2){q}", f"z={q}if(eq(on,1),1.12,max(1.0,zoom-0.0012)){q}:x={q}iw/2-(iw/zoom/2){q}:y={q}ih/2-(ih/zoom/2){q}", f"z=1.10:x={q}on*0.6{q}:y={q}ih/2-(ih/zoom/2){q}", f"z=1.10:x={q}max(0,iw-iw/zoom-on*0.6){q}:y={q}ih/2-(ih/zoom/2){q}"]
    clips, first_bg = [], None
    for i, sc in enumerate(plan.get("scenes", [])):
        bg = gen_scene_image(sc.get("visual_prompt", "futuristic AI debater in glowing amber studio"), style, work_dir / f"bg_{i}.png", (w, h))
        if first_bg is None: first_bg = bg
        ov = make_overlay((w, h), sc.get("on_screen_text", ""), accent, work_dir / f"ov_{i}.png", comment=(plan.get("featured_comment") if i == 1 else None), pos=sub_pos, sub_style=sub_style)
        dur = audio_info["durations"][i]
        clip = work_dir / f"clip_{i}.mp4"
        fc = f"[0:v]zoompan={motions[i % len(motions)]}:d={max(30, int(dur * 30) + 6)}:s={w}x{h}:fps=30[bg];[bg][1:v]overlay=0:0:shortest=1[v]"
        subprocess.run(["ffmpeg", "-y", "-i", str(bg), "-i", str(ov), "-filter_complex", fc, "-map", "[v]", "-t", f"{dur:.2f}", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast", str(clip)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        clips.append(clip)
    vlist = work_dir / "video_concat.txt"
    vlist.write_text(chr(10).join(f"file {q}{c.resolve().as_posix()}{q}" for c in clips), encoding="utf-8")
    merged = work_dir / "merged_video.mp4"
    subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(vlist), "-c", "copy", str(merged)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    final_mp4 = work_dir / "final_video.mp4"
    subprocess.run(["ffmpeg", "-y", "-i", str(merged), "-i", str(audio_info["master_audio"]), "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-shortest", str(final_mp4)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return {"video": final_mp4, "thumbnail": make_thumbnail(first_bg, plan.get("title", "Lumina Forge"), accent, work_dir / "thumbnail.jpg")}
