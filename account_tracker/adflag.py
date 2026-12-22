"""광고 추정 영상은 처음부터 빼기(2026-12-16 · 사용자 지시 · 총괄 전달)

기준은 한 곳: youtube_monthly/server.py 의 ad_suspect()(조회수 100만 이상 + 좋아요 ÷ 조회수 0.1% 미만 · 뉴스 생방송 · 아동용 예외).
그 파일을 읽기만 해서 같은 함수를 씀(못 읽으면 아래 같은 값 사본 · 기준이 바뀌면 사본도 같이 고침).

- ad_set(conn): 맥 자료(at_videos · 추적 영상 최근 숫자 · TikTok · Instagram 최근 숫자)에서 광고 추정 (platform, id) 모음
  · 우리 팀 영상 · 사용자가 학습 칸 · 좋아요 · 재생목록으로 직접 넣은 영상(video_seed)은 빼지 않음
  · TikTok · Instagram 도 조회수 · 좋아요가 둘 다 있을 때만(12/16 세어 봄: TikTok 7줄 = Netflix · Pixar · PS5 홍보 글 · Instagram 0줄)
- is_ad(platform, row): 화면 줄(views · likes · comments …)만으로 판단(맥 자료에 없는 줄용)
- drop(rows, platform, ads): 목록에서 빼고 남은 것 · 뺀 수
원자료(DB · 파일)는 지우지 않음. 비용 0 · 호출 0.
"""
import importlib.util
import json
import re
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent / "youtube_monthly" / "server.py"

AD_MIN_VIEWS = 1_000_000
AD_RATIO = 0.001
_AD_KID = re.compile(r"kid|nursery|rhyme|baby|toddler|children|cocomelon|키즈|동요|어린이|anak|子ども|こども|童谣|أطفال|niños|infantil", re.I)
_AD_LIVE = re.compile(r"live|en vivo|24/7|البث", re.I)


def _copy(it):  # youtube_monthly/server.py ad_suspect() 사본(그 파일을 못 읽을 때만)
    v, l = it.get("views") or 0, it.get("likes")
    if v < AD_MIN_VIEWS or l is None or l / v >= AD_RATIO:
        return False
    title = it.get("title") or ""
    if str(it.get("cat")) == "25" and (not it.get("duration") or _AD_LIVE.search(title)):
        return False
    if not it.get("comments"):
        text = " ".join([title, it.get("channel") or "", it.get("desc") or "", " ".join(it.get("tags") or [])])
        if _AD_KID.search(text) or l / v >= 0.0002:
            return False
    return True


APPLY = ("youtube", "tiktok")  # 12/16 세어 봄: Instagram 2줄은 일반 크리에이터(광고 아님) → 세기만 · 빼지 않음
COUNT = {}  # 이번 회차에 목록마다 뺀 수(보고서 ad_drop)

_FN = None


def rule():
    global _FN
    if _FN is None:
        try:
            spec = importlib.util.spec_from_file_location("_ym_server_adrule", SRC)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)  # 그 파일은 맨 아래 __main__ 일 때만 서버를 켬(불러오기만 하면 함수 정의뿐)
            _FN = mod.ad_suspect
        except Exception:
            _FN = _copy
    return _FN


def _tags(x):
    if isinstance(x, list):
        return [str(t) for t in x]
    if isinstance(x, str) and x.startswith("["):
        try:
            return [str(t) for t in json.loads(x)]
        except ValueError:
            return []
    return []


def is_ad(platform, r):
    """화면 · 자료 줄 하나(views · likes 필수). 우리 팀(own) 줄은 늘 False."""
    if not r or r.get("own"):
        return False
    v, l = r.get("views"), r.get("likes")
    if not isinstance(v, (int, float)) or not isinstance(l, (int, float)) or v <= 0:
        return False
    if (platform == "youtube" and l == 0) or (platform == "instagram" and l <= 3):  # 좋아요 숨김 = 모름(12/16 · 키워드 ad_filter.check 와 같게)
        return False
    it = {"views": int(v), "likes": int(l), "comments": r.get("comments"), "title": r.get("title") or "",
          "channel": r.get("channel") or r.get("author") or "", "desc": r.get("desc") or "",
          "tags": _tags(r.get("tags")), "cat": r.get("category") if r.get("category") is not None else r.get("cat"),
          "duration": r.get("duration") if r.get("duration") is not None else r.get("duration_s")}
    try:
        return bool(rule()(it))
    except Exception:
        return False


