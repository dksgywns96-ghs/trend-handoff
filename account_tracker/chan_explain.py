"""채널 · 계정 설명 칸(12/21 · 사용자 지시 '설명란 통일' · 루트 설명란_통일안.md 2절 '채널 · 계정')

이미 모은 영상 제목 · 숫자 · 댓글(video_ai R · 우리가 이미 읽은 것)만으로 만들어요 — API 0 · AI 호출 0 · 비용 0.
칸: summary(한 줄 요약) · what(무슨 채널인지) · hit_shape(잘 되는 영상 모양) · like_us(우리 취향과 닮은 점)
    · top_comments(최근 반응 댓글 · 있을 때) · basis('titles+numbers' 또는 '+comments')
없는 칸은 None(화면이 줄을 숨김). 영상이 3개 미만이면 None(숫자 사실 카드 + '조사 중'은 대시보드 규칙대로).
"""
import json
from collections import Counter

PLAT = {"youtube": "YouTube", "tiktok": "TikTok", "instagram": "Instagram", "bilibili": "빌리빌리", "douyin": "도우인"}
STOP = {"shorts", "short", "fyp", "foryou", "foryoupage", "viral", "trending", "fy", "parati", "reels", "reel", "youtubeshorts", "tiktok",
        "explore", "funny", "comedy", "video", "new", "the", "and", "for", "you"}


def _n(x):
    """조회수 → '1.2억' · '35만' · '8,200'"""
    x = int(x or 0)
    if x >= 100_000_000:
        return f"{x / 100_000_000:.1f}억".replace(".0억", "억")
    if x >= 10_000:
        return f"{x / 10_000:.0f}만"
    return f"{x:,}"


def comments_map(conn):
    """{(platform, video_id): [한국어로 옮긴 댓글 위 3개]} — scene_ai 댓글 읽기(R)가 이미 만든 것만"""
    out = {}
    try:
        for plat, vid, det in conn.execute("SELECT platform, video_id, detail FROM video_ai WHERE src='R' AND ok=1"):
            try:
                d = json.loads(det or "{}")
            except ValueError:
                continue
            ko = [str(x).strip()[:100] for x in (d.get("ko") or []) if str(x).strip()][:3]
            if not ko and d.get("top_comment"):
                ko = [str(d["top_comment"])[:100]]
            if ko:
                out[(plat, str(vid))] = ko
    except Exception:  # noqa: BLE001
        return {}
    return out


