"""TikTok 넓게 모으기 — 계정 기반(2026-12-08 · 총괄 · 사용자 지시 · 해시태그 페이지 읽기는 멈춤 · 비용 0)

- 대상: 팀 계정이 좋아요 · 즐겨찾기한 영상의 계정 중 팔로우 안 한 곳(루트 `틱톡_팔로잉_좋아요_저장_분석_2026-12-07.md` §B 58곳 · 2번 이상 먼저)
  + 닮은 계정 추천(④ · src='similar') 중 사용자가 넣은 곳. 이미 추적 중인 계정은 건너뜀(추적 쪽에서 모음).
- 방법: 지금 추적 계정과 같은 yt-dlp 공개 목록(tiktok.fetch) · 계정 사이 5~9초 · 하루 새 계정 NEW_PER_DAY 곳까지 · 이미 넣은 곳은 REFRESH_DAYS 일마다
  · 한 번에 MAX_PER_RUN 곳 · 잠깐 막힘(429) · 확인 요구가 나오면 그 회차 바로 멈춤(우회 X).
- 저장: tt_videos · tt_video_daily(추적과 같은 표 · 공식 확인 줄에는 안 넣음) · 계정 목록은 tt_wide_acc.
  이 계정들 영상은 추적 목록(채널 · 이번 달 TOP 추적 · 팔로잉 해시태그)에 섞이지 않고 '이번 달 TOP' TikTok '전체'에만 나와요.
- 화면 '자동 추천' 탭에서 빼기 · 다시 넣기(by_user=1 이면 seed 가 다시 켜지 않음).
"""
import random
import json
import re
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import tiktok

HERE = Path(__file__).resolve().parent
TT_MD = HERE.parent / "틱톡_팔로잉_좋아요_저장_분석_2026-12-07.md"
KST = timezone(timedelta(hours=9))
NEW_PER_DAY = 30      # (12/8 총괄 · 사용자 '지금 틱톡 모으기를 못하면 안 됨' → 10 에서 30) · 08:40 · 14:40 두 번에 나눔
NEW_PER_RUN = 15
MAX_TOTAL = 600       # 넓게 모음 계정 전체 상한(처음)
REFRESH_DAYS = 2
MAX_PER_RUN = 60
RUN_MINUTES = 25
STOP_AFTER_FAILS = 3
FAIL_RATE_STOP = 0.2  # 한 회차에 5곳 넘게 해 보고 20% 넘게 실패하면 그날은 멈춤
HANDLE_RE = re.compile(r"@[A-Za-z0-9._]{2,40}")


def _scrub(e):
    try:
        from instagram import scrub
        return scrub(e)
    except Exception:
        return str(e)


def today():
    return datetime.now(KST).strftime("%Y-%m-%d")


def ensure_tables(conn):
    tiktok.ensure_tables(conn)
    conn.execute("""CREATE TABLE IF NOT EXISTS tt_wide_acc (
        handle TEXT PRIMARY KEY, src TEXT, prio INTEGER, active INTEGER DEFAULT 1, by_user INTEGER DEFAULT 0, note TEXT,
        added TEXT, first_try TEXT, last_try TEXT, last_ok TEXT, status TEXT, error TEXT, n INTEGER)""")
    conn.commit()


def seed_list():
    """§B → [(handle, prio, note)]"""
    try:
        s = TT_MD.read_text(encoding="utf-8")
    except OSError:
        return []
    out, sec = [], False
    for ln in s.splitlines():
        if ln.startswith("### B."):
            sec = True
            continue
        if ln.startswith("#"):
            sec = False
            continue
        if sec and ":" in ln:
            prio, note = (1, "좋아요 · 즐겨찾기 2번 이상") if ln.startswith("2번") else (2, "좋아요 · 즐겨찾기 · 팔로워 100만 이상")
            for h in ln.split(":", 1)[1].split():
                h = "@" + h.strip().lower()
                if HANDLE_RE.fullmatch(h) and h not in [x[0] for x in out]:
                    out.append((h, prio, note))
    return out


def sync_seed(conn):
    ensure_tables(conn)
    for i, (h, prio, note) in enumerate(seed_list()):
        conn.execute("""INSERT INTO tt_wide_acc (handle, src, prio, active, note, added) VALUES (?, 'liked', ?, 1, ?, ?)
            ON CONFLICT(handle) DO UPDATE SET prio=MIN(tt_wide_acc.prio, excluded.prio), note=COALESCE(tt_wide_acc.note, excluded.note)""",
                     (h, prio * 1000 + i, note, today()))
    conn.commit()


