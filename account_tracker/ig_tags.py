"""Instagram '넓게 모으기' — 공식 해시태그 검색 (2026-12-08 · 총괄 · 사용자 지시 · Meta Graph API · 무료 · 맥 자동)

- 대상 태그: 씨앗 `market_ext/우리분야_해시태그.md`(읽기만) 의 우선 1 중 Instagram 에 쓸 수 있는 것(약 12개 · 고정)
  + 키워드 랭킹(`data/keyword_rank/history.json` · 읽기만)의 최근 뜨는 태그 몇 개(KW_MAX).
- 한도: Meta 는 7일 동안 서로 다른 해시태그 30개까지 → 여기서는 **WEEK_MAX(25)** 안에서만. 쓴 태그 · 날짜는 ig_tag_use 에 남겨서
  지난 7일에 쓴 서로 다른 태그 수를 셈(이미 쓴 태그는 다시 봐도 한도를 더 쓰지 않음 · 새 태그만 남은 몫 안에서).
- 호출: 태그마다 하루 한 번 · top_media 최대 TOP_PAGES 쪽 + recent_media 1쪽(50개씩) · 태그 id 는 한 번 찾으면 저장해 다시 씀.
  기존 08:50 · 12:50 · 16:50 실행에 나눠 붙임(한 번에 RUN_TAGS 태그까지 · 응답의 사용률이 80% 넘으면 멈춤 · 남은 것은 다음 실행).
- 저장: 게시물마다 처음 본 때 · 마지막 확인 · 좋아요/댓글 최댓값 · 어느 태그에서 왔는지. 조회수는 Meta 가 주지 않아요(좋아요+댓글 기준).
  계정 이름도 주지 않아서, 우리 팀 게시물은 이미 모은 우리 팀 게시물 id(ig_media)와 맞춰 표시해요.
"""
import json
import re
import time
from datetime import datetime, timedelta

import instagram
import thumbs

HERE = instagram.HERE
SEED = HERE.parent / "market_ext" / "우리분야_해시태그.md"
KW_HISTORY = HERE.parent / "data" / "keyword_rank" / "history.json"
WEEK_MAX = 28        # 7일 동안 서로 다른 태그(Meta 상한 30 · 여유 2 · 12/8 키워드 IG 주제 그림 몫으로 25 → 28 · 총괄)
TOPIC_N = 10         # 키워드 IG 주제 목록 위쪽 몇 개(그림이 아직 없는 것만 · 한 번 읽으면 끝)
KW_MAX = 5           # 키워드 랭킹에서 더하는 뜨는 태그
RUN_TAGS = 9         # 한 번 실행에 볼 태그 수(하루 3번 → 27)
TOP_PAGES = 2        # 인기 게시물 쪽 수(50개씩)
LIMIT = 50
PAUSE = 1.0
FIELDS = "id,caption,media_type,like_count,comments_count,timestamp,permalink,media_url"  # media_url: 사진 · 묶음만 그림(영상은 영상 파일이라 안 씀 · 해시태그 자료엔 thumbnail_url 칸이 없음)
TAG_RE = re.compile(r"[0-9A-Za-z_À-ɏ぀-ヿ㐀-鿿가-힣]{2,60}")
SKIP = {"fyp", "foryou", "foryoupage", "viral", "shorts", "funny", "trending", "explore", "reels", "tiktok", "instagram"}


