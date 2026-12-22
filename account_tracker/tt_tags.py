"""TikTok '넓게 모으기' — 로그인된 내장 브라우저에서 해시태그 영상 목록 받기 (2026-12-08 · 총괄 · 사용자 지시 · 비용 0)

흐름(사용자가 계정 추적 세션에 'TikTok 모아줘' 한 줄 → Claude 가 실행 · 주 1~2번):
 1) `python3 tt_tags.py start` → 이번 한 번만 쓰는 받기 키(3시간 · logs/tt_ingest.key · 파일 권한 600)와 태그 목록을 출력
 2) 내장 브라우저(팀 계정 로그인)의 tiktok.com 페이지 안에서 tt_collect.js 를 태그마다 실행 →
    `/api/challenge/detail/` → challenge id → `/api/challenge/item_list/`(30개씩 · 태그당 PAGES 쪽) · 요청 사이 4~8초 · 한 번에 100요청 이하
    403 · 확인(캡차) · 로그인 요구가 한 번이라도 나오면 바로 멈추고 알림(우회 · 캡차 풀기 X)
 3) 모은 것은 대화로 옮기지 않고, 그 페이지에서 폼 POST 로 맥 서버 `http://127.0.0.1:8790/api/tt_ingest` 에 바로 보냄
    (TikTok 페이지 CSP 가 fetch 를 막아서 폼 전송 · 받는 쪽은 127.0.0.1 직접 접속 · Funnel 거친 요청 거절 · Origin tiktok.com 만 · 키 · 크기 제한)
 4) `python3 tt_tags.py done [막힌 까닭]` → 키 지우기 · 마지막 실행 기록 · 화면 자료 다시 만들기
저장: 영상마다 처음 본 때 · 마지막 확인 · 조회수/좋아요/댓글/공유 최댓값 · 어느 태그에서 왔는지.
"""
import hmac
import json
import os
import re
import secrets
import sqlite3
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
DB = HERE / "data" / "tracker.db"
KEYF = HERE / "logs" / "tt_ingest.key"
SEED = HERE.parent / "market_ext" / "우리분야_해시태그.md"
KW_HISTORY = HERE.parent / "data" / "keyword_rank" / "history.json"
KST = timezone(timedelta(hours=9))
KEY_HOURS = 3
WINDOW_HOURS = 1  # 키 없는 창(open-alltime) 기본 1시간(12/14 · 총괄 승인 · 필요하면 다시 열기)
SEED_MAX = 15       # 우리 분야(씨앗 우선 1 · TikTok 에 쓸 수 있는 것)
KW_MAX = 5          # 키워드 랭킹의 뜨는 태그(5개국 · 겹치는 것 빼고)
PAGES = 3           # 태그당 쪽 수(30개씩)
MAX_ITEMS = 120     # 한 번 받을 때 태그당 영상 수 상한
MAX_BODY = 3 * 1024 * 1024
TAG_RE = re.compile(r"[0-9A-Za-z_À-ɏЀ-ӿ぀-ヿ㐀-鿿가-힣]{2,60}")
NAME_RE = re.compile(r"[A-Za-z0-9._]{1,40}")
KEY_RE = re.compile(r"[0-9a-f]{48}")
ID_RE = re.compile(r"[0-9]{1,25}")
SKIP = {"fyp", "foryou", "foryoupage", "viral", "shorts", "funny", "trending", "explore", "reels", "tiktok", "xyzbca"}


def now_kst():
    return datetime.now(KST)