def sync_keyword(conn, log=print):
    """(b) 키워드 랭킹 · 대시보드 TikTok 영상(Apify · trends.db · 5개국) + 유행 IP 크리에이터 중 우리 분야 · ★ 붙은 작성자 → src='keyword'"""
    try:
        import discover
        import taste
        sc = taste.Scorer(taste.load_profile())
        recs = discover.tiktok_records()
    except Exception as e:
        log(f"  · 넓게(계정) 키워드 작성자 못 읽음: {_scrub(e)[:80]}")
        return 0
    best = {}
    for r in recs:
        h = "@" + str(r.get("author") or "").strip().lower()
        if not HANDLE_RE.fullmatch(h):
            continue
        s, st, hit = sc.score("tiktok", r.get("title") or "", None, None, None) if sc.tags else (0, 0, [])
        if st < 1:
            continue
        b = best.setdefault(h, [0.0, set()])
        b[0] += s or 0
        b[1].update(hit)
    n = 0
    for i, (h, (sc_sum, hits)) in enumerate(sorted(best.items(), key=lambda x: -x[1][0])):
        note = "키워드 랭킹 TikTok 영상 작성자" + (f"(★ {', '.join(sorted(hits)[:3])})" if hits else "")
        cur = conn.execute("""INSERT INTO tt_wide_acc (handle, src, prio, active, note, added) VALUES (?, 'keyword', ?, 1, ?, ?)
            ON CONFLICT(handle) DO NOTHING""", (h, 3000 + i, note, today()))
        n += cur.rowcount
    conn.commit()
    return n


HYPE_DIR = HERE.parent / "market_ext"


def sync_hype(conn, log=print):
    """(c) HypeAuditor TikTok 크리에이터(비서 1 · 매주 월 · market_ext/hypeauditor_tiktok_날짜.json · 5개국 × 50)
    중 우리 분야(field=True) 또는 이름 · 아이디가 우리 취향 단어에 맞는 계정만 → src='hypeauditor'. 우리 팀은 넣지 않아요."""
    files = sorted(HYPE_DIR.glob("hypeauditor_tiktok_*.json"))
    if not files:
        return 0
    try:
        d = json.loads(files[-1].read_text(encoding="utf-8"))
        import taste
        sc = taste.Scorer(taste.load_profile())
    except Exception as e:
        log(f"  · 넓게(계정) HypeAuditor 못 읽음: {_scrub(e)[:80]}")
        return 0
    picks = []
    for lst in d.get("lists") or []:
        cc = str(lst.get("country") or "")[:4]
        for it in lst.get("items") or []:
            if not isinstance(it, dict) or it.get("our_team"):
                continue
            h = "@" + str(it.get("username") or "").strip().lower()
            if not HANDLE_RE.fullmatch(h):
                continue
            txt = f"{it.get('name') or ''} {it.get('username') or ''}"
            s, st, hit = sc.score("tiktok", txt, None, None, None) if sc.tags else (0, 0, [])
            if not it.get("field") and st < 1:
                continue
            picks.append((0 if it.get("field") else 1, -(s or 0), int(it.get("rank") or 99), h, cc, hit))
    n = 0
    for i, (_, _, rk, h, cc, hit) in enumerate(sorted(picks)):
        note = f"HypeAuditor {cc} {rk}위" + (f"(★ {', '.join(sorted(hit)[:3])})" if hit else "(우리 분야)")
        cur = conn.execute("""INSERT INTO tt_wide_acc (handle, src, prio, active, note, added) VALUES (?, 'hypeauditor', ?, 1, ?, ?)
            ON CONFLICT(handle) DO NOTHING""", (h, 4000 + i, note, today()))
        n += cur.rowcount
    conn.commit()
    return n


def _tracked(conn):
    return {r[0].lower() for r in conn.execute("SELECT handle FROM tt_accounts WHERE active=1")}


