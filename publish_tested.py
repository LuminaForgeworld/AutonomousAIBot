import json, sys
from pathlib import Path
from youtube_uploader import upload_video

art_dir = Path(sys.argv[1] if len(sys.argv) > 1 else 'downloaded_artifact')
vids = list(art_dir.rglob('*.mp4'))
plans = list(art_dir.rglob('*.json'))
thumbs = list(art_dir.rglob('*.jpg')) + list(art_dir.rglob('*.png'))
if not vids or not plans:
    raise SystemExit(f'Missing video or plan in {art_dir}: {list(art_dir.rglob("*"))}')
plan = json.loads(plans[0].read_text(encoding='utf-8'))
thumb = str(thumbs[0]) if thumbs else None
vid = upload_video(str(vids[0]), thumb, plan)
print('PUBLISHED SUCCESSFULLY:', vid)