def ensure_tables(conn):
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS tt_tag (tag TEXT PRIMARY KEY, cid TEXT, src TEXT, prio INTEGER, last_ok TEXT, n INTEGER, error TEXT);
    CREATE TABLE IF NOT EXISTS tt_tag_video (
        video_id TEXT PRIMARY KEY, author TEXT, title TEXT, url TEXT, published TEXT, tags TEXT,
        first_seen TEXT, last_seen TEXT, views_max INTEGER, likes_max INTEGER, comments_max INTEGER, shares_max INTEGER);
    CREATE TABLE IF NOT EXISTS tt_tag_meta (k TEXT PRIMARY KEY, v TEXT);
    """)
    have = {r[1] for r in conn.execute("PRAGMA table_info(tt_tag_video)")}
    for col, typ in (("saves_max", "INTEGER"), ("music", "TEXT"), ("pos", "INTEGER"), ("detail_at", "TEXT")):
        if col not in have:  # 화면 카드 방식(12/8) 에서 더한 칸 · 기존 줄은 그대로
            conn.execute(f"ALTER TABLE tt_tag_video ADD COLUMN {col} {typ}")
    conn.commit()


def norm(t):
    t = (t if isinstance(t, str) else "").strip().lstrip("#").lower()
    return t if TAG_RE.fullmatch(t) and t not in SKIP else ""


def seeds():
    out = []
    try:
        text = SEED.read_text(encoding="utf-8")
    except OSError:
        return out
    for ln in text.splitlines():
        c = [x.strip() for x in ln.strip().strip("|").split("|")]
        if len(c) >= 4 and c[0].startswith("#") and c[-1] == "1" and c[1] in ("둘 다", "TikTok"):
            t = norm(c[0])
            if t and t not in [x[0] for x in out]:
                out.append((t, "seed", 1))
    return out[:SEED_MAX]


def rising():
    """키워드 랭킹 최근 스냅숏의 TikTok 목록(KR 먼저)에서 rising · peaking 태그를 나라마다 번갈아"""
    try:
        snaps = json.loads(KW_HISTORY.read_text(encoding="utf-8")).get("snapshots") or []
    except (OSError, ValueError):
        return []
    lists = (snaps[-1].get("lists") or {}) if snaps else {}
    order = sorted([k for k in lists if k.startswith("tiktok")], key=lambda k: (k != "tiktok:KR", k))
    out = []
    for i in range(10):
        for k in order:
            row = (lists.get(k) or [])[i:i + 1]
            if row and row[0].get("stage") in ("rising", "peaking"):
                t = norm(row[0].get("key") or row[0].get("title"))
                if t and t not in [y[0] for y in out]:
                    out.append((t, "keyword", 2))
            if len(out) >= KW_MAX:
                return out
    return out


def targets():
    out, seen = [], set()
    for t, src, p in seeds() + rising():
        if t not in seen:
            seen.add(t)
            out.append((t, src, p))
    return out


# ── 받기 키 ──
def new_key(kind="tags"):
    """kind = "tags"(해시태그 넓게 모으기) · "alltime"(전체 기간 받기) — 키마다 받을 수 있는 묶음이 달라요(12/8 보안 점검)"""
    KEYF.parent.mkdir(exist_ok=True)
    k = secrets.token_hex(24)
    exp = int(time.time()) + KEY_HOURS * 3600
    fd = os.open(KEYF, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"key": k, "exp": exp, "kind": kind}, f)
    return k, exp


def open_window(kind="alltime"):
    """키 없는 받기 창(12/14 · 총괄 · 비서가 키 파일을 읽지 않게): 맥 Bash 로만 열고 1시간(WINDOW_HOURS) · 전체 기간 묶음만.
    키 대신 서버의 다른 확인(이 맥 127.0.0.1 직접 · Funnel 거절 · Origin www.tiktok.com · 크기 · 하루 5,000줄)으로 받아요. 키 파일과 같은 자리라 한 번에 하나."""
    KEYF.parent.mkdir(exist_ok=True)
    exp = int(time.time()) + WINDOW_HOURS * 3600
    fd = os.open(KEYF, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"key": None, "open": True, "exp": exp, "kind": kind}, f)
    return exp


def window_open():
    """키 없는 창이 열려 있나(전체 기간 묶음만 · 파일의 exp 안 · 기본 1시간)"""
    try:
        d = json.loads(KEYF.read_text())
    except (OSError, ValueError):
        return False
    return isinstance(d, dict) and d.get("open") is True and d.get("kind") == "alltime" and int(d.get("exp") or 0) >= time.time()


def key_kind():
    try:
        return str(json.loads(KEYF.read_text()).get("kind") or "tags")
    except (OSError, ValueError, AttributeError):
        return ""


def key_ok(k):
    try:
        d = json.loads(KEYF.read_text())
    except (OSError, ValueError):
        return False
    if not isinstance(k, str) or not KEY_RE.fullmatch(k) or int(d.get("exp") or 0) < time.time():
        return False
    return hmac.compare_digest(k.encode(), str(d.get("key") or "").encode())


def drop_key():
    try:
        KEYF.unlink()
    except OSError:
        pass


# ── 받기(server.py 가 부름) ──
def _int(x):
    try:
        v = int(str(x).strip())
        return v if 0 <= v < 10**13 else None
    except (TypeError, ValueError):
        return None


def _music(x):
    m = " ".join(str(x or "").split())[:100]
    return m if m and not any(c in m for c in "<>") else ""


def ingest(payload):
    """payload = {"tag": str, "cid": str, "detail": bool, "items": [{id, author, desc, create, views, likes, comments, shares, saves, music, pos}]} 또는 그 목록
    → (받은 영상 수, 태그 수). 값은 모두 다시 거름(숫자 · 이름 · 길이).
    화면 카드 방식(12/8 · 사용자 선택): 태그 페이지 카드 = id · 작성자 · 설명 · 자리(pos) / 영상 페이지(detail) = 좋아요 · 댓글 · 저장 · 공유 · 음원.
    detail 묶음은 태그 기록(tt_tag)을 건드리지 않고 그 영상 숫자만 더해요."""
    batches = payload if isinstance(payload, list) else [payload]
    if len(batches) > 40:
        raise ValueError("태그가 너무 많아요")
    conn = sqlite3.connect(DB, timeout=30)
    try:
        ensure_tables(conn)
        stamp = now_kst().strftime("%Y-%m-%dT%H:%M")
        n = tags = 0
        kind = key_kind()
        for b in batches:
            if not isinstance(b, dict):
                continue
            if (b.get("kind") == "alltime") != (kind == "alltime"):  # 전체 기간 키로는 전체 기간 묶음만 · 태그 키로는 태그 묶음만
                continue
            if b.get("kind") == "alltime":  # ① TOP 전체 기간(12/8 · 비서 2 · 프로필 '인기' 탭 · 애니·게임 태그 쪽 위 영상) → alltime.at_videos
                items = b.get("items")
                if isinstance(items, list):
                    import alltime
                    got = alltime.ingest_tt(conn, items[:500], str(b.get("src") or ""))
                    n += got
                continue
            tag = norm(b.get("tag"))
            items = b.get("items")
            if not tag or not isinstance(items, list):
                continue
            cid = str(b.get("cid") or "")
            detail = b.get("detail") is True
            tags += 0 if detail else 1
            got = 0
            for it in items[:MAX_ITEMS]:
                if not isinstance(it, dict):
                    continue
                vid, author = str(it.get("id") or ""), str(it.get("author") or "")
                if not ID_RE.fullmatch(vid) or not NAME_RE.fullmatch(author):
                    continue
                ct = _int(it.get("create"))
                pub = datetime.fromtimestamp(ct, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if ct and 1.4e9 < ct < 4.1e9 else ""
                desc = " ".join(str(it.get("desc") or "").split())[:300]
                url = f"https://www.tiktok.com/@{author}/video/{vid}"
                v, lk, cm, sh, sv, pos = (_int(it.get(k)) for k in ("views", "likes", "comments", "shares", "saves", "pos"))
                mu = _music(it.get("music"))
                dat = None
                row = conn.execute("SELECT tags FROM tt_tag_video WHERE video_id=?", (vid,)).fetchone()
                if detail:  # 영상 페이지 숫자만 더함 · 작성자 · 주소 · 태그는 태그 페이지 카드 것을 그대로 · 모르는 영상은 건너뜀
                    if row:
                        conn.execute("""UPDATE tt_tag_video SET last_seen=?, likes_max=MAX(COALESCE(likes_max,0), COALESCE(?,0)),
                            comments_max=MAX(COALESCE(comments_max,0), COALESCE(?,0)), shares_max=MAX(COALESCE(shares_max,0), COALESCE(?,0)),
                            saves_max=MAX(COALESCE(saves_max,0), COALESCE(?,0)), music=COALESCE(NULLIF(?, ''), music), detail_at=? WHERE video_id=?""",
                                     (stamp, lk, cm, sh, sv, mu, stamp, vid))
                        got += 1
                    continue
                if row:
                    tl = row[0].split(",") if row[0] else []
                    if tag not in tl:
                        tl.append(tag)
                    conn.execute("""UPDATE tt_tag_video SET author=?, title=COALESCE(NULLIF(?, ''), title), url=?, published=COALESCE(NULLIF(?, ''), published),
                        tags=?, last_seen=?, views_max=MAX(COALESCE(views_max,0), COALESCE(?,0)), likes_max=MAX(COALESCE(likes_max,0), COALESCE(?,0)),
                        comments_max=MAX(COALESCE(comments_max,0), COALESCE(?,0)), shares_max=MAX(COALESCE(shares_max,0), COALESCE(?,0)),
                        saves_max=MAX(COALESCE(saves_max,0), COALESCE(?,0)), music=COALESCE(NULLIF(?, ''), music),
                        pos=CASE WHEN ? IS NULL THEN pos WHEN pos IS NULL OR ? < pos THEN ? ELSE pos END, detail_at=COALESCE(?, detail_at) WHERE video_id=?""",
                                 (author, desc, url, pub, ",".join(tl[:12]), stamp, v, lk, cm, sh, sv, mu, pos, pos, pos, dat, vid))
                else:
                    conn.execute("""INSERT INTO tt_tag_video (video_id, author, title, url, published, tags, first_seen, last_seen, views_max, likes_max, comments_max, shares_max,
                        saves_max, music, pos, detail_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (vid, author, desc, url, pub, tag, stamp, stamp, v, lk, cm, sh, sv, mu, pos, dat))
                got += 1
            if detail:
                n += got
                continue
            conn.execute("""INSERT INTO tt_tag (tag, cid, last_ok, n) VALUES (?,?,?,?)
                ON CONFLICT(tag) DO UPDATE SET cid=COALESCE(NULLIF(excluded.cid, ''), cid), last_ok=excluded.last_ok, n=excluded.n, error=NULL""",
                         (tag, cid if ID_RE.fullmatch(cid) else "", stamp[:10], got))
            n += got
        conn.commit()
        return n, tags
    finally:
        conn.close()


