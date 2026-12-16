import os, re, subprocess

def inspect_audio(audio_path: str, text: str = '', min_sec: float = 0.5):
    if not os.path.exists(audio_path) or os.path.getsize(audio_path) < 1500:
        return False, 'audio file missing or too small'
    dur = 0.0
    try:
        r = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'default=noprint_wrappers=1:nokey=1', audio_path], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=15)
        dur = float((r.stdout or '0').strip() or 0)
    except Exception as e:
        return False, f'ffprobe failed: {e}'
    if dur < min_sec:
        return False, f'audio too short ({dur:.2f}s)'
    words = len((text or '').split())
    if words >= 10 and dur < words / 4.8:
        return False, f'audio truncated ({dur:.1f}s for {words} words)'
    try:
        v = subprocess.run(['ffmpeg', '-i', audio_path, '-af', 'volumedetect', '-f', 'null', '-'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=20)
        m = re.search(r'mean_volume:\s*(-?\d+(?:\.\d+)?)\s*dB', v.stderr or '')
        if m and float(m.group(1)) < -45.0:
            return False, f'silent audio ({m.group(1)} dB)'
    except Exception:
        pass
    return True, f'ok ({dur:.1f}s)'
