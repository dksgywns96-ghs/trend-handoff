"""취향 영상의 음원 → data/taste_audio.json (2026-12-08 · 총괄 · 사용자 '우리 웹사이트가 추구한 영상이 핵심' · 비용 0)

- ★★ 이상(stars ≥ 2) TikTok 영상(우리 팀 영상 제외)의 음원을 모아 곡마다 몇 개 영상에 쓰였는지 세요.
  음원은 TikTok 수집(yt-dlp 목록) 결과의 track · artists · album(tt_videos.music_* · 추가 호출 0).
- 우리 팀 영상에 쓰인 곡은 `our_style: true` 로 따로 표시(팀 영상 자체는 세지 않음).
- '오리지널 사운드'(만든 사람 목소리 · 자체 음원)는 items 에 넣지 않고 `original` 에 숫자만.
- Instagram 은 Graph API 에 음원 칸이 없어 지금은 건너뜀.
- 맥 안에만 둬요(팀 영상 음원 표시가 있어 평문 밖 X) → 음악 팀 music_taste 가 씨앗으로 읽음. 형식 music_taste/자료형식_music.md 와 같은 곡 칸(title · artist).
"""
import json
import tiktok
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "data" / "taste_audio.json"
KST = timezone(timedelta(hours=9))
MIN_STARS = 2


def _rows(out):
    """보고서의 TikTok 영상 줄 전부(채널 영상 · 이번 달 TOP · 넓게 모은 것 · 추천) → [(id, stars, own, url)]"""
    for c in out.get("channels") or []:
        if c.get("platform") != "tiktok":
            continue
        for v in c.get("videos") or []:
            yield str(v.get("id") or ""), v.get("stars"), bool(c.get("own")), v.get("url")
    for key in ("monthly", "wide"):
        for items in (((out.get(key) or {}).get("data") or {}).get("tiktok") or {}).values():
            for v in items or []:
                yield str(v.get("id") or ""), v.get("stars"), bool(v.get("own")), v.get("url")
    for v in ((out.get("recs") or {}).get("tiktok") or []):
        yield str(v.get("id") or ""), v.get("stars"), bool(v.get("own")), v.get("url")


def build(conn, out):
    best, own_ids = {}, set()
    for vid, st, own, url in _rows(out):
        if not vid:
            continue
        if own:
            own_ids.add(vid)
            continue
        if isinstance(st, (int, float)) and st >= MIN_STARS and st > best.get(vid, (0, None))[0]:
            best[vid] = (st, url)
    ids = list(best) + list(own_ids)
    mus = {}
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        q = ",".join("?" * len(part))
        for r in conn.execute(f"SELECT video_id, music_title, music_artist, music_album, music_original FROM tt_videos WHERE video_id IN ({q}) AND music_title IS NOT NULL", part):
            t, a, alb, o = r[1:]
            mus[r[0]] = (t, a, alb, 1 if (o or tiktok.ORIGINAL_RE.match(t or "")) else 0)  # 정규식이 넓어져도 옛 줄까지 같이 맞춤
    key = lambda t, a: (t.strip().lower(), (a or "").strip().lower())
    ours = {key(m[0], m[1]) for v, m in mus.items() if v in own_ids and not m[3]}
    songs, original, no_music = {}, {"videos": 0, "songs": 0}, 0
    orig_keys = set()
    for vid, (st, url) in best.items():
        m = mus.get(vid)
        if not m:
            no_music += 1
            continue
        t, a, alb, orig = m
        if orig:
            original["videos"] += 1
            orig_keys.add(key(t, a))
            continue
        k = key(t, a)
        s = songs.setdefault(k, {"title": t, "artist": a, "album": alb, "n_videos": 0, "stars": 0, "_sum": 0.0, "platform": "tiktok",
                                 "our_style": k in ours, "examples": []})
        s["n_videos"] += 1
        s["stars"] = max(s["stars"], st)
        s["_sum"] += st
        if url and len(s["examples"]) < 3:
            s["examples"].append(url)
    original["songs"] = len(orig_keys)
    items = []
    for s in songs.values():
        s["stars_avg"] = round(s.pop("_sum") / s["n_videos"], 2)
        items.append(s)
    items.sort(key=lambda s: (-s["n_videos"], -s["stars_avg"], s["title"]))
    res = {"version": 1, "at": datetime.now(KST).isoformat(timespec="seconds"),
           "rule": f"★{MIN_STARS} 이상 TikTok 영상(우리 팀 제외)의 음원 · 곡마다 쓰인 영상 수 · our_style = 우리 팀 영상에도 쓰인 곡 · "
                   "오리지널 사운드는 items 에서 빼고 original 에 숫자만 · Instagram 은 음원 칸이 없어 건너뜀 · 맥 안에만",
           "counts": {"videos_starred": len(best), "videos_with_music": len(best) - no_music, "videos_no_music_yet": no_music,
                      "songs": len(items), "our_style_songs": sum(1 for s in items if s["our_style"])},
           "original": original, "items": items}
    try:
        OUT.parent.mkdir(exist_ok=True)
        tmp = OUT.with_suffix(".tmp")
        tmp.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(OUT)
    except OSError:
        pass
    return res["counts"]