# ── 화면 자료(wide.py 가 부름) ──
def _month(pub):
    try:
        return datetime.fromisoformat(pub.replace("Z", "+00:00")).astimezone(KST).strftime("%Y-%m")
    except (ValueError, AttributeError):
        return None


def wide_rows(conn, keep=300):
    seed = {r[0] for r in conn.execute("SELECT tag FROM tt_tag WHERE src='seed'")}
    own = set()
    try:
        own = {r[0].lower() for r in conn.execute("SELECT handle FROM tt_accounts WHERE own=1")}
    except sqlite3.Error:
        pass
    by = {}
    try:
        rows = conn.execute("""SELECT video_id, author, title, url, published, tags, views_max, likes_max, comments_max, shares_max, saves_max, music, pos, detail_at, last_seen
               FROM tt_tag_video""").fetchall()
    except sqlite3.OperationalError:  # 새 칸이 아직 없을 때(받기 전) · 읽기 쪽에서는 표를 고치지 않음
        rows = [r[:9] + (0, 0, "", None, None, r[9]) for r in conn.execute(
            "SELECT video_id, author, title, url, published, tags, views_max, likes_max, comments_max, last_seen FROM tt_tag_video")]
    for vid, author, title, url, pub, tags, v, lk, cm, sh, sv, mu, pos, dat, last in rows:
        m = _month(pub)
        if not m or not (url or "").startswith("https://www.tiktok.com/"):
            continue
        tl = [t for t in (tags or "").split(",") if t]
        t = " ".join((title or "").split())
        by.setdefault(m, []).append({"id": vid, "author": author, "title": t[:100] + ("…" if len(t) > 100 else ""), "url": url, "published": pub,
                                     "views": v or 0, "likes": lk or 0, "comments": cm or 0, "shares": sh or 0, "saves": sv or 0, "music": mu or "",
                                     "pos": pos, "detail": bool(dat), "tags": tl[:6], "seed": any(x in seed for x in tl),
                                     "own": (author or "").lower() in own, "checked": last})
    for m in by:  # 화면에 조회수가 안 나와서(12/8) 좋아요 순 · 상세를 못 본 것은 태그 페이지 자리 순으로 뒤에
        by[m].sort(key=lambda x: (-x["views"], -x["likes"], x["pos"] if x["pos"] is not None else 9999))
        by[m] = by[m][:keep]
    return by


