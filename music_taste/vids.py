#!/usr/bin/env python3
"""🎵 곡마다 '이 노래로 쓰인 대표 영상' 3개(vids) 붙이기 · 비용 0 · 새 호출 0.

⛔ yt-dlp `ytsearch`(= YouTube /results · robots 금지 경로)는 쓰지 않아요(총괄 바로잡기 12/8).
(이 파일 vids.py 만 해당 · 새 곡의 YouTube 영상 찾기는 따로 yt_video.py 가 하고, 12/22부터 모든 유튜브 요청이 ops_check/yt_gate.py 문지기를 거쳐요.)
이미 모은 자료에서만 찾아요(맥 안 · 읽기만):
 1) 계정 추적 `account_tracker/data/tracker.db` — tt_videos(music_title · music_artist · 조회수는 tt_video_daily 최댓값)
    · videos(YouTube 제목 · 태그에 곡 이름 + 가수 · 조회수는 video_daily 최댓값)
 2) 대시보드 저장소 `data/trends.db` — TikTok 인기 영상 줄의 `extra.music`
 3) 키워드 `data/market/music_charts.json` — 같은 곡 차트 줄의 원본 영상(url · n · 공식이라 최대 1개)
고르는 법: 그 곡을 '쓴' 영상 먼저 · 공식(차트 원본 · Topic · VEVO)은 최대 1 · 위 3개는 조회수 높은 순 · views 는 숫자.
그림: TikTok 은 키워드 그림 색인(`thumbs_index.json` → `data/market/thumbs/…` = thumb_local) 또는 계정 추적 표지 사본을
      줄여서(sips · 긴 변 200px) 글 안에 담음(thumb = data:image/jpeg) · YouTube 는 i.ytimg 주소(thumb). 못 찾으면 vids = [].

python3 -B music_taste/vids.py     # out/recs.json 곡 전부 되짚기
"""
import base64
import json
import re
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import recommend as R  # noqa: E402

TRACKER = R.ROOT / "account_tracker" / "data" / "tracker.db"
TT_THUMBS = R.ROOT / "account_tracker" / "data"
ORIGINAL = re.compile(r"original sound|오리지널 사운드|원본 오디오|original audio|som original|sonido original|оригін|оригинальн|"
                      r"âm thanh gốc|suara asli|son original|suono originale|オリジナル楽曲|原声", re.I)
OFFICIAL = re.compile(r"official|music\s*video|\bm/?v\b|lyrics?|가사|뮤직\s*비디오|visualizer|公式|歌詞|-\s*topic$|vevo", re.I)


def _ro(db):
    return sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=10)


def song_match(title, artist, mt, ma):
    """곡 이름이 같고(낱말 80% 이상 겹침 또는 정규화가 같음) 가수도 맞을 때만."""
    if not mt or ORIGINAL.search(mt):
        return False
    a, b = R.toks(title), R.toks(mt)
    if not a or not b:
        return False
    same_t = R.norm(title) == R.norm(mt) or (len(a & b) / len(a) >= 0.8 and len(a & b) / len(b) >= 0.6)
    if not same_t:
        return False
    return not artist or not ma or R.art_match(ma, {R.norm(artist)}) or R.art_match(artist, {R.norm(ma)})


