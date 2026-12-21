import json
import re
import subprocess
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont


def _bright_accent(rgb, fallback=(56, 189, 248)):
    try:
        r, g, b = int(rgb[0]), int(rgb[1]), int(rgb[2])
        if 0.299 * r + 0.587 * g + 0.114 * b < 115:
            return fallback
        return (r, g, b)
    except Exception:
        return fallback


def _load_sub_font(size, rtl=False):
    here = Path(__file__).resolve().parent
    if rtl:
        candidates = (
            str(here / "assets" / "Vazirmatn-Bold.ttf"),
            "C:/Windows/Fonts/arialbd.ttf",
            "C:/Windows/Fonts/segoeuib.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        )
        for c in candidates:
            if Path(c).exists():
                try:
                    return ImageFont.truetype(c, size, layout_engine=ImageFont.Layout.BASIC)
                except Exception:
                    return ImageFont.truetype(c, size)
    else:
        candidates = (
            "C:/Windows/Fonts/segoeuib.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        )
        for c in candidates:
            if Path(c).exists():
                return ImageFont.truetype(c, size)
    return ImageFont.load_default()


def _text_w(dr, txt, font):
    try:
        return float(dr.textlength(txt, font=font))
    except Exception:
        bb = dr.textbbox((0, 0), txt, font=font)
        return float(bb[2] - bb[0])


def _clean_display_text(text, rtl=False):
    t = str(text or "").strip()
    if rtl:
        t = re.sub(r"(?<=[\u0600-\u06FF\u200c])[A-Za-z]+(?=[\u0600-\u06FF\u200c])", "", t)
    else:
        t = "".join(c for c in t if ord(c) < 128 or c in "’‘“”–—")
        t = (
            t.replace("’", "'")
            .replace("‘", "'")
            .replace("“", '"')
            .replace("”", '"')
            .replace("–", "-")
            .replace("—", "-")
        )
    return " ".join(t.split())


def _fallback_words(text, dur, rtl=False):
    toks = _clean_display_text(text, rtl=rtl).split()
    if not toks:
        return []
    weights = []
    for tok in toks:
        base = max(1.5, float(len(re.sub(r"[^\w\u0600-\u06FF]", "", tok))))
        if tok and tok[-1] in "،؛,.?!؟!:":
            base += 1.6
        weights.append(base)
    tot_w = sum(weights) or 1.0
    t_start = 0.04
    t_end = max(0.25, float(dur) - 0.06)
    usable = max(0.2, t_end - t_start)
    cur = t_start
    out = []
    for tok, wt in zip(toks, weights):
        wd = usable * (wt / tot_w)
        out.append({"text": tok, "start": round(cur, 3), "end": round(cur + wd, 3)})
        cur += wd
    return out


def _chunk_words(words, chunk_sz, rtl=False):
    if not words:
        return []
    bad_tail = {"و", "که", "به", "از", "در", "با", "تا", "یا", "اما", "ولی", "برای"} if rtl else {
        "a", "an", "the", "of", "to", "in", "on", "at", "for", "and", "or", "but", "with"
    }
    chunks = []
    i = 0
    n = len(words)
    while i < n:
        end = min(n, i + chunk_sz)
        if end < n and (end - i) > 2:
            last_tok = str(words[end - 1]["text"]).lower().strip("،؛,.?!؟!:")
            if last_tok in bad_tail:
                end -= 1
        if n - end == 1:
            end = n
        chunks.append(words[i:end])
        i = end
    return chunks


def _shape_token(tok, rtl=False):
    if not rtl:
        return str(tok)
    import arabic_reshaper
    from bidi.algorithm import get_display
    return get_display(arabic_reshaper.reshape(str(tok)), base_dir="R")


def _visual_order_rtl(items):
    rev = list(reversed(items))
    out = []
    i = 0
    while i < len(rev):
        is_ascii = bool(re.search(r"[A-Za-z0-9]", rev[i][1])) and not bool(re.search(r"[\u0600-\u06FF]", rev[i][1]))
        if is_ascii:
            j = i
            while j < len(rev):
                ok = bool(re.search(r"[A-Za-z0-9]", rev[j][1])) and not bool(re.search(r"[\u0600-\u06FF]", rev[j][1]))
                if not ok:
                    break
                j += 1
            out.extend(reversed(rev[i:j]))
            i = j
        else:
            out.append(rev[i])
            i += 1
    return out


def _layout_chunk(dr, chunk, max_text_w, is_short, rtl):
    fs_start = 48 if is_short else 38
    fs_min = 30 if is_short else 24
    best = None
    for fs in range(fs_start, fs_min - 1, -2):
        font = _load_sub_font(fs, rtl=rtl)
        sp_w = max(_text_w(dr, " ", font), fs * 0.25)
        items = []
        for idx, wd in enumerate(chunk):
            disp = _shape_token(wd["text"], rtl=rtl)
            ww = _text_w(dr, disp, font)
            items.append((idx, str(wd["text"]), disp, ww))
        one_w = sum(x[3] for x in items) + sp_w * max(0, len(items) - 1)
        if one_w <= max_text_w:
            best = (fs, font, sp_w, [items])
            break
        if len(items) >= 2:
            split_at = len(items) // 2
            l1, l2 = items[:split_at], items[split_at:]
            w1 = sum(x[3] for x in l1) + sp_w * max(0, len(l1) - 1)
            w2 = sum(x[3] for x in l2) + sp_w * max(0, len(l2) - 1)
            # try balanced split closest to equal width
            best_pair, best_max = (l1, l2), max(w1, w2)
            for s in range(1, len(items)):
                a, b = items[:s], items[s:]
                wa = sum(x[3] for x in a) + sp_w * max(0, len(a) - 1)
                wb = sum(x[3] for x in b) + sp_w * max(0, len(b) - 1)
                if max(wa, wb) < best_max:
                    best_max = max(wa, wb)
                    best_pair = (a, b)
            if best_max <= max_text_w:
                best = (fs, font, sp_w, [best_pair[0], best_pair[1]])
                break
        best = (fs, font, sp_w, [items])
    return best


def _render_chunk_frames(chunk, size, strip_h, accent_rgb, rtl, is_short, out_dir, prefix):
    w, _h = size
    active_rgb = _bright_accent(accent_rgb)
    pad_x = 30 if is_short else 34
    pad_y = 18 if is_short else 16
    max_box_w = int(w * (0.88 if is_short else 0.82))
    max_box_w = min(max_box_w, 1560)
    probe = Image.new("RGBA", (w, strip_h), (0, 0, 0, 0))
    pdr = ImageDraw.Draw(probe)
    fs, font, sp_w, lines = _layout_chunk(pdr, chunk, max_box_w - pad_x * 2, is_short, rtl)
    sample = "آجگپyqAg" if rtl else "Agqy"
    sbb = pdr.textbbox((0, 0), sample, font=font)
    line_ink_h = max(int(fs * 1.15), sbb[3] - sbb[1])
    line_gap = int(fs * 0.28)
    line_widths = [sum(x[3] for x in ln) + sp_w * max(0, len(ln) - 1) for ln in lines]
    content_w = max(line_widths) if line_widths else 0.0
    content_h = line_ink_h * len(lines) + line_gap * max(0, len(lines) - 1)
    box_w = min(w - 32, int(round(content_w + pad_x * 2)))
    box_h = min(strip_h - 12, int(round(content_h + pad_y * 2)))
    bx = (w - box_w) // 2
    by = (strip_h - box_h) // 2

    base_img = Image.new("RGBA", (w, strip_h), (0, 0, 0, 0))
    bdr = ImageDraw.Draw(base_img)
    # Cipher & Signal style dark navy capsule with subtle cyan rim
    bdr.rounded_rectangle(
        [bx, by, bx + box_w, by + box_h],
        radius=16,
        fill=(4, 9, 20, 224),
        outline=(56, 189, 248, 95),
        width=2,
    )

    out_paths = []
    for active_idx in range(len(chunk)):
        img = base_img.copy()
        dr = ImageDraw.Draw(img)
        cur_y = by + pad_y - sbb[1]
        for ln, lw in zip(lines, line_widths):
            vis_ln = _visual_order_rtl(ln) if rtl else ln
            cx = (w - lw) / 2.0
            for orig_idx, _orig_txt, disp, ww in vis_ln:
                if orig_idx == active_idx:
                    fill_col = active_rgb + (255,)
                else:
                    fill_col = (248, 250, 252, 255)
                dr.text((cx + 2, cur_y + 2), disp, font=font, fill=(0, 0, 0, 215))
                dr.text((cx, cur_y), disp, font=font, fill=fill_col)
                cx += ww + sp_w
            cur_y += line_ink_h + line_gap
        p = out_dir / f"{prefix}_w{active_idx:02d}.png"
        img.save(p)
        out_paths.append(p)
    return out_paths


def _concat_line(path):
    s = Path(path).resolve().as_posix().replace("'", "'\\''")
    return f"file '{s}'"


def mux_with_karaoke(
    merged_mp4,
    audio_path,
    scenes,
    durations,
    scene_words,
    work_dir,
    final_mp4,
    size,
    accent_rgb,
    rtl=False,
    is_short=True,
):
    w, h = size
    strip_h = 320 if is_short else 220
    center_y = int(h * (0.74 if is_short else 0.78))
    strip_y = max(0, min(h - strip_h, center_y - strip_h // 2))
    sub_dir = Path(work_dir) / "karaoke_subs"
    sub_dir.mkdir(parents=True, exist_ok=True)

    blank_png = sub_dir / "blank.png"
    Image.new("RGBA", (w, strip_h), (0, 0, 0, 0)).save(blank_png)

    chunk_sz = 4 if is_short else 6
    events = []
    scene_start = 0.0
    for i, sc in enumerate(scenes):
        dur = float(durations[i]) if i < len(durations) else 4.0
        raw_w = scene_words[i] if (scene_words and i < len(scene_words) and scene_words[i]) else None
        if raw_w:
            words = [
                {
                    "text": str(x["text"]),
                    "start": scene_start + max(0.0, float(x["start"])),
                    "end": scene_start + max(float(x["start"]) + 0.05, float(x["end"])),
                }
                for x in raw_w
                if str(x.get("text", "")).strip()
            ]
        else:
            txt = str(sc.get("narration") or sc.get("on_screen_text") or "")
            fw = _fallback_words(txt, dur, rtl=rtl)
            words = [
                {"text": x["text"], "start": scene_start + x["start"], "end": scene_start + x["end"]}
                for x in fw
            ]

        scene_end = scene_start + dur
        chunks = _chunk_words(words, chunk_sz=chunk_sz, rtl=rtl)
        for ci, ch in enumerate(chunks):
            frame_paths = _render_chunk_frames(
                ch, size, strip_h, accent_rgb, rtl, is_short, sub_dir, f"s{i:02d}_c{ci:02d}"
            )
            next_chunk_start = chunks[ci + 1][0]["start"] if (ci + 1 < len(chunks)) else (scene_end + 0.14)
            for wi, wd in enumerate(ch):
                ev_st = wd["start"]
                if wi + 1 < len(ch):
                    nxt_st = ch[wi + 1]["start"]
                    if nxt_st - wd["end"] > 0.48:
                        ev_en = wd["end"] + 0.12
                    else:
                        ev_en = nxt_st
                else:
                    gap_to_next = next_chunk_start - wd["end"]
                    ev_en = next_chunk_start if (0 <= gap_to_next <= 0.25) else min(next_chunk_start, wd["end"] + 0.14)
                ev_en = max(ev_st + 0.04, ev_en)
                events.append((ev_st, ev_en, frame_paths[wi]))
        scene_start = scene_end

    events.sort(key=lambda x: x[0])
    total_video_dur = scene_start + 0.65
    lines = ["ffconcat version 1.0"]
    cur_t = 0.0
    for ev_st, ev_en, png_p in events:
        if ev_st > cur_t + 0.034:
            lines.append(_concat_line(blank_png))
            lines.append(f"duration {ev_st - cur_t:.3f}")
            cur_t = ev_st
        st = max(cur_t, ev_st)
        if ev_en <= st + 0.034:
            continue
        d = ev_en - st
        lines.append(_concat_line(png_p))
        lines.append(f"duration {d:.3f}")
        cur_t = st + d

    if total_video_dur > cur_t + 0.034:
        lines.append(_concat_line(blank_png))
        lines.append(f"duration {total_video_dur - cur_t:.3f}")
    lines.append(_concat_line(blank_png))

    concat_txt = sub_dir / "subs_concat.txt"
    concat_txt.write_text("\n".join(lines) + "\n", encoding="utf-8")

    cmd = [
        "ffmpeg", "-y",
        "-i", str(merged_mp4),
        "-f", "concat", "-safe", "0", "-i", str(concat_txt),
        "-i", str(audio_path),
        "-filter_complex",
        f"[1:v]fps=30,format=rgba[sub];[0:v][sub]overlay=0:{strip_y}:eof_action=pass,format=yuv420p[v]",
        "-map", "[v]", "-map", "2:a:0",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
        "-c:a", "copy", "-movflags", "+faststart",
        str(final_mp4),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print(f"[KARAOKE SUBS] rendered {len(events)} word frames ({'RTL' if rtl else 'LTR'})")