def sync_pool(conn, log=print):
    """(d) 12/16 총괄 · 사용자 지시 '표본 빨리 늘리기' — 넓게 모음 새 계정 입구(12/8 뒤 새 후보 0 이라 8일째 멈춰 있었음)
    ① 맥에 있는 TikTok 100만↑ 영상 중 우리 취향 ★2↑ 를 올린 계정(at_videos · ★2 영상 많은 곳 먼저) → src='star2'
    ② 추천 피드(market_ext/feed_recs_*.json · 7일) TikTok 줄의 계정 → src='feed'
    ③ 더블 체크 장부(market_ext/double_check_missed.json) TikTok 놓친 영상 계정 → src='double_check'
    광고 추정 영상 · 우리 팀 · 이미 추적 · 사용자가 뺀 계정(by_user) 은 안 넣음. 새 호출 0(읽기는 기존 하루 30곳 몫 안)."""
    try:
        import taste
        import adflag
        sc = taste.Scorer(taste.load_profile())
        ads = adflag.applied(conn)
    except Exception as e:  # noqa: BLE001
        log(f"  · 넓게(계정) 새 입구 못 읽음: {_scrub(e)[:80]}")
        return 0
    own = {h.lower() for h in taste.OWN_TT}
    tracked = _tracked(conn)
    have = {r[0].lower() for r in conn.execute("SELECT handle FROM tt_wide_acc")}
    picks = []  # (prio, handle, src, note)
    star = {}
    for vid, cid, title, tags, dur, views in conn.execute(
            "SELECT video_id, channel_id, title, tags, duration_s, views FROM at_videos WHERE platform='tiktok' AND views>=1000000 AND own=0"):
        if ("tiktok", str(vid)) in ads or not cid:
            continue
        try:
            tg = json.loads(tags) if tags else None
        except ValueError:
            tg = None
        _, st, _ = sc.score("tiktok", title or "", tg, None, dur)
        if st >= 2:
            b = star.setdefault("@" + str(cid).lower().lstrip("@"), [0, 0])
            b[0] += 1
            b[1] = max(b[1], views or 0)
    for i, (h, (n, mx)) in enumerate(sorted(star.items(), key=lambda x: (-x[1][0], -x[1][1]))):
        picks.append((5000 + i, h, "star2", f"우리 취향 ★2 · 100만↑ 영상 {n}개(최대 {mx // 10000:,}만)"))
    feed = []
    for f in sorted(HYPE_DIR.glob("feed_recs_*.json"))[-7:]:
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for x in (d.get("items") or []) if isinstance(d, dict) else []:
            if not isinstance(x, dict) or x.get("platform") != "tiktok":
                continue
            m = re.search(r"tiktok\.com/(@[A-Za-z0-9._]{2,40})/video/(\d+)", str((x or {}).get("url") or ""))
            if m and ("tiktok", m.group(2)) not in ads:
                feed.append(m.group(1).lower())
    for i, h in enumerate(dict.fromkeys(feed)):
        picks.append((6000 + i, h, "feed", "추천 피드에 나온 계정"))
    try:
        import missed_fill
        dc = []
        for x in missed_fill.ledger("tiktok"):
            if not isinstance(x, dict) or x.get("platform") != "tiktok":
                continue
            m = re.search(r"tiktok\.com/(@[A-Za-z0-9._]{2,40})/video/(\d+)", str(x.get("url") or ""))
            h = (m.group(1) if m else ("@" + str(x.get("account") or x.get("author") or "").lstrip("@"))).lower()
            vid = m.group(2) if m else str(x.get("id") or "")
            if ("tiktok", vid) not in ads:
                dc.append(h)
        for i, h in enumerate(dict.fromkeys(dc)):
            picks.append((7000 + i, h, "double_check", "더블 체크 놓친 영상 계정"))
    except (OSError, ValueError):
        pass
    n = 0
    for prio, h, src, note in picks:
        if not HANDLE_RE.fullmatch(h) or h in own or h in tracked or h in have:
            continue
        have.add(h)
        n += conn.execute("""INSERT INTO tt_wide_acc (handle, src, prio, active, note, added) VALUES (?, ?, ?, 1, ?, ?)
            ON CONFLICT(handle) DO NOTHING""", (h, src, prio, note, today())).rowcount
    conn.commit()
    if n:
        log(f"  · 넓게(계정) 새 후보 {n}곳 들어옴(★2 · 추천 피드 · 더블 체크)")
    return n