def load_pool():
    """곡 정보가 붙은 영상 전부(한 번만 읽음)."""
    vids = []
    if TRACKER.exists():
        try:
            c = _ro(TRACKER)
            for vid, url, ttl, mt, ma, tf, views in c.execute(
                    "select v.video_id, v.url, v.title, v.music_title, v.music_artist, v.thumb_file, max(d.views) "
                    "from tt_videos v join tt_video_daily d using(video_id) where v.music_title is not null "
                    "and coalesce(v.music_original,0)=0 group by v.video_id"):
                vids.append({"platform": "tiktok", "id": vid, "url": url or f"https://www.tiktok.com/video/{vid}", "title": ttl or "",
                             "mt": mt, "ma": ma or "", "views": views, "thumb_file": tf, "src": "계정 추적"})
            for vid, ttl, tags, views, short in c.execute(
                    "select v.video_id, v.title, v.tags, max(d.views), v.is_short from videos v join video_daily d using(video_id) "
                    "group by v.video_id"):
                vids.append({"platform": "youtube", "id": vid, "title": ttl or "", "tags": tags or "", "views": views,
                             "url": f"https://www.youtube.com/{'shorts/' if short else 'watch?v='}{vid}", "src": "계정 추적",
                             "thumb": f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"})
            c.close()
        except sqlite3.Error as e:
            R.log(f"대표 영상: 계정 추적 DB 읽기 실패 {type(e).__name__}")
    repo = R.repo_dir()
    tidx = (R.jload(repo / "data" / "market" / "thumbs_index.json", {}).get("items") or {})
    db = repo / "data" / "trends.db"
    if db.exists():
        try:
            c = _ro(db)
            seen = {}
            for eid, url, ttl, extra in c.execute("select external_id, url, title, extra from items where platform='tiktok' and kind='video'"):
                try:
                    ex = json.loads(extra or "{}")
                except ValueError:
                    continue
                m = ex.get("music") or ""
                if not m or ORIGINAL.search(m) or not isinstance(ex.get("views"), int):
                    continue
                parts = re.split(r"\s+-\s+", m, maxsplit=1)
                if eid in seen and seen[eid]["views"] >= ex["views"]:
                    continue
                seen[eid] = {"platform": "tiktok", "id": eid, "url": url, "title": ttl or "", "mt": parts[0], "ma": parts[1] if len(parts) > 1 else "",
                             "views": ex["views"], "thumb_local": (tidx.get((url or "").split("?")[0]) or {}).get("img"), "src": "대시보드"}
            vids += list(seen.values())
            c.close()
        except sqlite3.Error as e:
            R.log(f"대표 영상: trends.db 읽기 실패 {type(e).__name__}")
    return vids


def chart_video(item, charts):
    best = None
    for r in charts.get(item["id"], []):
        u = r.get("url") or ""
        n = r.get("n") if isinstance(r.get("n"), int) else r.get("views") if isinstance(r.get("views"), int) else None
        if "youtube.com" in u and n and (not best or n > best["views"]):
            vid = re.search(r"v=([\w-]{11})", u)
            best = {"platform": "youtube", "url": u, "title": f"{item['title']} — {item['artist']}", "views": n, "official": True,
                    "thumb": f"https://i.ytimg.com/vi/{vid.group(1)}/hqdefault.jpg" if vid else None, "thumb_local": r.get("cover_local"),
                    "src": "차트 원본"}
    return best


def embed_thumb(tf):
    """계정 추적 TikTok 표지 사본을 긴 변 200px 로 줄여 글 안에 담기(4KB 미만 원본은 버림)."""
    if not tf:
        return None
    p = TT_THUMBS / tf if not tf.startswith("/") else Path(tf)
    if not p.exists():
        p = TT_THUMBS / "thumbs" / tf
    if not p.exists() or p.stat().st_size < 4096:
        return None
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "t.jpg"
        r = subprocess.run(["/usr/bin/sips", "-Z", "200", "-s", "format", "jpeg", "-s", "formatOptions", "60", str(p), "--out", str(out)],
                           capture_output=True)
        if r.returncode or not out.exists():
            return None
        b = out.read_bytes()
    return "data:image/jpeg;base64," + base64.b64encode(b).decode() if 1500 < len(b) < 40000 else None


def find(item, pool, charts):
    rows = []
    for r in charts.get(item["id"], []):  # 키워드가 이미 찾은 '같은 곡을 쓴 영상'(music_charts vids) 먼저
        for v in r.get("vids") or []:
            if v.get("url") and isinstance(v.get("views"), int) and all(v["url"] != x["url"] for x in rows):
                rows.append({"platform": v.get("platform") or "youtube", "url": v["url"], "title": v.get("title") or "",
                             "views": v["views"], "thumb_local": v.get("thumb_local"), "thumb": v.get("thumb"), "src": "키워드 music_charts"})
    for v in pool:
        if v["platform"] == "youtube":
            hay = f"{v['title']} {v.get('tags', '')}"
            if not (R.toks(item["title"]) and len(R.toks(item["title"]) & R.toks(v["title"])) / len(R.toks(item["title"])) >= 0.8
                    and R.toks(item["artist"]) & R.toks(hay)):
                continue
        elif not song_match(item["title"], item["artist"], v.get("mt"), v.get("ma")):
            continue
        rows.append(v)
    used = [v for v in rows if not OFFICIAL.search(v["title"])]
    off = [v for v in rows if OFFICIAL.search(v["title"])]
    top = sorted(used, key=lambda v: -(v["views"] or 0))[:3]
    if len(top) < 3:
        cv = chart_video(item, charts)
        cand = ([cv] if cv else []) + off
        if cand:
            top.append(max(cand, key=lambda v: v["views"] or 0))
    seen, out = set(), []
    for v in sorted(top, key=lambda v: -(v["views"] or 0)):
        if v["url"] in seen:
            continue
        seen.add(v["url"])
        thumb = v.get("thumb") or (embed_thumb(v.get("thumb_file")) if v["platform"] == "tiktok" and not v.get("thumb_local") else None)
        out.append({"url": v["url"], "title": (v.get("title") or "")[:120], "views": int(v["views"] or 0), "platform": v["platform"],
                    "thumb_local": v.get("thumb_local"), "thumb": thumb, "official": bool(v.get("official")) or bool(OFFICIAL.search(v["title"])),
                    "src": v["src"],
                    "video_id": (re.search(r"[?&]v=([\w-]{11})", v["url"]) or [None, None])[1] if v["platform"] == "youtube" else None})
    return out[:3]


def attach(items, max_new=None):
    pool = load_pool()
    mc = R.jload(R.repo_dir() / "data" / "market" / "music_charts.json", {})
    charts = {}
    for ch in mc.get("charts") or []:
        for r in ch.get("rows") or []:
            if r.get("id"):
                charts.setdefault(r["id"], []).append(r)
    for x in items:
        x["vids"] = find(x, pool, charts)
    n = sum(1 for x in items if x["vids"])
    R.log(f"대표 영상: 곡 {n}/{len(items)}에 붙음 · 영상 {sum(len(x['vids']) for x in items)}개 · 3개 다 찬 곡 "
          f"{sum(1 for x in items if len(x['vids']) >= 3)}(자료 영상 {len(pool)}개에서 · 새 호출 0)")
    return items


def main():
    data = R.jload(R.OUT, {})
    if not data.get("items"):
        print("recs.json 이 없어요.")
        return 1
    attach(data["items"])
    R.jsave(R.OUT, data)
    return 0


if __name__ == "__main__":
    sys.exit(main())
