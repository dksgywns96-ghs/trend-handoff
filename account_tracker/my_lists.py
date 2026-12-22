"""내 계정 목록 주 1회 최신화 받기(12/15 · 사용자 승인 · 총괄 · 비서2 수요일 9시(놓치면 13시) · 형식 market_ext/my_lists_읽는법.md)

비서가 만든 market_ext/my_lists_날짜.json(새것만) · my_lists_base_날짜.json(첫 회차 전체)을 읽어
- YouTube 좋아요 · 나중에 볼 · 재생목록 → yt_saved(레퍼런스 · 취향) · 새 구독 → my_follow(후보 · 취향)
- TikTok 팔로잉 · 좋아요 · 즐겨찾기 → my_follow(취향 계정 몫) + 좋아요 · 즐겨찾기 영상은 레퍼런스(saved)
- Instagram 팔로잉 → my_follow(취향 계정 몫) · IG 좋아요 목록은 사용자 지시로 읽지 않음
파일이 없으면 건너뜀 · 받은 파일(이름 · mtime)은 다시 안 함 · 지우지 않음 · 호출 0 · 비용 0 · 팀 자료라 맥에만.
"""
import json
import re
import sqlite3
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
MARKET = HERE.parent / "market_ext"
FILE_RE = re.compile(r"my_lists_(?:base_)?\d{4}-\d{2}-\d{2}\.json")
KST = timezone(timedelta(hours=9))
HANDLE_RE = re.compile(r"@?([A-Za-z0-9_.\-]{1,60}|[^\s/@]{1,60})")
OWN = {("tiktok", "@ghs_korea"), ("instagram", "@ghs.contents2026")}


def ensure(conn):
    conn.execute("CREATE TABLE IF NOT EXISTS my_lists_files (name TEXT PRIMARY KEY, mtime REAL, at TEXT, summary TEXT)")
    # 내 계정이 따르는 · 좋아하는 계정(kind: follow · like · fav · sub) · n = 좋아요 · 즐겨찾기 영상 수 · 지우지 않음
    conn.execute("""CREATE TABLE IF NOT EXISTS my_follow (platform TEXT, handle TEXT, kind TEXT, n INTEGER DEFAULT 0,
        first_seen TEXT, file TEXT, PRIMARY KEY(platform, handle, kind))""")


def _h(x):
    m = HANDLE_RE.fullmatch(str(x or "").strip())
    return "@" + m.group(1).lower() if m else ""


def _follow(conn, plat, handle, kind, name, add=0):
    if not handle or (plat, handle) in OWN:
        return 0
    cur = conn.execute("""INSERT INTO my_follow (platform, handle, kind, n, first_seen, file) VALUES (?,?,?,?,?,?)
        ON CONFLICT(platform, handle, kind) DO UPDATE SET n = my_follow.n + excluded.n""",
                       (plat, handle, kind, add, datetime.now(KST).isoformat(timespec="seconds"), name))
    return cur.rowcount


