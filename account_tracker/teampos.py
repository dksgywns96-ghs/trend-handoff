"""우리 팀 위치(team_pos · 2026-12-08 · 총괄 · 사용자 지시 '플랫폼 탭 보완' D · 호출 0 · 이미 만든 report 자료로만)

플랫폼마다:
- 우리 팀: 우리 팀 계정(own)의 최근 30일 영상(YouTube 는 쇼츠만) 조회수 중간값 · 가장 좋았던 것 1개
- 우리 분야: 같은 플랫폼 추적 계정(우리 팀 빼고 · 분류가 우리 분야)의 이번 달 TOP 자료 중 최근 30일에 올린 세로 영상 → 조회수 위 10개 중간값
- 몇 배 차이(분야 위 10 중간값 ÷ 우리 중간값) · 우리 중간값 · 가장 좋았던 것이 분야 줄에서 몇 위쯤
넓게 모은 자료(wide)는 조회수가 있는 것만 더해요(TikTok 화면 카드 · Instagram 해시태그는 조회수가 없어 빠짐).
팀 자료가 들어 있어서 report.json(맥 안)과 암호화 사본(report_<플랫폼>.enc) 안에만 둬요.
"""
from datetime import datetime, timedelta, timezone

WINDOW = 30
FIELD = {"youtube": {"roblox", "animation", "minecraft"}, "tiktok": {"roblox", "animation", "minecraft"}, "instagram": {"ref"}}
FIELD_LABEL = {"youtube": "로블록스 · 애니메이션 · 마인크래프트", "tiktok": "로블록스 · 애니메이션 · 마인크래프트", "instagram": "참고 계정(우리 분야)"}


def _ts(s):
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00").replace("+0000", "+00:00"))
    except (ValueError, TypeError):
        return None


def _median(xs):
    xs = sorted(xs)
    n = len(xs)
    if not n:
        return None
    return xs[n // 2] if n % 2 else round((xs[n // 2 - 1] + xs[n // 2]) / 2)


def _rank(pool, v):
    return 1 + sum(1 for x in pool if x > v) if v is not None else None


def one(p, chans, monthly, wide, now):
    since = now - timedelta(days=WINDOW)
    recent = lambda s: (lambda t: t is not None and t >= since)(_ts(s))
    team, handles = [], []
    for c in chans:
        if (c.get("platform") or "youtube") != p or not c.get("own"):
            continue
        handles.append(c.get("handle") or c.get("title"))
        for v in c.get("videos") or []:
            if v.get("views") is None or not recent(v.get("published")):
                continue
            if p == "youtube" and not v.get("is_short"):
                continue
            team.append({"title": v.get("title"), "url": v.get("url"), "views": int(v["views"]), "published": v.get("published"),
                         "channel": c.get("handle") or c.get("title")})
    pool, seen = [], set()
    months = (monthly or {}).get("months") or []
    rows = ((monthly or {}).get("data") or {}).get(p, {}).get(months[0], []) if months else []
    for r in rows:
        if r.get("own") or r.get("cat") not in FIELD[p] or r.get("metric") != "views" or r.get("vertical") is False:
            continue
        if not recent(r.get("published")) or r.get("id") in seen:
            continue
        seen.add(r.get("id"))
        pool.append({"title": r.get("title"), "url": r.get("url"), "views": int(r.get("total") or 0), "channel": r.get("channel"), "from": "tracked"})
    wrows = ((wide or {}).get("data") or {}).get(p, {})
    wm = sorted(wrows)[-1:] if wrows else []
    for m in wm:
        for r in wrows[m]:
            if r.get("own") or not r.get("seed") or not r.get("views") or not recent(r.get("published")) or r.get("id") in seen:
                continue
            seen.add(r.get("id"))
            pool.append({"title": r.get("title"), "url": r.get("url"), "views": int(r["views"]), "channel": "@" + str(r.get("author") or ""), "from": "wide"})
    pool.sort(key=lambda x: -x["views"])
    top = pool[:10]
    tmed = _median([x["views"] for x in team])
    fmed = _median([x["views"] for x in top])
    best = max(team, key=lambda x: x["views"]) if team else None
    vals = [x["views"] for x in pool]
    note = None
    if not handles:
        note = "우리 팀 계정이 이 플랫폼 추적 목록에 없어요."
    elif not team:
        note = f"우리 팀 계정의 최근 {WINDOW}일 {'쇼츠' if p == 'youtube' else '게시물'} 조회수 기록이 없어요."
    elif len(pool) < 10:
        note = f"우리 분야 비교 영상이 {len(pool)}개뿐이라 대략이에요."
    return {
        "window_days": WINDOW, "metric": "views", "field_label": FIELD_LABEL[p],
        "team": {"n": len(team), "median": tmed, "best": best, "channels": handles} if team else None,
        "field": {"pool_n": len(pool), "top10_median": fmed, "top10": top, "wide_n": sum(1 for x in pool if x["from"] == "wide")},
        "ratio": round(fmed / tmed, 1) if tmed and fmed else None,
        "rank_median": _rank(vals, tmed) if team else None,
        "rank_best": _rank(vals, best["views"]) if best else None,
        "note": note,
    }


def build(report, now=None):
    now = now or datetime.now(timezone.utc)
    out = {"rule": (f"우리 팀 최근 {WINDOW}일 영상(YouTube 쇼츠만) 조회수 중간값 vs 같은 플랫폼 우리 분야 추적 계정이 최근 {WINDOW}일에 올린 세로 영상 조회수 위 10개 중간값 · "
                    "몇 배 = 분야 위 10 중간값 ÷ 우리 중간값 · 몇 위쯤 = 우리 분야 영상 줄에 넣었을 때 자리 · 숫자는 마지막 기록 기준(올린 지 며칠 안 된 영상은 아직 크는 중)"),
           "built": now.strftime("%Y-%m-%dT%H:%MZ")}
    for p in ("youtube", "tiktok", "instagram"):
        try:
            out[p] = one(p, report.get("channels") or [], report.get("monthly"), report.get("wide"), now)
        except Exception as e:
            out[p] = {"note": f"못 만들었어요: {str(e)[:80]}"}
    return out