def _has(conn, t):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (t,)).fetchone() is not None


def keep_set(conn):
    """빼지 않는 영상: 사용자가 직접 넣은 것(학습 칸 · 좋아요 · 재생목록 = video_seed)"""
    if not _has(conn, "video_seed"):
        return set()
    return {(p, str(i)) for p, i in conn.execute("SELECT platform, video_id FROM video_seed")}


_CACHE = {}


def ad_set(conn, detail=False):
    """맥 자료에서 광고 추정 (platform, id) 집합(detail=True 면 {키: 줄})"""
    key = id(conn)
    hit = _CACHE.get(key)
    if hit and not detail and time.time() - hit[0] < 600:  # 같은 회차 안에서만 다시 씀(10분)
        return hit[1]
    keep = keep_set(conn)
    own_yt = {r[0] for r in conn.execute("SELECT channel_id FROM channels WHERE own=1")} if _has(conn, "channels") else set()
    own_tt = {r[0].lower() for r in conn.execute("SELECT handle FROM tt_accounts WHERE own=1")} if _has(conn, "tt_accounts") else set()
    own_tt |= {"@ghs_korea"}
    own_ig = {"ghs.contents2026"}
    if _has(conn, "ig_accounts"):
        try:
            own_ig |= {r[0].lower() for r in conn.execute("SELECT handle FROM ig_accounts WHERE own=1")}
        except Exception:
            pass
    rows = {}
    q = (f"views >= {AD_MIN_VIEWS} AND likes IS NOT NULL AND likes * 1.0 / views < {AD_RATIO}")
    for r in conn.execute(f"""SELECT platform, video_id, channel_id, channel, title, duration_s, views, likes, comments, category, tags, own
                             FROM at_videos WHERE {q}"""):
        p, vid, cid, ch, t, d, v, l, c, cat, tg, own = r
        rows[(p, str(vid))] = {"views": v, "likes": l, "comments": c, "title": t, "channel": ch, "duration": d,
                               "category": cat, "tags": tg, "own": bool(own) or cid in own_yt or (ch or "").lower() in own_tt | own_ig}
    # 추적 채널 영상(YouTube) · TikTok · Instagram 최근 숫자(하루 기록의 마지막 줄)
    if _has(conn, "video_daily") and _has(conn, "videos"):
        for vid, v, l, c, cid, t, d, cat, tg, ch in conn.execute(f"""
                SELECT d.video_id, d.views, d.likes, d.comments, v.channel_id, v.title, v.duration_s, v.category, v.tags, ch.title
                FROM video_daily d JOIN (SELECT video_id, MAX(date) m FROM video_daily GROUP BY video_id) x
                  ON x.video_id = d.video_id AND x.m = d.date
                JOIN videos v ON v.video_id = d.video_id LEFT JOIN channels ch ON ch.channel_id = v.channel_id
                WHERE {q.replace('views', 'd.views').replace('likes', 'd.likes')}"""):
            rows[("youtube", str(vid))] = {"views": v, "likes": l, "comments": c, "title": t, "channel": ch, "duration": d,
                                           "category": cat, "tags": tg, "own": cid in own_yt}
    if _has(conn, "tt_video_daily") and _has(conn, "tt_videos"):
        for vid, v, l, c, h, t, d in conn.execute(f"""
                SELECT d.video_id, d.views, d.likes, d.comments, t.handle, t.title, t.duration_s
                FROM tt_video_daily d JOIN (SELECT video_id, MAX(date) m FROM tt_video_daily GROUP BY video_id) x
                  ON x.video_id = d.video_id AND x.m = d.date
                JOIN tt_videos t ON t.video_id = d.video_id
                WHERE {q.replace('views', 'd.views').replace('likes', 'd.likes')}"""):
            rows[("tiktok", str(vid))] = {"views": v, "likes": l, "comments": c, "title": t, "channel": h, "duration": d,
                                          "own": (h or "").lower() in own_tt}
    if _has(conn, "ig_media_daily") and _has(conn, "ig_media"):
        for vid, v, l, c, h, t in conn.execute(f"""
                SELECT d.media_id, d.views, d.likes, d.comments, m.handle, m.caption
                FROM ig_media_daily d JOIN (SELECT media_id, MAX(date) m FROM ig_media_daily GROUP BY media_id) x
                  ON x.media_id = d.media_id AND x.m = d.date
                JOIN ig_media m ON m.media_id = d.media_id
                WHERE {q.replace('views', 'd.views').replace('likes', 'd.likes')}"""):
            rows[("instagram", str(vid))] = {"views": v, "likes": l, "comments": c, "title": t, "channel": h,
                                             "own": (h or "").lower().lstrip("@") in own_ig}
    out = {k: r for k, r in rows.items() if k not in keep and is_ad(k[0], r)}
    try:  # 키워드가 같은 기준으로 만든 목록(data/market/ad_ids.json · 맥에 숫자가 없는 영상용 · 사용자가 넣은 것은 그대로)
        for x in json.loads((HERE.parent / "data" / "market" / "ad_ids.json").read_text(encoding="utf-8")):
            p, _, vid = str(x).partition(":")
            if p in ("youtube", "tiktok") and vid and (p, vid) not in keep and (p, vid) not in out and not (rows.get((p, vid)) or {}).get("own"):
                out[(p, vid)] = {"views": 0, "likes": None, "title": "", "channel": "", "own": False, "from": "keyword"}
    except (OSError, ValueError):
        pass
    if not detail:
        _CACHE[key] = (time.time(), set(out))
        return _CACHE[key][1]
    return out