def build(c, cmap=None):
    """report.channels 한 줄 → 설명 dict 또는 None"""
    vids = [v for v in (c.get("videos") or []) if isinstance(v, dict) and (v.get("views") or 0) > 0]
    if len(vids) < 3:
        return None
    plat = c.get("platform") or "youtube"
    cat = c.get("cat_label") or None
    n = len(vids)
    short = sum(1 for v in vids if v.get("is_short") or v.get("fmt") == "short")
    views = sorted((v.get("views") or 0) for v in vids)
    med = views[n // 2]
    top = sorted(vids, key=lambda v: -(v.get("views") or 0))[:5]
    words = Counter()
    for v in top:
        for t in set((v.get("taste_hit") or []) + (v.get("trend_tags") or [])):
            t = str(t).strip().lstrip("#").lower()
            if t and t not in STOP and len(t) <= 30:
                words[t] += 1
    for t in (c.get("keywords") or [])[:5]:
        t = str(t).strip().lstrip("#").lower()
        if t and t not in STOP:
            words[t] += 0.5
    kw = [w for w, _k in words.most_common(3)]
    durs = sorted(int(v["duration"]) for v in top if isinstance(v.get("duration"), (int, float)) and v["duration"] > 0)
    stars = [v["stars"] for v in vids if isinstance(v.get("stars"), (int, float))]
    s_avg = round(sum(stars) / len(stars), 1) if stars else None
    s2 = sum(1 for x in stars if x >= 2)
    lu = Counter()
    for v in vids:
        for t in (v.get("like_us_why") or []):
            if isinstance(t, str) and t.strip():
                lu[t.strip()] += 1
    lu2 = sum(1 for v in vids if (v.get("like_us_lv") or 0) >= 2)

    what = " · ".join(x for x in (
        f"{PLAT.get(plat, plat)} {cat + ' ' if cat else ''}채널",
        f"모은 영상 {n}개" + (f"(쇼츠 {round(short * 100 / n)}%)" if short else ""),
        f"영상 하나 보통 {_n(med)}회") if x)
    t1 = top[0]
    hit = [f"잘 된 영상 위 {len(top)}개"]
    if durs:
        hit.append(f"길이 {durs[len(durs) // 2]}초 안팎")
    if kw:
        hit.append("자주 나온 말 " + ", ".join(kw))
    title = (t1.get("title") or "").strip()
    if title:
        hit.append(f"1위 '{title[:40]}{'…' if len(title) > 40 else ''}' {_n(t1.get('views'))}회")
    like = []
    if s_avg is not None:
        like.append(f"취향 ★ 평균 {s_avg} · ★2 이상 {s2}/{len(stars)}개")
    if lu2:
        like.append(f"우리 채널과 많이 닮은 영상(🎯2↑) {lu2}개")
    if lu:
        like.append("겹치는 점 " + ", ".join(w for w, _k in lu.most_common(3)))
    tcm = []
    if cmap:
        for v in sorted(vids, key=lambda v: str(v.get("published") or ""), reverse=True):
            for x in cmap.get((v.get("platform") or plat, str(v.get("id"))), []):
                if x not in tcm:
                    tcm.append(x)
            if len(tcm) >= 3:
                break
    head = cat or (kw[0] if kw else None) or "채널"
    summ = f"{head} 쇼츠" if short * 2 >= n else head
    if kw and not cat:
        summ += f" · {kw[0]}"
    summ += f" · 보통 {_n(med)}회"
    if s_avg is not None and s_avg >= 1.5:
        summ += f" · 우리 취향 ★{s_avg}"
    return {"summary": summ[:60], "what": what, "hit_shape": " · ".join(hit), "like_us": " · ".join(like) or None,
            "top_comments": tcm[:3], "basis": "titles+numbers+comments" if tcm else "titles+numbers"}


def build_suggest(it):
    """비슷한 채널 후보 한 줄(suggest.items) → 설명 dict 또는 None — 후보는 영상이 몇 개뿐이라 짧게"""
    if not isinstance(it, dict):
        return None
    plat = it.get("platform") or "youtube"
    nv = it.get("n_videos") or 0
    src = [str(x) for x in (it.get("source_labels") or []) if x][:3]
    ev = [e for e in (it.get("evidence") or []) if isinstance(e, dict)]
    t = next((str(e.get("title") or "").strip() for e in ev if e.get("title")), "")
    what = " · ".join(x for x in (f"{PLAT.get(plat, plat)} 후보 채널", ("찾은 길 " + ", ".join(src)) if src else None,
                                  f"본 영상 {nv}개" if nv else None) if x)
    hit = " · ".join(x for x in ((f"가장 큰 영상 {_n(it.get('top_views'))}회" if it.get("top_views") else None),
                                 (f"예 '{t[:40]}{'…' if len(t) > 40 else ''}'" if t else None)) if x) or None
    like = " · ".join(x for x in ((f"취향 ★ 평균 {it['stars_avg']}" if isinstance(it.get("stars_avg"), (int, float)) else None),
                                  (f"우리 채널과 닮음 🎯 평균 {it['like_us_avg']}" if isinstance(it.get("like_us_avg"), (int, float)) and it["like_us_avg"] > 0 else None)) if x) or None
    why = it.get("why")
    why = (next((str(x) for x in why if x), "") if isinstance(why, list) else str(why or "")).strip()
    summ = (why[:60] if why else None) or (f"{PLAT.get(plat, plat)} 후보 · 큰 영상 {_n(it.get('top_views'))}회" if it.get("top_views") else None)
    if not (summ or hit or like):
        return None
    return {"summary": summ, "what": what, "hit_shape": hit, "like_us": like, "top_comments": [], "basis": "titles+numbers"}