def ingest_file(conn, path):
    import scene_ai
    import yt_saved
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(d, dict):
        raise ValueError("형식")
    name, n = Path(path).name, Counter()
    y = d.get("youtube") or {}
    rows = []
    for key, lst in (("likes_new", "좋아요"), ("likes", "좋아요"), ("watch_later_new", "WL"), ("playlists_new", "목록")):
        for i, it in enumerate(y.get(key) or []):
            if isinstance(it, str):
                it = {"id": it}
            if isinstance(it, dict):
                rows.append((it.get("id"), it.get("ch") or it.get("channel") or "", it.get("channel_name") or "", it.get("title") or "",
                             yt_saved.music_list(it.get("list")) if key == "playlists_new" and it.get("list") else (it.get("list") or lst), i))
    n.update({"yt_" + k: v for k, v in yt_saved.put_rows(conn, rows).items()})
    for h in y.get("subs_new") or y.get("subs") or []:
        n["yt_sub"] += _follow(conn, "youtube", _h(h), "sub", name)
    t = d.get("tiktok") or {}
    for h in t.get("following_new") or t.get("following") or []:
        n["tt_follow"] += _follow(conn, "tiktok", _h(h), "follow", name)
    for key, kind in (("likes_new", "like"), ("favorites_new", "fav")):
        for it in t.get(key) or []:
            if not isinstance(it, dict):
                continue
            u = scene_ai.norm_url(it.get("url"))
            m = re.match(r"https://www\.tiktok\.com/(@[^/]+)/video/", u or "")
            h = _h(it.get("author")) or (m.group(1).lower() if m else "")
            _follow(conn, "tiktok", h, kind, name, 1)
            n["tt_" + kind] += 1
            if u and ("tiktok", h) not in OWN:
                cur = conn.execute("""INSERT INTO video_seed (platform, video_id, url, memo, title, added_at, status, src) VALUES ('tiktok',?,?,'',?,?,'saved',?)
                    ON CONFLICT(platform, video_id) DO NOTHING""",
                                   (scene_ai.vid_of(u), u, str(it.get("title") or "")[:200], datetime.now(KST).isoformat(timespec="seconds"), "tt_" + kind))
                n["tt_ref_new"] += cur.rowcount
    ig = d.get("instagram") or {}
    if name.startswith("my_lists_base_"):
        # 첫 회차 전체 IG 팔로잉 = 개인 계정 지인 위주(12/16 확인 · 158곳 중 아는 창작자 0곳) → 기록만(kind 'base' · 취향 무게 0)
        for h in ig.get("following") or ig.get("following_new") or []:
            n["ig_base"] += _follow(conn, "instagram", _h(h), "base", name)
    else:
        for h in ig.get("following_new") or ig.get("following") or []:
            n["ig_follow"] += _follow(conn, "instagram", _h(h), "follow", name)
    return n


def ingest(conn):
    """새 파일만(이름 · mtime 이 다를 때) → 받은 개수 합계 Counter · 파일 없으면 빈 Counter"""
    ensure(conn)
    import yt_saved
    yt_saved.ensure(conn)
    seen = dict(conn.execute("SELECT name, mtime FROM my_lists_files").fetchall())
    tot = Counter()
    if not MARKET.is_dir():
        return tot
    for f in sorted(MARKET.glob("my_lists_*.json")):
        if not FILE_RE.fullmatch(f.name) or not f.is_file():
            continue
        mt = f.stat().st_mtime
        if seen.get(f.name) == mt:
            continue
        try:
            n = ingest_file(conn, f)
            summ = json.dumps(dict(n), ensure_ascii=False)
        except (OSError, ValueError, sqlite3.Error) as e:
            n, summ = Counter(), f"실패({type(e).__name__})"
        conn.execute("INSERT OR REPLACE INTO my_lists_files (name, mtime, at, summary) VALUES (?,?,?,?)",
                     (f.name, mt, datetime.now(KST).isoformat(timespec="seconds"), summ))
        conn.commit()
        tot.update(n)
    return tot


def follows(conn, platform):
    """취향 지문용: {@핸들: 무게} — 팔로잉 0.6 · 좋아요 0.75(2개↑ 0.9) · 즐겨찾기 0.9 · YouTube 새 구독 0.3(TikTok 12/7 분석 문서와 같은 무게)"""
    try:
        rows = conn.execute("SELECT handle, kind, n FROM my_follow WHERE platform=?", (platform,)).fetchall()
    except sqlite3.Error:
        return {}
    out = {}
    for h, kind, n in rows:
        if kind == "base":  # 첫 회차 전체 기록(지인 위주) — 취향 무게에 넣지 않음(12/16)
            continue
        w = {"follow": 0.6, "sub": 0.3, "fav": 0.9}.get(kind) or (0.9 if (n or 0) >= 2 else 0.75)
        out[h] = max(out.get(h, 0), w)
    return out


if __name__ == "__main__":
    import sys
    c = sqlite3.connect(HERE / "data" / "tracker.db", timeout=60)
    if len(sys.argv) > 1:
        print(dict(ingest_file(c, sys.argv[1])))
        c.commit()
    else:
        print(dict(ingest(c)))
