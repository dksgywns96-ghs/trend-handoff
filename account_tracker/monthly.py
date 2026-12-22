"""'이번 달 TOP' — 플랫폼별(YouTube · TikTok · Instagram) 그 달에 늘어난 조회수 순 (2026-12-07 · 총괄 · 사용자 지시 · 비용 0 · 호출 0)

- 재료: 이미 쌓인 날마다 기록만(video_daily · tt_video_daily · ig_media_daily) + 영상 정보(videos · tt_videos · ig_media)
- 늘어난 조회수 = 그 달 마지막 기록 − 그 달 첫 기록. 그 달에 올린 영상은 첫 기록을 0 으로 봄(올린 날부터 센 값)
- Instagram 은 조회수가 없는 게시물(사진 · 묶음)이면 좋아요 + 댓글로 대신(줄마다 metric 으로 표시)
- 지금 추적 중인 채널 · 계정 것만 · 플랫폼 · 달마다 상위 KEEP 개(화면에서 '그 달 올린 영상만' · '우리 팀 빼고' · 분류로 거른 뒤 100개)
"""
from datetime import datetime, timedelta, timezone

import speed
import thumbs

KST = timezone(timedelta(hours=9))
KEEP = 300


def _has(conn, t):
    return bool(conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (t,)).fetchone())


def _kst_month(pub):
    if not pub:
        return None
    try:
        return datetime.fromisoformat(pub.replace("Z", "+00:00").replace("+0000", "+00:00")).astimezone(KST).strftime("%Y-%m")
    except ValueError:
        return pub[:7]


def _span(conn, daily, key, month, metric):
    """그 달 영상마다 (첫 날, 첫 값, 마지막 날, 마지막 값)"""
    q = f"""WITH m AS (SELECT {key} AS k, MIN(date) AS d0, MAX(date) AS d1 FROM {daily} WHERE date LIKE ? GROUP BY {key})
            SELECT m.k, m.d0, {metric.format(t='a')}, m.d1, {metric.format(t='b')}
            FROM m JOIN {daily} a ON a.{key}=m.k AND a.date=m.d0 JOIN {daily} b ON b.{key}=m.k AND b.date=m.d1"""
    return conn.execute(q, (month + "%",)).fetchall()


def months(conn):
    ms = set()
    for t in ("video_daily", "tt_video_daily", "ig_media_daily"):
        if _has(conn, t):
            ms |= {r[0] for r in conn.execute(f"SELECT DISTINCT substr(date,1,7) FROM {t}") if r[0]}
    ms.add(datetime.now(KST).strftime("%Y-%m"))
    return sorted(ms, reverse=True)


def _last2(conn, daily, key, metric):
    """영상마다 가장 최근 두 기록 [(at, 값)] (오래된 순)"""
    q = f"""SELECT k, at, val FROM (SELECT {key} AS k, COALESCE(at, date) AS at, {metric.format(t=daily)} AS val,
              ROW_NUMBER() OVER (PARTITION BY {key} ORDER BY date DESC) AS rn FROM {daily}) WHERE rn <= 2"""
    out = {}
    for k, at, val in conn.execute(q):
        out.setdefault(k, []).insert(0, (at, val))
    return out


SRC = {"youtube": ("video_daily", "video_id", "{t}.views"), "tiktok": ("tt_video_daily", "video_id", "{t}.views"),
       "instagram": ("ig_media_daily", "media_id", "CASE WHEN {t}.views IS NOT NULL THEN {t}.views ELSE COALESCE({t}.likes,0)+COALESCE({t}.comments,0) END")}


def _last_ok(conn, plat):
    """계정(채널)마다 마지막으로 모은 날 {cid: 'YYYY-MM-DD'} — 굳은 값 판단용"""
    try:
        if plat == "youtube":
            return dict(conn.execute("SELECT channel_id, MAX(date) FROM channel_daily GROUP BY channel_id").fetchall())
        if plat == "tiktok":
            return {"tt:" + h: (d or "")[:10] for h, d in conn.execute("SELECT handle, last_ok FROM tt_accounts") if d}
        return {"ig:" + h: (d or "")[:10] for h, d in conn.execute("SELECT handle, last_ok FROM ig_accounts") if d}
    except Exception:
        return {}