def ensure_tables(conn):
    instagram.ensure_tables(conn)
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS ig_tag (tag TEXT PRIMARY KEY, tag_id TEXT, src TEXT, prio INTEGER, last_try TEXT, last_ok TEXT, n_top INTEGER, n_recent INTEGER, error TEXT);
    CREATE TABLE IF NOT EXISTS ig_tag_use (tag TEXT, day TEXT, PRIMARY KEY (tag, day));
    CREATE TABLE IF NOT EXISTS ig_tag_media (
        media_id TEXT PRIMARY KEY, tags TEXT, caption TEXT, media_type TEXT, url TEXT, published TEXT,
        first_seen TEXT, last_seen TEXT, likes_max INTEGER, comments_max INTEGER, in_top INTEGER DEFAULT 0);
    """)
    instagram.add_cols(conn, "ig_tag_media")
    conn.commit()


def norm(t):
    t = (t or "").strip().lstrip("#").lower()
    return t if TAG_RE.fullmatch(t) and t not in SKIP else ""


def seeds():
    """씨앗 표에서 Instagram 에 쓸 수 있는(둘 다 · IG) 우선 1 태그 → [(tag, 'seed', 1)]"""
    out = []
    try:
        text = SEED.read_text(encoding="utf-8")
    except OSError:
        return out
    for ln in text.splitlines():
        c = [x.strip() for x in ln.strip().strip("|").split("|")]
        if len(c) >= 4 and c[0].startswith("#") and c[-1] == "1" and c[1] in ("둘 다", "IG"):
            t = norm(c[0])
            if t and t not in [x[0] for x in out]:
                out.append((t, "seed", 1))
    return out


def rising():
    """키워드 랭킹 최근 스냅숏에서 뜨는 태그(rising · peaking · Instagram 목록) 몇 개 → [(tag, 'keyword', 2)]"""
    try:
        snaps = json.loads(KW_HISTORY.read_text(encoding="utf-8")).get("snapshots") or []
    except (OSError, ValueError):
        return []
    if not snaps:
        return []
    lists = snaps[-1].get("lists") or {}
    order = [k for k in lists if k.startswith("tiktok:KR")] + \
            [k for k in lists if k.startswith("tiktok") and not k.startswith("tiktok:KR")]
    out = []
    for i in range(10):  # 목록마다 순위대로 번갈아(한 목록에 쏠리지 않게)
        for k in order:
            row = (lists.get(k) or [])[i:i + 1]
            if not row:
                continue
            x = row[0]
            if k.startswith("tiktok") and x.get("stage") not in ("rising", "peaking"):
                continue
            t = norm(x.get("key") or x.get("title"))
            if t and t not in [y[0] for y in out]:
                out.append((t, "keyword", 3))
            if len(out) >= KW_MAX:
                return out
    return out


def topics(conn=None):
    """키워드 IG 주제(history.json 마지막 스냅숏 instagram 목록 · 화면 'IG 주제' 10개 · 12/8 총괄) 중 아직 그림 있는 게시물이 없는 것
    → [(tag, 'topic', 2)] · 순위 차례. 한 번 읽어 그림이 생기면 빠짐(7일 몫을 아낌). 키워드 list_thumbs 가 ig_tag_media(tags)에서 그림을 가져감."""
    try:
        snaps = json.loads(KW_HISTORY.read_text(encoding="utf-8")).get("snapshots") or []
    except (OSError, ValueError):
        return []
    lists = (snaps[-1].get("lists") or {}) if snaps else {}
    rows = []
    for k, v in lists.items():
        if k.startswith("instagram") and isinstance(v, list):
            rows += [x for x in v if isinstance(x, dict)]
    rows.sort(key=lambda x: x.get("rank") or 999)
    out = []
    for x in rows:
        t = norm(x.get("key") or x.get("title"))
        if not t or t in [y[0] for y in out]:
            continue
        if conn is not None:
            try:
                if conn.execute("SELECT 1 FROM ig_tag_media WHERE thumb_file IS NOT NULL AND (',' || tags || ',') LIKE ? LIMIT 1",
                                (f"%,{t},%",)).fetchone():
                    continue
            except Exception:  # noqa: BLE001
                pass
        out.append((t, "topic", 2))
        if len(out) >= TOPIC_N:
            break
    return out


TASTE_MAX = 12   # 취향 지문 위쪽 태그 몇 개까지(12/8 · 총괄 · 사용자 지시 ⑤)


def taste_tags():
    """취향 지문(taste_profile.json) 위쪽 태그 → {tag: 무게}"""
    try:
        import taste
        prof = taste.load_profile() or {}
    except Exception:
        return {}
    out = {}
    for t, w in (prof.get("tags") or {}).items():
        t = norm(t)
        if t and t not in out:
            out[t] = w
        if len(out) >= TASTE_MAX:
            break
    return out


def targets(conn=None):
    """씨앗(우선 1) ∪ 취향 지문 위쪽 → 지문 무게 순(지문에 없는 씨앗은 그 뒤) → 키워드 IG 주제(그림 없는 것) → 키워드 랭킹 뜨는 TikTok 태그.
    7일 WEEK_MAX 안에서 앞에서부터 써요(씨앗 · 취향 약 21 + 나머지 몫은 IG 주제가 먼저)."""
    tw = taste_tags()
    base, seen = [], set()
    for t, src, p in seeds() + [(t, "taste", 1) for t in tw]:
        if t not in seen:
            seen.add(t)
            base.append((t, src, p))
    base.sort(key=lambda x: -tw.get(x[0], -1))
    out = list(base)
    for t, src, p in topics(conn) + rising():
        if t not in seen:
            seen.add(t)
            out.append((t, src, p))
    return out


def week_used(conn, day):
    since = (datetime.strptime(day, "%Y-%m-%d") - timedelta(days=6)).strftime("%Y-%m-%d")
    return {r[0] for r in conn.execute("SELECT DISTINCT tag FROM ig_tag_use WHERE day >= ?", (since,))}


def _save(conn, tag, items, top, day, now):
    n, jobs = 0, []
    for m in items:
        mid = str(m.get("id") or "")
        if not mid.isdigit():
            continue
        url = m.get("permalink") or ""
        if not url.startswith("https://www.instagram.com/"):
            url = ""
        cap = (m.get("caption") or "").strip()[:300]
        likes, comments = m.get("like_count"), m.get("comments_count")
        th = instagram.thumb_of({"media_type": m.get("media_type"), "media_url": m.get("media_url")})
        if th and top:  # 그림 파일은 인기 게시물만(받는 양 줄이기)
            jobs.append(("ig", mid, th))
        row = conn.execute("SELECT tags FROM ig_tag_media WHERE media_id=?", (mid,)).fetchone()
        if row:
            tags = row[0].split(",") if row[0] else []
            if tag not in tags:
                tags.append(tag)
            conn.execute("""UPDATE ig_tag_media SET tags=?, caption=COALESCE(NULLIF(?, ''), caption), url=COALESCE(NULLIF(?, ''), url),
                last_seen=?, likes_max=MAX(COALESCE(likes_max, 0), COALESCE(?, 0)), comments_max=MAX(COALESCE(comments_max, 0), COALESCE(?, 0)),
                in_top=MAX(in_top, ?), thumb=COALESCE(?, thumb) WHERE media_id=?""", (",".join(tags[:12]), cap, url, now, likes, comments, int(top), th, mid))
        else:
            conn.execute("""INSERT INTO ig_tag_media (media_id, tags, caption, media_type, url, published, first_seen, last_seen, likes_max, comments_max, in_top, thumb)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""", (mid, tag, cap, m.get("media_type") or "", url, m.get("timestamp") or "", now, now, likes, comments, int(top), th))
        n += 1
    conn.commit()
    for mid, r in thumbs.fetch_many(jobs, limit=60).items():
        conn.execute("UPDATE ig_tag_media SET thumb_file=? WHERE media_id=?", (r, mid))
    return n


def _page(path, q):
    """큰 태그(#roblox 등)는 50개를 한 번에 달라면 'reduce the amount of data' 오류 → 25 · 10 으로 줄여 다시"""
    for lim in (LIMIT, 25, 10):
        try:
            return instagram._get(path, dict(q, limit=lim))
        except RuntimeError as e:
            if "reduce the amount" not in str(e) or lim == 10:
                raise
            time.sleep(PAUSE)


def collect(conn, log=print, only=None):
    """하루 한 번 태그마다(한 실행에 RUN_TAGS 까지 · 7일 WEEK_MAX 안). 반환 {done, skipped, over, failed, used, stop}"""
    ensure_tables(conn)
    env = instagram._env()
    uid, tok = env.get("IG_USER_ID"), env.get("IG_PAGE_TOKEN")
    out = {"done": [], "skipped": 0, "over": [], "failed": [], "used": 0, "stop": ""}
    if instagram.paused():  # 12/14 총괄: 쉬는 중이면 태그 몫도 쓰지 않고 바로 끝
        out["stop"] = instagram.PAUSE_NOTE
        return out
    if not uid or not tok:
        out["stop"] = "IG 열쇠 없음"
        return out
    day, now = instagram.today(), datetime.now(instagram.KST).strftime("%Y-%m-%dT%H:%M")
    used = week_used(conn, day)
    tg = [x for x in targets(conn) if not only or x[1] == only]
    for t, src, p in tg:
        conn.execute("""INSERT INTO ig_tag (tag, src, prio) VALUES (?,?,?)
            ON CONFLICT(tag) DO UPDATE SET src=excluded.src, prio=excluded.prio""", (t, src, p))
    conn.commit()
    todo = []
    # 씨앗 · 취향(우선 1) 중 이번 주 아직 안 쓴 것의 자리는 남겨 둠(IG 주제 · 뜨는 태그가 먼저 다 쓰지 않게)
    reserve = len({t for t, src, p in targets(conn) if p == 1 and t not in used})
    for t, src, p in sorted(tg, key=lambda x: x[1] != "topic"):  # IG 주제(한 번만 읽으면 끝)를 먼저
        last = conn.execute("SELECT last_try FROM ig_tag WHERE tag=?", (t,)).fetchone()
        if last and last[0] == day:
            out["skipped"] += 1
            continue
        if p == 1 and t not in used:
            reserve -= 1
        if t not in used and len(used) >= WEEK_MAX - (0 if p == 1 else max(reserve, 0)):
            out["over"].append(t)  # 이번 주 새 태그 몫이 다 참 → 다음 주
            continue
        todo.append((t, src, p))
        if t not in used:
            used.add(t)
    out["used"] = len(used)
    for t, src, p in todo[:RUN_TAGS]:
        conn.execute("UPDATE ig_tag SET last_try=? WHERE tag=?", (day, t))
        conn.execute("INSERT OR IGNORE INTO ig_tag_use (tag, day) VALUES (?, ?)", (t, day))  # 한도는 '찾기'를 부를 때 쓰임
        conn.commit()
        tid = None
        try:
            tid = (conn.execute("SELECT tag_id FROM ig_tag WHERE tag=?", (t,)).fetchone() or [None])[0]
            if not tid:
                d, usage = instagram._get("ig_hashtag_search", {"user_id": uid, "q": t, "access_token": tok})
                tid = str(((d.get("data") or [{}])[0]).get("id") or "")
                if not tid.isdigit():
                    raise RuntimeError("해시태그를 찾지 못했어요")
                conn.execute("UPDATE ig_tag SET tag_id=? WHERE tag=?", (tid, t))
                time.sleep(PAUSE)
            n_top = n_rec = 0
            after = None
            for _ in range(TOP_PAGES):
                q = {"user_id": uid, "fields": FIELDS, "access_token": tok}
                if after:
                    q["after"] = after
                d, usage = _page(f"{tid}/top_media", q)
                n_top += _save(conn, t, d.get("data") or [], True, day, now)
                after = ((d.get("paging") or {}).get("cursors") or {}).get("after") if (d.get("paging") or {}).get("next") else None
                time.sleep(PAUSE)
                if not after or usage >= instagram.USAGE_STOP:
                    break
            if usage < instagram.USAGE_STOP:
                d, usage = _page(f"{tid}/recent_media", {"user_id": uid, "fields": FIELDS, "access_token": tok})
                n_rec = _save(conn, t, d.get("data") or [], False, day, now)
                time.sleep(PAUSE)
            conn.execute("UPDATE ig_tag SET last_ok=?, n_top=?, n_recent=?, error=NULL WHERE tag=?", (day, n_top, n_rec, t))
            conn.commit()
            out["done"].append((t, n_top, n_rec))
            if usage >= instagram.USAGE_STOP:
                out["stop"] = f"호출 한도 {usage}%"
                break
        except Exception as e:
            msg = instagram.scrub(str(e))[:160]
            conn.execute("UPDATE ig_tag SET error=?, last_try=NULL WHERE tag=?", (msg, t))  # 다음 실행에 다시(하루 3번까지)
            if not tid and (msg.startswith("연결 실패") or "access blocked" in msg or "쉬는 중" in msg):
                # 접속부터 실패('찾기'가 Meta 에 닿지 못함 · 읽다가 끊긴 '연결 끊김'은 닿았을 수 있어 그대로 셈) → 이번 주 몫(7일 30개)으로 세지 않음(12/8)
                conn.execute("DELETE FROM ig_tag_use WHERE tag=? AND day=?", (t, day))
            conn.commit()
            out["failed"].append((t, msg))
            if "한도" in msg or "열쇠" in msg or instagram.net_fail(msg):  # 끊김이면 남은 태그는 다음 회차에(헛되이 쓰지 않게)
                out["stop"] = msg
                break
    log(f"  Instagram 해시태그: 오늘 {len(out['done'])}개 · 이미 함 {out['skipped']} · 실패 {len(out['failed'])} · 이번 주 쓴 태그 {out['used']}/{WEEK_MAX}"
        + (f" · 주 한도로 미룸 {len(out['over'])}" if out["over"] else "") + (f" · 멈춤({out['stop']})" if out["stop"] else ""))
    return out


def own_ids(conn):
    try:
        return {r[0] for r in conn.execute("SELECT m.media_id FROM ig_media m JOIN ig_accounts a ON a.handle=m.handle WHERE a.own=1")}
    except Exception:
        return set()


def status(conn):
    try:
        ensure_tables(conn)
        day = instagram.today()
        rows = conn.execute("SELECT tag, src, last_ok, n_top, n_recent, error FROM ig_tag ORDER BY prio, tag").fetchall()
        total = conn.execute("SELECT COUNT(*) FROM ig_tag_media").fetchone()[0]
        return {"tags": [{"tag": r[0], "src": r[1], "last_ok": r[2], "top": r[3], "recent": r[4], "error": r[5]} for r in rows],
                "week_used": len(week_used(conn, day)), "week_max": WEEK_MAX, "posts": total}
    except Exception:
        return None


if __name__ == "__main__":  # python3 -B ig_tags.py --topics : IG 주제(그림 없는 것)만 지금 한 번(7일 몫 안)
    import sys
    import sqlite3
    c = sqlite3.connect(HERE / "data" / "tracker.db", timeout=60)
    try:
        r = collect(c, only="topic" if "--topics" in sys.argv else None)
        print(json.dumps({k: r[k] for k in ("done", "failed", "over", "used", "stop")}, ensure_ascii=False))
    finally:
        c.close()
