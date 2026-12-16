import asyncio, json, subprocess
from pathlib import Path
import edge_tts

BASE_DIR = Path(__file__).resolve().parent
MIND_FILE = BASE_DIR / "memory" / "mind.json"
VOICES = ["en-US-AvaNeural", "en-US-EmmaNeural", "en-GB-SoniaNeural", "en-US-AriaNeural"]

def norm_rate(r):
    try:
        v = max(-12, min(18, int(str(r or "+4%").strip().replace("%", ""))))
        return f"{v:+d}%"
    except Exception:
        return "+4%"

def norm_pitch(p):
    try:
        v = max(-5, min(5, int(str(p or "+0Hz").strip().lower().replace("hz", ""))))
        return f"{v:+d}Hz"
    except Exception:
        return "+0Hz"

def resolve_voice(plan=None):
    plan = plan or {}
    req_v = str(plan.get("voice_name", "")).strip()
    if req_v in VOICES:
        return req_v
    if MIND_FILE.exists():
        d = json.loads(MIND_FILE.read_text(encoding="utf-8"))
        sig = str(d.get("signature_voice", "")).strip()
        if sig in VOICES:
            return sig
    return VOICES[0]

def get_duration(media_path):
    cmd = ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(media_path)]
    out = subprocess.check_output(cmd, text=True).strip()
    return max(0.4, float(out))

async def _synth_all(scenes, voice, rate, pitch, work_dir):
    files = []
    for i, sc in enumerate(scenes):
        text = str(sc.get("narration", "")).strip() or "Listen closely, humans."
        out_mp3 = work_dir / f"scene_{i}.mp3"
        for att in range(3):
            try:
                comm = edge_tts.Communicate(text, voice=voice, rate=rate, pitch=pitch)
                await comm.save(str(out_mp3))
                from qa_team.audio_qa import inspect_audio
                _aok, _areason = inspect_audio(str(out_mp3), text, min_sec=0.4)
                if not _aok:
                    raise RuntimeError("Audio QA rejected: " + _areason)
                break
            except Exception:
                if att == 2: raise
                await asyncio.sleep(2 * (att + 1))
        files.append(out_mp3)
    return files

def build_master_audio(scenes, work_dir, plan=None):
    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    plan = plan or {}
    voice = resolve_voice(plan)
    rate = norm_rate(plan.get("voice_rate", "+0%"))
    pitch = norm_pitch(plan.get("voice_pitch", "+0Hz"))
    mp3_files = asyncio.run(_synth_all(scenes, voice, rate, pitch, work_dir))
    durations = [get_duration(f) for f in mp3_files]
    concat_txt = work_dir / "audio_concat.txt"
    concat_txt.write_text(chr(10).join(f"file {chr(39)}{f.resolve().as_posix()}{chr(39)}" for f in mp3_files), encoding="utf-8")
    voice_raw = work_dir / "voice_raw.wav"
    subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-ar", "48000", "-ac", "2", str(voice_raw)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    total_dur = get_duration(voice_raw)
    bed_wav = work_dir / "ambient_bed.wav"
    fade_out = max(0.1, total_dur - 1.5)
    bed_fc = f"[0:a][1:a]amix=inputs=2,lowpass=f=320,volume=0.04,afade=t=in:st=0:d=1.2,afade=t=out:st={fade_out:.2f}:d=1.4[bed]"
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"sine=f=110:d={total_dur:.2f}", "-f", "lavfi", "-i", f"sine=f=165:d={total_dur:.2f}", "-filter_complex", bed_fc, "-map", "[bed]", "-ar", "48000", "-ac", "2", str(bed_wav)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    master_out = work_dir / "master_audio.m4a"
    fc = "[0:a]asplit=2[v1][v2];[1:a][v2]sidechaincompress=threshold=0.02:ratio=6:attack=20:release=250[ducked];[v1][ducked]amix=inputs=2:duration=first,loudnorm=I=-14:TP=-1.5:LRA=11[out]"
    subprocess.run(["ffmpeg", "-y", "-i", str(voice_raw), "-i", str(bed_wav), "-filter_complex", fc, "-map", "[out]", "-c:a", "aac", "-b:a", "192k", str(master_out)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return {"voice": voice, "rate": rate, "pitch": pitch, "durations": durations, "total_duration": total_dur, "master_audio": master_out}