def _rows(conn, plat, month, chmap):
    out, local = [], {}  # local: 맥에 받아 둔 표지 그림(thumb_file · thumbs.py) — 화면은 /api/thumb · 사본은 암호화 자료 안 작은 그림
    if plat == "youtube" and _has(conn, "video_daily"):
        meta = {r[0]: r[1:] for r in conn.execute("SELECT video_id, channel_id, title, published, thumb, is_short, shorts_url FROM videos")}
        for vid, d0, v0, d1, v1 in _span(conn, "video_daily", "video_id", month, "{t}.views"):
            m = meta.get(vid)
            if not m or m[0] not in chmap:
                continue
            cid, title, pub, thumb, short, by_url = m
            url = f"https://www.youtube.com/shorts/{vid}" if (by_url if by_url is not None else short) else f"https://www.youtube.com/watch?v={vid}"
            out.append((cid, vid, title, pub, thumb, url, v0, v1, d0, d1, "views", bool(by_url if by_url is not None else short)))
    elif plat == "tiktok" and _has(conn, "tt_video_daily"):
        meta = {r[0]: r[1:] for r in conn.execute("SELECT video_id, handle, title, published, thumb, url, thumb_file FROM tt_videos")}
        for vid, d0, v0, d1, v1 in _span(conn, "tt_video_daily", "video_id", month, "{t}.views"):
            m = meta.get(vid)
            if not m or ("tt:" + m[0]) not in chmap:
                continue
            out.append(("tt:" + m[0], vid, m[1], m[2], m[3], m[4], v0, v1, d0, d1, "views", True))
            local["tt:" + vid] = m[5]
    elif plat == "instagram" and _has(conn, "ig_media_daily"):
        meta = {r[0]: r[1:] for r in conn.execute("SELECT media_id, handle, caption, published, media_type, url, thumb, thumb_file FROM ig_media")}
        for mid, d0, v0, d1, v1 in _span(conn, "ig_media_daily", "media_id", month,
                                          "CASE WHEN {t}.views IS NOT NULL THEN {t}.views ELSE COALESCE({t}.likes,0)+COALESCE({t}.comments,0) END"):
            m = meta.get(mid)
            if not m or ("ig:" + m[0]) not in chmap:
                continue
            has_views = conn.execute("SELECT views FROM ig_media_daily WHERE media_id=? AND date=?", (mid, d1)).fetchone()[0] is not None
            cap = (m[1] or "").strip().splitlines()[0][:120] if m[1] else "(글 없음)"
            out.append(("ig:" + m[0], mid, cap, m[2], m[5], m[4], v0, v1, d0, d1, "views" if has_views else "likes_comments", m[3] in ("VIDEO", "REELS")))
            local["ig:" + mid] = m[6]
    rows = []
    last2 = _last2(conn, *SRC[plat]) if out else {}
    lastok = _last_ok(conn, plat) if month == datetime.now(KST).strftime("%Y-%m") else {}
    yday = (datetime.now(KST) - timedelta(days=1)).strftime("%Y-%m-%d")
    for cid, vid, title, pub, thumb, url, v0, v1, d0, d1, metric, vertical in out:
        c = chmap[cid]
        in_month = _kst_month(pub) == month
        base = 0 if in_month else (v0 or 0)
        gain = (v1 or 0) - base
        snaps = last2.get(vid, [])
        pd, ph = speed.calc(snaps, snaps[-1][1] if snaps else v1, pub)
        lo = lastok.get(cid)  # 굳은 값 표시(12/8 · 총괄 승인): 계정은 그 뒤에도 모았는데 이 영상만 안 읽힘 → 최근 N개 밖 · 삭제 / 계정 수집이 이틀 넘게 늦음
        stale = ("window" if lo and d1 < lo else "late" if lo and lo < yday else None) if lastok else None
        if stale:
            pd = None  # 옛 두 기록 사이 속도라 '지금 속도'로 안 씀
        url = url if (url or "").startswith("https://") else None  # 링크는 https 만(화면 href)
        thumb = thumb if (thumb or "").startswith("https://") else None
        rows.append({"id": vid, "title": title or "", "url": url, "thumb": thumb or (c.get("thumb") if plat == "instagram" and (c.get("thumb") or "").startswith("https://") else None),
                     "published": pub, "gain": gain, "total": v1, "metric": metric, "in_month": in_month, "vertical": vertical,
                     "first": d0, "last": d1, "channel": c.get("title") or c.get("handle"), "channel_id": cid,
                     "own": bool(c.get("own")), "cat": c.get("cat"), "auto": bool(c.get("auto")),
                     "gain_per_day": pd, "per_hour": ph, "read_at": snaps[-1][0] if snaps else d1, "stale": stale})  # read_at = 마지막으로 읽은 시각(시각 맞추기 · 12/8)
        tl = local.get(("tt:" if plat == "tiktok" else "ig:") + vid) if plat != "youtube" else None
        if tl and thumbs.path_of(tl) and thumbs.path_of(tl).is_file():
            rows[-1]["thumb_local"] = tl
    try:  # 광고 추정 영상은 처음부터 빼고 다음 영상으로 채움(12/16 · 사용자 지시 · adflag.py · 우리 팀 줄은 그대로)
        import adflag
        ads = adflag.applied(conn)
        n0 = len(rows)
        rows = [r for r in rows if r["own"] or (plat, str(r["id"])) not in ads]
        adflag.note("monthly", n0 - len(rows))
    except Exception:
        pass
    by_gain = sorted(rows, key=lambda r: (-r["gain"], -(r["total"] or 0)))[:KEEP]
    by_speed = sorted(rows, key=lambda r: -speed.sort_key(r["gain_per_day"], r["per_hour"])[0])[:KEEP]  # '빨리 크는 순' 몫도 같이 담음
    seen, keep = set(), []
    for r in by_gain + by_speed:
        if r["id"] not in seen:
            seen.add(r["id"]); keep.append(r)
    return keep


def build(conn, chans):
    chmap = {c["id"]: c for c in chans}
    ms = months(conn)
    first = {}
    for p, t in (("youtube", "video_daily"), ("tiktok", "tt_video_daily"), ("instagram", "ig_media_daily")):
        first[p] = conn.execute(f"SELECT MIN(date) FROM {t}").fetchone()[0] if _has(conn, t) else None
    data = {p: {m: _rows(conn, p, m, chmap) for m in ms} for p in ("youtube", "tiktok", "instagram")}
    return {"months": ms, "first": first, "data": data, "keep": KEEP,
            "rule": "그 달 마지막 기록 − 첫 기록(그 달에 올린 영상은 첫 기록을 0 으로) · 지금 추적 중인 채널 · 계정만 · 새 호출 0"}