def collect(conn, log=print):
    """한 회차. 반환 {ok, new, failed, stopped, skipped_tracked}"""
    sync_seed(conn)
    sync_keyword(conn, log)
    sync_hype(conn, log)
    sync_pool(conn, log)
    tracked = _tracked(conn)
    out = {"ok": 0, "new": 0, "failed": 0, "stopped": None, "skipped_tracked": 0}
    meta = dict(conn.execute("SELECT k, v FROM tt_tag_meta").fetchall())
    import blockflag
    if meta.get("acc_stop_day") == today() or blockflag.stopped("tiktok"):  # 12/16: TikTok 이 막힌 날이면 넓게 모으기도 쉼
        out["stopped"] = "오늘은 실패가 많아 멈춤(내일 다시)"
        return out
    new_cap = NEW_PER_DAY
    try:  # 수집 늘리기 시험(12/16 ~ 12/23): 하루 60(회차당 15 그대로 · 네 회차) · 막힌 날은 예전 30
        import trial
        if trial.active("tiktok"):
            new_cap = trial.TT_NEW_PER_DAY
    except Exception:  # noqa: BLE001
        pass
    new_today = conn.execute("SELECT COUNT(*) FROM tt_wide_acc WHERE first_try=?", (today(),)).fetchone()[0]
    new_today += int(meta.get("ref_add_" + today()) or 0)  # 참고 영상 올린 계정을 오늘 추적에 넣은 수(scene_ai.ref_uploader · 같은 하루 몫 · 12/16)
    started = conn.execute("SELECT COUNT(*) FROM tt_wide_acc WHERE active=1 AND first_try IS NOT NULL").fetchone()[0]
    new_run = 0
    old = (datetime.now(KST) - timedelta(days=REFRESH_DAYS)).strftime("%Y-%m-%d")
    rows = conn.execute("SELECT handle, first_try, last_try FROM tt_wide_acc WHERE active=1 ORDER BY (first_try IS NOT NULL), prio, handle").fetchall()
    todo = []
    for h, first, last in rows:
        if h.lower() in tracked:
            out["skipped_tracked"] += 1
            conn.execute("UPDATE tt_wide_acc SET status='tracked', error=NULL WHERE handle=?", (h,))
            continue
        if first is None:
            if new_today >= new_cap or new_run >= NEW_PER_RUN or started >= MAX_TOTAL:
                continue
            new_today += 1
            new_run += 1
            started += 1
            todo.append((h, True))
        elif (last or "") <= old:
            todo.append((h, False))
    conn.commit()
    todo = todo[:MAX_PER_RUN]
    t0, fails, first_call = time.monotonic(), 0, True
    for h, is_new in todo:
        if time.monotonic() - t0 > RUN_MINUTES * 60:
            out["stopped"] = "시간 다 씀(다음 회차에 이어서)"
            break
        if not first_call:
            time.sleep(random.uniform(*tiktok.PAUSE))
        first_call = False
        at = datetime.now(KST).isoformat(timespec="seconds")
        try:
            name, ents = tiktok.fetch(h)
            if not ents:
                raise RuntimeError("빈 결과(공개 영상이 없거나 TikTok 이 막음)")
            tiktok.save(conn, h, ents, check=False)
            conn.execute("""UPDATE tt_wide_acc SET note=COALESCE(?, note), first_try=COALESCE(first_try, ?), last_try=?, last_ok=?, status='ok', error=NULL, n=?
                WHERE handle=?""", (None, today(), today(), today(), len(ents), h))
            out["ok"] += 1
            out["new"] += int(is_new)
            fails = 0
            log(f"  ✓ 넓게(계정) {h} · 영상 {len(ents)}개")
        except Exception as e:
            msg = _scrub(e)[:200]
            kind = tiktok.kind_of(msg)
            conn.execute("UPDATE tt_wide_acc SET first_try=COALESCE(first_try, ?), last_try=?, status=?, error=? WHERE handle=?",
                         (today(), today(), kind, msg, h))
            out["failed"] += 1
            fails += 1
            log(f"  · 넓게(계정) {h}: {msg[:80]}")
            tried = out["ok"] + out["failed"]
            if kind == "ratelimit" or fails >= STOP_AFTER_FAILS or (tried > 5 and out["failed"] / tried > FAIL_RATE_STOP):  # 막히면 바로 멈춤(우회 X)
                out["stopped"] = ("TikTok 이 잠깐 막음(429)" if kind == "ratelimit" else f"연달아 {fails}번 실패" if fails >= STOP_AFTER_FAILS
                                  else f"실패 {out['failed']}/{tried} (20% 넘음)") + " · 오늘은 멈춤"
                conn.execute("INSERT OR REPLACE INTO tt_tag_meta (k, v) VALUES ('acc_stop_day', ?)", (today(),))
                conn.commit()
                from tt_reread import BLOCK_RE
                if kind == "ratelimit" or BLOCK_RE.search(msg):  # 막힘(429 · 403 · 캡차 · 로그인)만 TikTok 그날 멈춤 · 그냥 실패 많음은 넓게 모으기만
                    blockflag.stop("tiktok", msg[:120], log)
                break
        conn.commit()
    conn.execute("INSERT OR REPLACE INTO tt_tag_meta (k, v) VALUES ('acc_last_run', ?)", (datetime.now(KST).strftime("%Y-%m-%d %H:%M"),))
    conn.execute("INSERT OR REPLACE INTO tt_tag_meta (k, v) VALUES ('acc_blocked', ?)", (out["stopped"] if out["stopped"] and "시간" not in out["stopped"] else "",))
    conn.commit()
    return out


