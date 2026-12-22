#!/usr/bin/env python3
"""🎵 영상 없는 곡의 YouTube 공식 영상 찾기(12/15 사용자 요청 · 총괄 전달 · 비용 0 · YouTube API 0).
yt-dlp 'ytsearch5:' 로 곡마다 후보를 받아 → 공식 뮤직비디오 > 가사 영상 > 'Topic' 음원 영상 > 그 밖에 맞는 영상 순으로 고르고
oEmbed 로 퍼가기가 되는지 확인(안 되면 다음 후보). 결과: history/music_yt_pick.json {곡 id: {url, title, channel, kind, views, views_at}}
music_charts.finish() 가 이 결과를 vids 맨 앞에 넣고 조회수 칸을 채워요.
- 인터넷 배려(12/15 밤 끊김 조사): 요청 사이 5~8초 · 10곡씩 · 연달아 실패하면 5분 쉼 · 08:40~09:15 에는 안 돎 · 곡마다 저장.
python3 -B music_yt_pick.py [--limit N]
"""
import argparse
import json
import random
import re
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import music_mood  # noqa: E402

PICK = HERE / "history" / "music_yt_pick.json"
MARKET = Path.home() / "trend-explain-repo" / "data" / "market"
YTDLP = "/opt/homebrew/bin/yt-dlp"
RETRY_DAYS = 7
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/131.0"


def jload(p, d):
    try:
        return json.loads(Path(p).read_text())
    except Exception:  # noqa: BLE001
        return d


def is_yt(u):
    return bool(u) and ("youtube.com" in u or "youtu.be" in u)


def targets():
    """영상 주소(url · vids)가 없는 곡(위 순위 · 여러 곳에서 뜬 곡 먼저). 같은 id 는 한 번."""
    d = jload(MARKET / "music_charts.json", {})
    best = {}
    for c in d.get("charts") or []:
        for r in c.get("rows") or []:
            i = r.get("id")
            if not i:
                continue
            has = is_yt(r.get("url")) or any(is_yt(v.get("url")) for v in r.get("vids") or [])
            b = best.setdefault(i, {"id": i, "title": r.get("title") or "", "artist": r.get("artist") or "", "has": False,
                                    "hits": 0, "rank": 999})
            b["has"] = b["has"] or has
            b["hits"] = max(b["hits"], r.get("hits") or 1)
            b["rank"] = min(b["rank"], r.get("rank") or 999)
    todo = [b for b in best.values() if not b["has"]]
    todo.sort(key=lambda b: (-b["hits"], b["rank"]))
    return todo


def quiet_now():
    t = datetime.now().strftime("%H:%M")
    return "08:40" <= t < "09:15"


def search(title, artist):
    q = f"ytsearch5:{artist} {title} official video".strip()
    r = subprocess.run([YTDLP, "--flat-playlist", "--no-warnings", "-J", q], capture_output=True, text=True, timeout=90)
    if r.returncode and not r.stdout.strip():
        raise RuntimeError("yt-dlp " + (r.stderr or "")[-80:])
    return json.loads(r.stdout or "{}").get("entries") or []


def kind_of(e, title, artist):
    """후보를 맞춰 보고 등급(낮을수록 좋음 · 안 맞으면 None)."""
    vt, ch = music_mood.norm(e.get("title") or ""), music_mood.norm(e.get("channel") or e.get("uploader") or "")
    t = music_mood.norm(re.sub(r"\(feat.*$|\[.*?\]", "", title))
    aw = [w for w in music_mood.norm(artist).split() if len(w) >= 3][:3]
    if not t or t not in vt:
        return None
    if aw and not any(w in vt or w in ch for w in aw):
        return None
    dur = e.get("duration") or 0
    if dur and not 60 <= dur <= 900:
        return None
    raw = (e.get("title") or "").lower()
    topic = (e.get("channel") or e.get("uploader") or "").endswith("- Topic")
    if "lyric" in raw or "가사" in raw or "歌詞" in raw:
        return 1
    if topic:
        return 2
    if "official" in raw and any(k in raw for k in ("video", "mv", "m/v", "music video", "뮤직비디오")):
        return 0
    if (aw and any(w in ch for w in aw)) or "vevo" in ch:
        return 0
    return 3


