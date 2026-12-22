"""'이번 달 TOP' 의 '전체(해시태그에서 모음)' 자료 (2026-12-08 · 총괄 · 사용자 지시 · 호출 0 · 모은 기록만)

- Instagram: ig_tags.py 가 모은 ig_tag_media(공식 해시태그 검색) — 좋아요 + 댓글 순(조회수는 Meta 가 안 줌)
- TikTok: tt_tags.py 가 받은 tt_tag_video(내장 브라우저 해시태그 목록) — 조회수 순
- 그 달(한국 시각)에 올린 것만 · 달마다 상위 KEEP 개 · 줄마다 어느 해시태그에서 왔는지 · 우리 분야 씨앗 태그인지(seed) · 우리 팀인지(own)
"""
import re
from datetime import datetime

from monthly import KST, _has, _kst_month

KEEP = 300
MONTHS = 3   # 이번 달 · 지난달 · 그 전 달만(해시태그 인기 게시물에는 몇 년 전 것도 섞여 옴)


def _recent():
    n = datetime.now(KST)
    y, m = n.year, n.month
    out = []
    for _ in range(MONTHS):
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
    return set(out)


def _title(cap):
    t = " ".join((cap or "").split())
    return t[:100] + ("…" if len(t) > 100 else "")


def _instagram(conn):
    if not _has(conn, "ig_tag_media"):
        return {}, None
    import ig_tags
    seed = {r[0] for r in conn.execute("SELECT tag FROM ig_tag WHERE src='seed'")}
    own = ig_tags.own_ids(conn)
    by = {}
    for mid, tags, cap, typ, url, pub, likes, comments, top, last in conn.execute(
            "SELECT media_id, tags, caption, media_type, url, published, likes_max, comments_max, in_top, last_seen FROM ig_tag_media"):
        m = _kst_month(pub)
        if not m or not url:
            continue
        tl = [t for t in (tags or "").split(",") if t]
        by.setdefault(m, []).append({"id": mid, "title": _title(cap), "url": url, "published": pub, "likes": likes or 0, "comments": comments or 0,
                                     "score": (likes or 0) + (comments or 0), "tags": tl[:6], "seed": any(t in seed for t in tl),
                                     "own": mid in own, "type": typ, "top": bool(top), "checked": last})
    for m in by:
        by[m].sort(key=lambda x: -x["score"])
        by[m] = by[m][:KEEP]
    st = ig_tags.status(conn)
    return by, st


def _tiktok(conn):
    """계정 기반(tt_wide.py · 12/8 · 조회수 순) + 예전 해시태그 화면 카드(tt_tags · 멈춤 · 남은 것만)"""
    import tt_tags
    import tt_wide
    by = tt_tags.wide_rows(conn, KEEP) if _has(conn, "tt_tag_video") else {}
    seen = {r["id"] for rows in by.values() for r in rows}
    for r in tt_wide.rows(conn):
        m = _kst_month(r["published"])
        if not m or r["id"] in seen:
            continue
        tl = list(dict.fromkeys(h.lower() for h in re.findall(r"#([0-9A-Za-z_가-힣]{2,60})", r["title"])))[:6]
        r.update(title=_title(r["title"]), tags=tl, seed=True)  # 팀 좋아요 · 즐겨찾기 · 추적 · 키워드(★) 계정이라 '우리 분야'로 봄(태그가 없어도)
        by.setdefault(m, []).append(r)
    try:  # 광고 추정 영상은 처음부터 빼기(12/16 · adflag.py · 조회수 · 좋아요가 둘 다 있는 줄)
        import adflag
        ads = adflag.applied(conn)
        for m in by:
            by[m], n = adflag.drop(by[m], "tiktok", ads)
            adflag.note("wide", n)
    except Exception:
        pass
    for m in by:
        by[m].sort(key=lambda x: (-(x.get("views") or 0), -(x.get("likes") or 0)))
        by[m] = by[m][:KEEP]
    st = tt_wide.status(conn) or {}
    st["videos"] = sum(len(v) for v in by.values())
    st["tag_blocked"] = (tt_tags.status(conn) or {}).get("blocked")
    return by, st


def build(conn):
    out = {"data": {}, "status": {}, "months": []}
    for p, fn in (("instagram", _instagram), ("tiktok", _tiktok)):
        try:
            d, st = fn(conn)
        except Exception as e:
            d, st = {}, {"error": str(e)[:120]}
        keep = _recent()
        out["data"][p], out["status"][p] = {m: v for m, v in d.items() if m in keep}, st
    out["months"] = sorted({m for d in out["data"].values() for m in d}, reverse=True)
    out["rule"] = ("추적 계정 밖까지 넓게: 우리 분야 해시태그(씨앗) + 키워드 랭킹의 뜨는 태그에서 모은 게시물 · 그 달(한국 시각)에 올린 것만 · "
                   "Instagram 은 좋아요 + 댓글(조회수는 Meta 가 안 줌) · TikTok 은 조회수 · 숫자는 마지막으로 본 때 기준")
    return out
