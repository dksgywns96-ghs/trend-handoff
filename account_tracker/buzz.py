"""'우리 분야 유행' — 팔로잉(추적 중인 TikTok · Instagram 계정) 해시태그 신호 (2026-12-07 · 비서2 · 사용자 지시 · 비용 0 · API 0)

- 재료: 이미 모은 게시물만(tt_videos.title · ig_media.caption) · 새 호출 없음
- 최근 7일(올린 날 기준) 게시물의 해시태그 → 태그마다 '몇 개 계정이 썼나'를 먼저 · 같으면 게시물 수
  (한 계정이 같은 태그를 여러 번 써도 계정 1로 셈 → 한 계정이 순위를 끌어올리지 못함)
- 너무 흔한 태그(#fyp · #foryou · #viral · #reels · #explore …)는 뺌(GENERIC)
- 지난주(8~14일 전)와 견줘 지난주 0계정 → 이번 주 2계정 이상이면 '새로 뜸'
- 우리 팀 계정이 쓴 태그는 '우리 팀도 씀' 표시(계정 수에도 포함)
"""
import re
from datetime import datetime, timedelta, timezone

TAG_RE = re.compile(r"#([^\s#.,!?;:()\[\]{}\"'“”‘’<>/\\|@]+)")
GENERIC = {
    "fyp", "fypシ", "fypシ゚", "fypage", "fy", "foryou", "foryoupage", "foryourpage", "fyppppppppppppppppppppppp", "viral", "viralvideo",
    "viraltiktok", "trending", "trend", "tiktok", "tiktokviral", "reels", "reel", "reelsinstagram", "instagram", "instagood",
    "explore", "explorepage", "explorar", "shorts", "short", "xyzbca", "parati", "pourtoi", "perte", "fürdich", "fy シ",
    "추천", "추천떠라", "추천추천", "떡상", "떡상가자", "おすすめ", "おすすめにのりたい", "バズれ", "capcut", "foryoupageofficiall",
    "viralreels", "trendingreels", "funny", "fun", "video", "videos", "new", "love",
}
MIN_ACCOUNTS = 2
TOP = 40


def _norm(t):
    t = t.strip().lower().rstrip("…")
    return t if 1 < len(t) <= 40 else None


def tags_of(text):
    out = set()
    for m in TAG_RE.findall(text or ""):
        t = _norm(m)
        if t and t not in GENERIC and not t.startswith("fyp"):
            out.add(t)
    return out


def _has(conn, t):
    return bool(conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (t,)).fetchone())


def build(conn, now=None):
    now = now or datetime.now(timezone.utc)
    d7 = (now - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
    d14 = (now - timedelta(days=14)).strftime("%Y-%m-%dT%H:%M:%SZ")
    posts = []  # (platform, account, own, published, text)
    if _has(conn, "tt_videos") and _has(conn, "tt_accounts"):
        posts += [("tiktok",) + r for r in conn.execute(
            """SELECT v.handle, a.own, v.published, v.title FROM tt_videos v JOIN tt_accounts a ON a.handle=v.handle
               WHERE a.active=1 AND v.published>=?""", (d14,))]
    if _has(conn, "ig_media") and _has(conn, "ig_accounts"):
        posts += [("instagram",) + r for r in conn.execute(
            """SELECT m.handle, a.own, m.published, m.caption FROM ig_media m JOIN ig_accounts a ON a.handle=m.handle
               WHERE a.active=1 AND m.published>=?""", (d14,))]
    cur, prev = {}, {}
    n_posts = n_acc = 0
    accs = set()
    for plat, acc, own, pub, text in posts:
        key = (plat, acc)
        p = (pub or "").replace("+0000", "Z")
        week = cur if p >= d7 else prev
        if week is cur:
            n_posts += 1
            accs.add(key)
        for t in tags_of(text):
            x = week.setdefault(t, {"acc": set(), "posts": 0, "own": False, "plat": set()})
            x["acc"].add(key)
            x["posts"] += 1
            x["plat"].add(plat)
            x["own"] = x["own"] or bool(own)
    rows = []
    for t, x in cur.items():
        if len(x["acc"]) < MIN_ACCOUNTS:
            continue
        pa = len(prev.get(t, {}).get("acc", ()))
        rows.append({"tag": t, "accounts": len(x["acc"]), "posts": x["posts"], "own": x["own"],
                     "platforms": sorted(x["plat"]), "prev_accounts": pa, "new": pa == 0})
    rows.sort(key=lambda r: (-r["accounts"], -r["posts"], r["tag"]))
    return {"items": rows[:TOP], "n_tags": len(rows), "n_posts": n_posts, "n_accounts": len(accs),
            "period": f"{(now - timedelta(days=7)).astimezone(timezone(timedelta(hours=9))).strftime('%m/%d')}~{now.astimezone(timezone(timedelta(hours=9))).strftime('%m/%d')}",
            "rule": f"최근 7일 게시물 해시태그 · 계정 {MIN_ACCOUNTS}곳 이상이 쓴 것만 · 계정 수 → 게시물 수 순 · 흔한 태그(#fyp · #foryou · #viral · #reels · #explore 등) 뺌 · 지난주 0계정이면 '새로 뜸'"}