def status(conn):
    try:
        ensure_tables(conn)
        meta = dict(conn.execute("SELECT k, v FROM tt_tag_meta").fetchall())
        rows = conn.execute("SELECT tag, src, last_ok, n, error FROM tt_tag ORDER BY prio, tag").fetchall()
        return {"tags": [{"tag": r[0], "src": r[1], "last_ok": r[2], "n": r[3], "error": r[4]} for r in rows],
                "videos": conn.execute("SELECT COUNT(*) FROM tt_tag_video").fetchone()[0],
                "last_run": meta.get("last_run"), "blocked": meta.get("blocked") or None}
    except Exception:
        return None


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    conn = sqlite3.connect(DB, timeout=30)
    ensure_tables(conn)
    if cmd == "start":
        tg = targets()
        for t, src, p in tg:
            conn.execute("INSERT INTO tt_tag (tag, src, prio) VALUES (?,?,?) ON CONFLICT(tag) DO UPDATE SET src=excluded.src, prio=excluded.prio", (t, src, p))
        conn.commit()
        k, exp = new_key()
        cids = dict(conn.execute("SELECT tag, cid FROM tt_tag WHERE cid IS NOT NULL AND cid != ''").fetchall())
        print(json.dumps({"key": k, "until": datetime.fromtimestamp(exp, KST).strftime("%H:%M"), "pages": PAGES,
                          "tags": [{"tag": t, "src": s, "cid": cids.get(t, "")} for t, s, _p in tg]}, ensure_ascii=False))
    elif cmd == "done":
        drop_key()
        why = " ".join(sys.argv[2:])[:200]
        conn.execute("INSERT OR REPLACE INTO tt_tag_meta (k, v) VALUES ('last_run', ?)", (now_kst().strftime("%Y-%m-%d %H:%M"),))
        conn.execute("INSERT OR REPLACE INTO tt_tag_meta (k, v) VALUES ('blocked', ?)", (why,))
        conn.commit()
        st = status(conn)
        print(json.dumps({"videos": st["videos"], "tags_ok": sum(1 for t in st["tags"] if t["last_ok"]), "blocked": st["blocked"]}, ensure_ascii=False))
    elif cmd == "start-alltime":  # 전체 기간 받기만(태그 목록 · 태그 기록은 안 건드림 · 3시간 · 이 키로는 전체 기간 묶음만)
        k, exp = new_key("alltime")
        print(json.dumps({"key": k, "until": datetime.fromtimestamp(exp, KST).strftime("%H:%M"), "kind": "alltime"}, ensure_ascii=False))
    elif cmd == "open-alltime":  # 키 없는 창(12/14) · 1시간 · 전체 기간 묶음만 · 키 값이 어디에도 안 나옴
        exp = open_window("alltime")
        print(json.dumps({"open": True, "until": datetime.fromtimestamp(exp, KST).strftime("%H:%M"), "kind": "alltime"}, ensure_ascii=False))
    elif cmd == "close-alltime":  # 키 없는 창 · 키를 바로 닫기만(12/14 · 총괄 · 다 보냈으면 1시간을 채우지 않고 닫음 · 장르 · 내보내기는 done-alltime)
        was = window_open()
        drop_key()
        print(json.dumps({"closed": True, "was_open": was, "open_now": window_open()}, ensure_ascii=False))
    elif cmd == "done-alltime":  # 키 지우고 장르 · 내보내기(다음 보기 사본 30분 회차에 alltime.enc)
        drop_key()
        import alltime
        alltime.ensure(conn)
        alltime.classify(conn)
        print(json.dumps({"export": alltime.export(conn), "tiktok": alltime.progress(conn)["tiktok"]}, ensure_ascii=False))
    else:
        print("쓰는 법: python3 tt_tags.py start | done [막힌 까닭] | start-alltime | open-alltime | close-alltime | done-alltime")


if __name__ == "__main__":
    main()
