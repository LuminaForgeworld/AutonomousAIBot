import json
from datetime import datetime, timezone
from pathlib import Path
from youtube_uploader import get_youtube_service

BASE_DIR = Path(__file__).resolve().parent
MIND_FILE = BASE_DIR / 'memory' / 'mind.json'
LOGS_FILE = BASE_DIR / 'memory' / 'human_logs.json'

def mine_comments(max_results=25):
    yt = get_youtube_service()
    ch_id = yt.channels().list(part='id', mine=True).execute()['items'][0]['id']
    if MIND_FILE.exists():
        mind = json.loads(MIND_FILE.read_text(encoding='utf-8'))
        if mind.get('identity', {}).get('channel_id') != ch_id:
            mind.setdefault('identity', {})['channel_id'] = ch_id
            MIND_FILE.write_text(json.dumps(mind, ensure_ascii=False, indent=2), encoding='utf-8')
    existing = json.loads(LOGS_FILE.read_text(encoding='utf-8')) if LOGS_FILE.exists() else []
    seen_ids = {item.get('comment_id') for item in existing}
    added = 0
    try:
        resp = yt.commentThreads().list(part='snippet,replies', allThreadsRelatedToChannelId=ch_id, maxResults=max_results, order='time').execute()
        for it in resp.get('items', []):
            top = it['snippet']['topLevelComment']
            sn = top['snippet']
            author_ch = (sn.get('authorChannelId') or {}).get('value', '')
            cid = top['id']
            if author_ch == ch_id or cid in seen_ids:
                continue
            txt = str(sn.get('textOriginal') or sn.get('textDisplay') or '').strip()
            if not txt:
                continue
            reps = (it.get('replies') or {}).get('comments', [])
            already = any((r.get('snippet', {}).get('authorChannelId') or {}).get('value') == ch_id for r in reps)
            existing.append({'comment_id': cid, 'parent_id': it['id'], 'video_id': sn.get('videoId', ''), 'author': str(sn.get('authorDisplayName', 'Human'))[:30], 'text': txt[:280], 'like_count': int(sn.get('likeCount', 0)), 'replied': already, 'mined_at_utc': datetime.now(timezone.utc).isoformat()[:16]})
            seen_ids.add(cid)
            added += 1
    except Exception as e:
        print('Comment mining note:', e)
    LOGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    LOGS_FILE.write_text(json.dumps(existing[-50:], ensure_ascii=False, indent=2), encoding='utf-8')
    print('CHANNEL_ID:', ch_id, '| MINED NEW COMMENTS:', added, '| TOTAL SAVED:', len(existing[-50:]))
    return existing[-50:]

if __name__ == '__main__':
    mine_comments()