def embeddable(vid):
    try:
        req = urllib.request.Request(f"https://www.youtube.com/oembed?url=https://www.youtube.com/watch?v={vid}&format=json",
                                     headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status == 200
    except Exception:  # noqa: BLE001
        return False


def pick_one(title, artist):
    ents = search(title, artist)
    cands = []
    for e in ents:
        k = kind_of(e, title, artist)
        if k is not None and e.get("id"):
            cands.append((k, -(e.get("view_count") or 0), e))
    for k, _, e in sorted(cands, key=lambda x: (x[0], x[1])):
        time.sleep(1)
        if embeddable(e["id"]):
            return {"url": f"https://www.youtube.com/watch?v={e['id']}", "title": e.get("title"),
                    "channel": e.get("channel") or e.get("uploader"), "kind": ("official_mv", "lyric", "topic", "match")[k],
                    "views": e.get("view_count"), "views_at": datetime.now().astimezone().isoformat(timespec="minutes")}
    return None


LOCK = HERE.parent / "market_ext" / ".ytsearch.lock"  # 음악 팀과 yt-dlp 검색이 겹치지 않게(12/15 총괄 · 2시간 넘은 잠금은 무시)


def lock_wait():
    t0 = time.time()
    while LOCK.exists() and time.time() - LOCK.stat().st_mtime < 7200:
        if time.time() - t0 > 3600:
            return False
        time.sleep(30)
    LOCK.write_text(f"keyword {datetime.now():%m-%d %H:%M}")
    return True


def recs_vids():
    """음악 팀이 이미 찾은 추천 곡 영상(읽기만 · recs.json vids[0] 가 YouTube 인 곡)."""
    out = {}
    for it in (jload(HERE.parent / "music_taste" / "out" / "recs.json", {}).get("items") or []):
        for v in it.get("vids") or []:
            if is_yt(v.get("url")):
                out[it["id"]] = {"url": v["url"], "title": v.get("title"), "channel": v.get("account"), "kind": "team_recs",
                                 "views": v.get("views"), "views_at": None}
                break
    return out


def run(limit=400):
    cache = jload(PICK, {})
    for i, v in recs_vids().items():  # 이미 찾은 곡은 다시 안 찾음
        if not (cache.get(i) or {}).get("url"):
            cache[i] = dict(v, tried=datetime.now().isoformat(timespec="seconds"))
    PICK.write_text(json.dumps(cache, ensure_ascii=False))
    if not lock_wait():
        print("잠금이 오래 안 풀려 이번엔 건너뜀")
        return 0
    try:
        return _run(cache, limit)
    finally:
        LOCK.unlink(missing_ok=True)


def _run(cache, limit):
    now = datetime.now()
    fresh = (now - timedelta(days=RETRY_DAYS)).isoformat()
    todo = [b for b in targets() if not (cache.get(b["id"]) and (cache[b["id"]].get("url") or cache[b["id"]].get("tried", "") > fresh))][:limit]
    print(f"대상 {len(todo)}곡", flush=True)
    fails = made = 0
    for n, b in enumerate(todo, 1):
        if quiet_now():
            print("08:40~09:15 · 쉬어요", flush=True)
            break
        try:
            got = pick_one(b["title"], b["artist"])
            fails = 0
        except Exception as ex:  # noqa: BLE001
            fails += 1
            print(f"실패 {type(ex).__name__}", flush=True)
            if fails >= 3:
                print("연달아 끊김 · 5분 쉼", flush=True)
                time.sleep(300)
                fails = 0
            continue
        cache[b["id"]] = dict(got, tried=now.isoformat(timespec="seconds")) if got else {"tried": now.isoformat(timespec="seconds"), "title": b["title"]}
        made += bool(got)
        PICK.write_text(json.dumps(cache, ensure_ascii=False))
        time.sleep(random.uniform(5, 8))
        if n % 10 == 0:
            print(f"{n}/{len(todo)} · 찾음 {made}", flush=True)
            time.sleep(4)
    print(f"끝 · 찾음 {made}/{len(todo)}", flush=True)
    return made


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=400)
    run(ap.parse_args().limit)