def applied(conn):
    """실제로 빼는 집합(APPLY 플랫폼만)"""
    return {k for k in ad_set(conn) if k[0] in APPLY}


def summary(conn):
    """보고서 ad_drop 칸: 맥 자료에서 걸린 수(플랫폼별) · 이번 회차 목록마다 뺀 수"""
    d = ad_set(conn, detail=True)
    by = {}
    for p, _ in d:
        by[p] = by.get(p, 0) + 1
    return {"flagged": by, "applied": list(APPLY), "dropped": dict(COUNT),
            "rule": "광고 추정(youtube_monthly/server.py ad_suspect · 조회수 100만↑ + 좋아요 0.1% 미만 · 뉴스 생방송 · 아동용 예외) · "
                    "순위 · 추천 · 계정 후보 · 시험 · 자동 추가에서 뺌 · 우리 팀 · 사용자가 직접 넣은 영상은 그대로 · Instagram 은 세기만"}


def note(name, n):
    if n:
        COUNT[name] = COUNT.get(name, 0) + n


def flagged(platform, r, ads):
    """줄 하나가 광고 추정인지: 맥 자료 집합에 있거나, 줄 숫자만으로 기준에 걸림"""
    if not r or r.get("own") or platform not in APPLY:
        return False
    if r.get("ad_suspect") is True:  # 월별 · 오늘 인기 · 대시보드 자료에 이미 붙은 표시(같은 기준)
        return True
    vid = str(r.get("id") or r.get("video_id") or "")
    return (platform, vid) in ads or is_ad(platform, r)


def drop(rows, platform, ads, keep=None):
    """목록에서 광고 추정 줄을 빼고 (남은 목록, 뺀 수). keep = 빼지 않을 id 집합(사용자가 직접 넣은 것)"""
    keep = keep or set()
    out, n = [], 0
    for r in rows or []:
        vid = str(r.get("id") or r.get("video_id") or "")
        if (platform, vid) not in keep and flagged(platform, r, ads):
            n += 1
            continue
        out.append(r)
    return out, n


if __name__ == "__main__":
    import sqlite3
    conn = sqlite3.connect(HERE / "data" / "tracker.db")
    d = ad_set(conn, detail=True)
    from collections import Counter
    print("기준:", "youtube_monthly/server.py" if rule() is not _copy else "사본", "· 광고 추정", len(d), dict(Counter(k[0] for k in d)))
    for (p, vid), r in sorted(d.items(), key=lambda x: -x[1]["views"])[:15]:
        print(p, vid, r["views"], r["likes"], r["comments"], (r.get("channel") or "")[:20], (r.get("title") or "")[:50])
