"""취향 학습에 실제로 쓰는 채널 목록(12/8 · 총괄 · 사용자 '학습 칸에 전부 보여 줘')

taste.build_profile 이 실제로 쓰는 재료와 같게 셈:
- 기준: TikTok 팔로잉 · 좋아요 · 저장 분석 계정(taste._tt_md) · IG 저장 목록 나눔 계정(taste._ig_md) — 계정 점수 + 모은 영상 태그
- 학습: 🏠 · 화면에서 넣어 학습이 끝난 채널(learn_log done · 지금 목록에 있는 것) — 태그 ×3 · 계정 0.8
- 👍: 영상에 👍 를 누른 작성자 — 계정 0.9
- 시험: 추천 후보 자동 추가 7일 시험 중(취향에는 통과한 뒤에만 섞임)
- 우리 팀: 🎯 '우리 채널과 닮음'(our_style)에만 · ★ 취향에는 안 섞음
- 추적: 목록에 있지만 위 어디에도 안 드는 채널(취향 재료 아님 · 비교 · 추천용)
※ 개인 인스타 저장(인스타_내저장_갱신)에서만 온 계정은 목록에 싣지 않아요(밖으로 안 나감 규칙).
"""
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
ROLE_ORDER = ["기준", "학습", "👍", "시험", "우리 팀", "추적"]
RULE = ("취향 학습 재료와 같게: 기준(TikTok 팔로잉 · 좋아요 · 저장 분석 계정 · IG 저장 목록 나눔 계정) · 학습(학습 칸에서 넣고 끝난 채널) · 👍(👍 누른 작성자) → ★ 취향 · "
        "시험(자동 추가 7일 · 통과 뒤 학습) · 우리 팀(🎯 우리 스타일에만) · 추적(목록에만 · 취향 재료 아님) · 정렬 재료 = 최근 30일 최고 조회수 · 이번 달 늘어난 수 · 최근 올린 날")