def set_active(conn, handle, active):
    """화면에서 빼기 · 넣기(맥 서버 · 로그인 뒤) → True/False(없는 계정)"""
    ensure_tables(conn)
    if not isinstance(handle, str) or not HANDLE_RE.fullmatch(handle):
        return False
    cur = conn.execute("UPDATE tt_wide_acc SET active=?, by_user=1 WHERE handle=?", (1 if active else 0, handle.lower()))
    conn.commit()
    return cur.rowcount > 0


def add_similar(conn, handle, note):
    """④ 닮은 계정 추천에서 사용자가 '넓게 모음에 넣기' → 새 줄(active=1 · src='similar')"""
    ensure_tables(conn)
    if not isinstance(handle, str) or not HANDLE_RE.fullmatch(handle):
        return False
    conn.execute("""INSERT INTO tt_wide_acc (handle, src, prio, active, by_user, note, added) VALUES (?, 'similar', 5000, 1, 1, ?, ?)
        ON CONFLICT(handle) DO UPDATE SET active=1, by_user=1""", (handle.lower(), str(note or "")[:80], today()))
    conn.commit()
    return True


MENTION_RE = re.compile(r"@([A-Za-z0-9._]{4,24})")


def similar(conn, limit=20):
    """④ 닮은 계정 후보(12/8): 추적 · 넓게 모은 TikTok 영상 중 ★★ 이상인 영상이 이름을 적은 계정(og: · by: · 함께 만든 사람) + 대시보드 TikTok 인기 영상 작성자 중 ★ 붙은 곳.
    자동으로 넣지 않고 '자동 추천' 탭에서 고르기만(넣으면 tt_wide_acc · src='similar'). 호출 0."""
    import taste
    sc = taste.Scorer(taste.load_profile())
    if not sc.tags:
        return []
    skip = _tracked(conn) | {r[0].lower() for r in conn.execute("SELECT handle FROM tt_wide_acc")} | {h.lower() for h in taste.OWN_TT}
    by = {}
    for h, title, d in conn.execute("SELECT handle, title, duration_s FROM tt_videos"):
        s, st, _hit = sc.score("tiktok", title or "", None, h, d)
        if st < 2:
            continue
        for m in MENTION_RE.findall(title or ""):
            m = "@" + m.lower().rstrip(".")
            if m in skip or m == (h or "").lower():
                continue
            x = by.setdefault(m, {"by": set(), "n": 0, "taste": 0.0, "src": set()})
            x["by"].add((h or "").lower())
            x["n"] += 1
            x["taste"] += s
            x["src"].add("이름이 적힘")
    try:
        import discover
        for r in discover.tiktok_records():
            m = "@" + str(r.get("author") or "").lower()
            if not HANDLE_RE.fullmatch(m) or m in skip:
                continue
            s, st, _hit = sc.score("tiktok", r.get("title") or "", None, None, None)
            if st < 1:
                continue
            x = by.setdefault(m, {"by": set(), "n": 0, "taste": 0.0, "src": set()})
            x["n"] += 1
            x["taste"] += s
            x["src"].add("대시보드 인기 영상")
    except Exception:
        pass
    out = []
    for m, x in by.items():
        if not HANDLE_RE.fullmatch(m):
            continue
        score = round(len(x["by"]) * 1.5 + x["n"] * 0.5 + x["taste"] * 0.3, 1)
        out.append({"handle": m, "score": score, "url": f"https://www.tiktok.com/{m}", "n": x["n"],
                    "why": " · ".join(sorted(x["src"])) + (f" · {', '.join(sorted(x['by'])[:3])} 영상에서" if x["by"] else "")})
    out.sort(key=lambda r: -r["score"])
    return out[:limit]