def _num(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


def build(conn, out, chans):
    import taste
    import learnlog
    now = datetime.now(KST)
    cut30 = (now - timedelta(days=30)).strftime("%Y-%m-%d")
    month = now.strftime("%Y-%m")
    try:
        _t, tt_acc = taste._tt_md()
    except Exception:
        tt_acc = {}
    try:
        _i, ig_acc = taste._ig_md()  # 저장 목록 나눔 파일만(개인 저장 새것은 안 씀)
    except Exception:
        ig_acc = {}
    L = learnlog.learned(conn)
    try:
        votes = {(p, (a or "").lower().lstrip("@")) for p, _v, a, _t2, _at in taste._votes(conn) if a}
    except Exception:
        votes = set()
    trial = {}
    try:
        import suggest
        trial = suggest.trial_map(conn)
    except Exception:
        pass
    gain = {}  # 이번 달 늘어난 수(이번 달 TOP 줄 합 · 채널 id 로)
    for p, months in (((out.get("monthly") or {}).get("data")) or {}).items():
        for r in (months or {}).get(month) or []:
            cid = r.get("channel_id")
            if cid and _num(r.get("gain")) is not None:
                gain[cid] = gain.get(cid, 0) + r["gain"]
    base_tt = {h.lstrip("@").lower(): w for h, w in tt_acc.items()}
    base_ig = {h.lower(): w for h, w in ig_acc.items()}
    items, seen = [], set()
    for c in chans:
        p = c.get("platform") or "youtube"
        if p not in ("youtube", "tiktok", "instagram", "bilibili", "douyin"):
            continue
        if p == "youtube":
            key = (c.get("id") or "").lower()
        elif p in ("tiktok", "instagram"):
            key = str(c.get("handle") or "").lstrip("@").lower()
        else:
            key = str(c.get("url") or c.get("entry") or "").lower()
        roles, w = [], None
        if c.get("own"):
            roles.append("우리 팀")
        else:
            if p == "tiktok" and key in base_tt:
                roles.append("기준")
                w = base_tt[key]
            if p == "instagram" and key in base_ig:
                roles.append("기준")
                w = base_ig[key]
            if key in (L.get(p) or set()):
                roles.append("학습")
                w = max(w or 0, 0.8)
            if (p, key) in votes:
                roles.append("👍")
                w = max(w or 0, 0.9)
        tk = (p, c.get("id") if p == "youtube" else key)
        if tk in trial:
            roles.append("시험" if trial[tk]["state"] == "trial" else "학습")
        if not roles:
            roles.append("추적")
        roles = sorted(set(roles), key=ROLE_ORDER.index)
        vs = c.get("videos") or []
        rec = [v for v in vs if str(v.get("published") or "")[:10] >= cut30]
        top = max((_num(v.get("views")) or 0 for v in rec), default=0) or None
        lastp = max((str(v.get("published") or "")[:10] for v in vs if v.get("published")), default=None) or None
        in_taste = any(r in ("기준", "학습", "👍") for r in roles)
        items.append({"platform": p, "id": c.get("id"), "handle": c.get("handle") or None, "title": c.get("title") or c.get("handle") or c.get("id"),
                      "url": c.get("url") or c.get("entry"), "thumb": c.get("thumb") or None, "roles": roles, "kind": roles[0],
                      "own": bool(c.get("own")), "in_taste": in_taste, "our_style": bool(c.get("own")),
                      "weight": round(w, 2) if in_taste and w else None,
                      "trial_until": (trial.get(tk) or {}).get("until") if "시험" in roles else None,
                      "learned_at": c.get("learned_at"), "personal": bool(c.get("personal")) or None,
                      "subs": _num((c.get("stats") or {}).get("subs")), "videos_n": len(vs),
                      "recent_top_views": top, "month_gain": gain.get(c.get("id")), "last_published": lastp})
        seen.add((p, key))
    # 기준 계정인데 목록(수집)에 없는 곳 — 계정 점수로만 쓰임(영상 태그는 못 모음)
    for p, base in (("tiktok", base_tt), ("instagram", base_ig)):
        for h, w in base.items():
            if (p, h) in seen or h in {x.lstrip("@").lower() for x in (taste.OWN_TT if p == "tiktok" else taste.OWN_IG)}:
                continue
            items.append({"platform": p, "id": None, "handle": ("@" if p == "tiktok" else "") + h, "title": ("@" if p == "tiktok" else "") + h,
                          "url": f"https://www.tiktok.com/@{h}" if p == "tiktok" else f"https://www.instagram.com/{h}/",
                          "thumb": None, "roles": ["기준"], "kind": "기준", "own": False, "in_taste": True, "our_style": False,
                          "weight": round(w, 2), "trial_until": None, "learned_at": None, "personal": None, "subs": None, "videos_n": 0,
                          "recent_top_views": None, "month_gain": None, "last_published": None, "not_collected": True})
    cnt = {}
    for x in items:
        for r in x["roles"]:
            cnt[r] = cnt.get(r, 0) + 1
    by_plat = {}
    for x in items:
        b = by_plat.setdefault(x["platform"], {"all": 0, "in_taste": 0, "collected": 0, "not_collected": 0, "roles": {}, "roles_collected": {}})
        b["all"] += 1
        b["in_taste"] += int(x["in_taste"])
        b["not_collected" if x.get("not_collected") else "collected"] += 1  # 12/8 사용자: 플랫폼마다 '수집된 목록' 숫자를 따로
        for r in x["roles"]:
            b["roles"][r] = b["roles"].get(r, 0) + 1
            if not x.get("not_collected"):
                b["roles_collected"][r] = b["roles_collected"].get(r, 0) + 1
    # 순서: 수집된 줄 먼저(그 플랫폼에서 실제로 영상을 모으는 계정) → 계정 점수로만 쓰는 기준 계정(not_collected)은 뒤로
    items.sort(key=lambda x: (bool(x.get("not_collected")), not x["in_taste"], ROLE_ORDER.index(x["kind"]), -(x["recent_top_views"] or 0)))
    return {"at": now.isoformat(timespec="seconds"), "rule": RULE, "roles": ROLE_ORDER, "count": cnt, "by_platform": by_plat,
            "n": len(items), "n_in_taste": sum(1 for x in items if x["in_taste"]), "items": items}