def rows(conn):
    """'이번 달 TOP' TikTok '전체' 줄(최근 기록 기준) — {달: [..]} 는 wide.py 가 묶음"""
    ensure_tables(conn)
    tracked = _tracked(conn)
    acc = {r[0]: (r[1], "account") for r in conn.execute("SELECT handle, note FROM tt_wide_acc WHERE active=1")}
    own = {r[0] for r in conn.execute("SELECT handle FROM tt_accounts WHERE active=1 AND own=1")}
    for h in tracked:  # '전체' = 넓게 모음 + 추적 계정(12/8 총괄)
        acc[h] = ("우리 팀" if h in own else "추적 계정", "tracked")
    if not acc:
        return []
    q = f"""SELECT v.video_id, v.handle, v.title, v.url, v.published, v.duration_s, d.views, d.likes, d.comments, d.date
            FROM tt_videos v JOIN tt_video_daily d ON d.video_id = v.video_id
            WHERE v.handle IN ({','.join('?' * len(acc))}) AND d.date = (SELECT MAX(date) FROM tt_video_daily x WHERE x.video_id = v.video_id)"""
    out = []
    for vid, h, title, url, pub, dur, views, likes, comments, day in conn.execute(q, list(acc)):
        if not (url or "").startswith("https://www.tiktok.com/"):
            continue
        note, src = acc.get(h) or acc.get(h.lower()) or ("", "account")
        out.append({"id": vid, "author": h.lstrip("@"), "title": title or "", "url": url, "published": pub, "duration": dur, "views": views or 0,
                    "likes": likes or 0, "comments": comments or 0, "src": src, "why": note or "", "checked": day, "own": h.lower() in own})
    return out


def status(conn):
    try:
        meta = dict(conn.execute("SELECT k, v FROM tt_tag_meta").fetchall())
        c = conn.execute("""SELECT COUNT(*), SUM(active), SUM(CASE WHEN active=1 AND status='ok' THEN 1 ELSE 0 END),
                            SUM(CASE WHEN active=1 AND first_try IS NULL THEN 1 ELSE 0 END) FROM tt_wide_acc""").fetchone()
        return {"accounts": c[0] or 0, "active": c[1] or 0, "ok": c[2] or 0, "waiting": c[3] or 0, "max_total": MAX_TOTAL,
                "last_run": meta.get("acc_last_run"), "blocked": meta.get("acc_blocked") or None, "new_per_day": NEW_PER_DAY,
                "tracked": conn.execute("SELECT COUNT(*) FROM tt_accounts WHERE active=1").fetchone()[0]}
    except sqlite3.Error:
        return None


def listing(conn):
    """자동 추천 탭용 계정 목록(읽기만 · 표는 수집 때 만들어 둠)"""
    tracked = _tracked(conn)
    out = []
    for h, src, active, by_user, note, first, last, st, err, n in conn.execute(
            "SELECT handle, src, active, by_user, note, first_try, last_ok, status, error, n FROM tt_wide_acc ORDER BY active DESC, prio, handle"):
        out.append({"handle": h, "src": src, "active": bool(active), "by_user": bool(by_user), "note": note, "first_try": first, "last_ok": last,
                    "status": "tracked" if h.lower() in tracked else st, "error": (err or "")[:80] if st not in (None, "ok") else None, "n": n,
                    "url": f"https://www.tiktok.com/{h}"})
    return out


if __name__ == "__main__":
    import sys
    c = sqlite3.connect(HERE / "data" / "tracker.db", timeout=60)
    if sys.argv[1:] == ["run"]:
        print(collect(c))
    else:
        sync_seed(c)
        print(status(c), len(seed_list()))
