"""Instagram 개인 계정(학습 칸 · 공식 도구로 못 읽음) — 비서가 부계정(내장 브라우저)으로 읽은 파일 받기 (2026-12-08 · 총괄)

- 파일: 루트 market_ext/instagram_personal_YYYY-MM-DD.json (형식: market_ext/instagram_personal_읽는법.md '저장')
- 목록(channels.txt)에 있는 Instagram 계정만 받아요(남이 만든 파일로 아무 계정이나 끼워 넣지 못하게).
- 팔로워 · 게시물 수 → ig_account_daily(날짜별 · 기존 표) · 릴스 조회수 → ig_personal_daily(날짜별 · 지우지 않음)
- 학습 기록(learn_log): '읽기 목록(queued)' → 첫 파일이 들어오면 'done'(취향은 계정 몫만 · 캡션 태그 없음)
- 릴스는 올린 날짜가 없어서 N배 · 나이 분석에는 넣지 않고, 계정 줄(③)에 reels 로만 붙여요.
"""
import json
import sqlite3
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
DIR = HERE.parent / "market_ext"
FILE_RE = re.compile(r"instagram_personal_(\d{4}-\d{2}-\d{2})\.json")
NAME_RE = re.compile(r"[a-z0-9._]{1,30}")
REEL_RE = re.compile(r"https://www\.instagram\.com/(?:[a-z0-9._]{1,30}/)?(?:reel|p)/[A-Za-z0-9_-]{5,40}/?")
MAX_FILE = 2_000_000
KST = timezone(timedelta(hours=9))
CTRL = re.compile(r"[\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069]")  # 제어 · 방향 바꾸는 글자
SRC = "내장 브라우저 · 부계정으로 공개 릴스 화면 읽기(개인 계정 · 매일 9시 · 비용 0)"


def ensure(conn):
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS ig_personal (handle TEXT PRIMARY KEY, name TEXT, posts INTEGER, followers INTEGER, private INTEGER,
        date TEXT, reels TEXT, updated TEXT);
    CREATE TABLE IF NOT EXISTS ig_personal_daily (date TEXT, handle TEXT, url TEXT, pos INTEGER, views INTEGER, views_text TEXT,
        PRIMARY KEY (date, url));
    CREATE TABLE IF NOT EXISTS ig_personal_files (name TEXT PRIMARY KEY, mtime REAL, at TEXT);
    """)
    # 12/9 부터 비서 파일 새 칸(총괄 12/8): 릴스 pinned · read_at(분까지) · 계정 reels_cap(화면에 보이는 위 N개)
    for tbl, col, typ in (("ig_personal_daily", "pinned", "INTEGER"), ("ig_personal_daily", "read_at", "TEXT"), ("ig_personal", "reels_cap", "INTEGER")):
        if col not in {r[1] for r in conn.execute(f"PRAGMA table_info({tbl})")}:
            try:
                conn.execute(f"ALTER TABLE {tbl} ADD COLUMN {col} {typ}")
            except sqlite3.OperationalError:
                pass  # 다른 프로세스가 먼저 더함


def _int(v, hi=10**12):
    return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= hi else None


def _listed(conn):
    """받을 계정 = 목록에 있는 IG 계정 + 읽기 목록의 개인 계정(저장 [B] 에서 넘어온 곳 · 12/8)"""
    import learnlog
    try:
        s = {r[0] for r in conn.execute("SELECT handle FROM ig_accounts WHERE active=1")}
    except Exception:
        s = set()
    return s | (learnlog.personal_ig_listed() - learnlog.IG_NEVER)


def ingest(conn, log=lambda s: None):
    """새로 생긴(또는 바뀐) 파일만 읽어요. 반환 받은 계정 수"""
    ensure(conn)
    import instagram
    import learnlog
    instagram.ensure_tables(conn)
    try:
        adopt(conn, log)
    except Exception as e:
        log(f"  · IG 개인 계정 목록 넣기 실패({type(e).__name__})")
    listed = _listed(conn)
    seen = dict(conn.execute("SELECT name, mtime FROM ig_personal_files").fetchall())
    got = 0
    for f in sorted(DIR.glob("instagram_personal_*.json")):
        m = FILE_RE.fullmatch(f.name)
        if not m or not f.is_file():
            continue
        try:
            st = f.stat()
        except OSError:
            continue
        if seen.get(f.name) == st.st_mtime or st.st_size > MAX_FILE:
            continue
        day = m.group(1)
        today = datetime.now(KST).date()
        try:
            ok_day = abs((datetime.strptime(day, "%Y-%m-%d").date() - today).days) <= 2
        except ValueError:
            ok_day = False
        if ok_day:  # 파일 하나가 이상해도 나머지는 계속 · 그 파일은 '읽음'으로 적어 매번 다시 시도하지 않음
            try:
                got += _one(conn, f, day, listed, log)
            except Exception as e:
                conn.rollback()
                log(f"  · {f.name} 를 못 읽었어요({type(e).__name__})")
        conn.execute("INSERT OR REPLACE INTO ig_personal_files (name, mtime, at) VALUES (?,?,?)", (f.name, st.st_mtime, learnlog.now()))
        conn.commit()
    return got


def _one(conn, f, day, listed, log):
    """파일 하나 받기 → 받은 계정 수"""
    import learnlog
    got = 0
    d = json.loads(f.read_text(encoding="utf-8"))
    accs = d.get("accounts") if isinstance(d, dict) else None
    if not isinstance(accs, list):
        return 0
    for a in accs[:50]:
        if not isinstance(a, dict):
            continue
        h = str(a.get("username") or "").strip().lstrip("@").lower()
        if not NAME_RE.fullmatch(h) or h not in listed:
            continue
        private = bool(a.get("private"))
        reels, covers = [], []
        rr = a.get("reels") if isinstance(a.get("reels"), list) else []
        for i, r in enumerate(rr[:24]):
            if not isinstance(r, dict):
                continue
            url = str(r.get("url") or "")
            if not REEL_RE.fullmatch(url):
                continue
            v = _int(r.get("views"))
            vt = CTRL.sub("", str(r.get("views_text") or ""))[:20]
            pin = r.get("pinned") is True
            ra = r.get("read_at") if isinstance(r.get("read_at"), str) and READ_AT_RE.fullmatch(r.get("read_at")) else None
            it = {"url": url, "views": v, "views_text": vt, "pos": i + 1}
            if pin:
                it["pinned"] = True
            cov = r.get("cover")
            if isinstance(cov, str) and cov.startswith("https://") and len(cov) <= 2000:
                covers.append(("ig", "p_" + _code(url), cov))
                it["_k"] = "p_" + _code(url)
            reels.append(it)
            conn.execute("INSERT OR REPLACE INTO ig_personal_daily (date, handle, url, pos, views, views_text, pinned, read_at) VALUES (?,?,?,?,?,?,?,?)",
                         (day, h, url, i + 1, v, vt, int(pin), ra))
        if covers:  # 릴스 표지 → 맥 사본(서명 주소는 며칠 뒤 만료 · thumbs.py 안전 규칙 그대로 · 12/8 '그림 없음')
            try:
                import thumbs
                got_t = thumbs.fetch_many(covers, limit=40)
            except Exception:
                got_t = {}
            for it in reels:
                k = it.pop("_k", None)
                if k and got_t.get(k):
                    it["thumb_local"] = got_t[k]
        for it in reels:
            it.pop("_k", None)
        fol, posts = _int(a.get("followers")), _int(a.get("posts"))
        cap = _int(a.get("reels_cap"), 100)
        name = CTRL.sub("", str(a.get("name") or ""))[:80] or None
        old = conn.execute("SELECT date FROM ig_personal WHERE handle=?", (h,)).fetchone()
        if not old or old[0] <= day:  # 가장 최근 날짜 것을 계정 줄에
            conn.execute("""INSERT INTO ig_personal (handle, name, posts, followers, private, date, reels, updated, reels_cap) VALUES (?,?,?,?,?,?,?,?,?)
                ON CONFLICT(handle) DO UPDATE SET name=excluded.name, posts=excluded.posts, followers=excluded.followers,
                private=excluded.private, date=excluded.date, reels=excluded.reels, updated=excluded.updated, reels_cap=excluded.reels_cap""",
                         (h, name, posts, fol, int(private), day, json.dumps(reels, ensure_ascii=False), learnlog.now(), cap))
            if name:
                conn.execute("UPDATE ig_accounts SET title=COALESCE(title, ?) WHERE handle=?", (name, h))
        if fol is not None or posts is not None:  # Meta 공식 기록이 이미 있는 날은 덮지 않음
            conn.execute("INSERT OR IGNORE INTO ig_account_daily (date, handle, followers, media_count) VALUES (?,?,?,?)", (day, h, fol, posts))
        _learn_done(conn, h, name, private, len(reels))
        got += 1
    return got


def _code(url):
    m = re.search(r"/reels?/([0-9A-Za-z_-]{5,40})/", url or "")
    return m.group(1) if m else "x"


def adopt(conn, log=lambda s: None):
    """읽기 목록의 IG 개인 계정(저장 목록에서 넘어온 곳)을 ① 목록(channels.txt)에 ② 학습 기록(queued)에 — 화면 Instagram ③ 에 '학습' 계정으로 보이게(12/8 · 총괄 · 되짚기) → 더한 수"""
    import learnlog
    import sources
    hs = sorted(learnlog.personal_ig_listed() - learnlog.IG_NEVER)
    if not hs:
        return 0
    n = 0
    known = {r[0] for r in conn.execute("SELECT handle FROM ig_accounts")}  # 한 번이라도 목록에 있었던 곳(사용자가 뺀 곳 포함)은 다시 넣지 않음
    with sources.list_lock():
      have = {sources._key(ln) for ln in sources._lines() if ln.strip() and not ln.strip().startswith("#")}
      new = [h for h in hs if h not in known and sources._key(f"https://www.instagram.com/{h}/") not in have]
      if new and sources.list_count() + len(new) <= sources.LIST_MAX:
        lines = sources._lines()
        if lines and lines[-1].strip():
            lines.append("")
        lines.append(f"# Instagram 개인 계정(저장 목록 · 비서 부계정 읽기 · {learnlog.now()[:10]} 자동)")
        lines += [f"https://www.instagram.com/{h}/" for h in new]
        sources._write(lines)
        for h in new:
            conn.execute("""INSERT INTO ig_accounts (handle, entry, own, active, sort, status, error) VALUES (?,?,0,1,9999,'notpro',?)
                ON CONFLICT(handle) DO NOTHING""", (h, f"https://www.instagram.com/{h}/", "개인 계정 · 비서 읽기"))
        conn.commit()
        n += len(new)
        log(f"  · IG 개인 계정 {len(new)}곳을 목록에 더함")
    learnlog.ensure(conn)
    for h in hs:
        if not conn.execute("SELECT 1 FROM learn_log WHERE platform='instagram' AND key=? AND own=0", (h,)).fetchone():
            learnlog.start(conn, "instagram", f"https://www.instagram.com/{h}/", h, state="queued", msg="저장 목록 개인 계정 · 비서 부계정 읽기 목록")
    return n


def _learn_done(conn, h, name, private, n):
    """학습 기록: 읽기 목록(queued) → 첫 파일이 들어오면 done(비공개면 error 로 까닭)"""
    import learnlog
    learnlog.ensure(conn)
    for (lid,) in conn.execute("SELECT id FROM learn_log WHERE platform='instagram' AND key=? AND state='queued'", (h,)).fetchall():
        if private:
            learnlog.finish(conn, lid, "error", "비공개 계정이라 부계정으로도 못 읽어요(팔로우 요청은 하지 않아요)", name, h)
        else:
            learnlog.finish(conn, lid, "done", f"부계정으로 공개 릴스 화면을 읽었어요 · 릴스 {n}개", name, h)


USUAL_MIN = 3  # '평소'(그 계정 릴스 하루 증가의 중앙값)를 잴 때 필요한 릴스 수


READ_AT_RE = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2})?(?:[+-]\d{2}:?\d{2}|Z)?")


def _hours(a, b):
    """두 읽은 시각 사이 시간(시간) · 시간대가 없으면 한국 시각으로 봄 · 모르면 None"""
    try:
        ts = []
        for x in (a, b):
            t = datetime.fromisoformat(x.replace("Z", "+00:00").replace(" ", "T"))
            ts.append(t if t.tzinfo else t.replace(tzinfo=KST))
        h = (ts[1] - ts[0]).total_seconds() / 3600
        return h if h > 0 else None
    except (AttributeError, TypeError, ValueError):
        return None


def _step(text, views):
    """화면 숫자의 반올림 폭: '27.8만' → 1,000 · '278만' → 10,000 · '1.2억' → 1,000만 · '12.3K' → 100 · '8,123' → 1"""
    t = re.sub(r"\s*(회|views?|plays?|재생)\s*$", "", str(text or "").replace(",", "").strip(), flags=re.I).replace("万", "만").replace("千", "천").replace("億", "억")
    m = re.fullmatch(r"(\d+)(?:\.(\d+))?\s*([만억천KkMmBb]?)", t)
    if not m:
        return 1
    unit = {"": 1, "천": 1000, "만": 10_000, "억": 100_000_000, "K": 1000, "k": 1000, "M": 1_000_000, "m": 1_000_000, "B": 10**9, "b": 10**9}[m.group(3)]
    return max(1, unit // (10 ** len(m.group(2) or "")))


def growth(conn, today=None):
    """릴스마다 두 회차 사이 늘어난 조회수(하루 기준) · 평소의 N배 · 발견일(12/8 · 총괄 · 사용자 승인)
    반환 {url: {found, found_days, cmp: "ok"|"wait", gain_day?, gain, days, mult?, usual?}}
    - 발견일 = 이 릴스를 처음 읽은 날(ig_personal_daily 의 가장 이른 날짜 · 올린 날짜가 안 보여서 대신 씀)
    - 늘어난 수 = 가장 최근 두 회차(조회수가 있는 날)의 차이 ÷ 두 날 사이 날수 · 줄면 0(화면 숫자 반올림 때문)
    - 평소 = 그 계정 릴스들 하루 증가의 중앙값(릴스 USUAL_MIN 개 이상 · 0 보다 클 때만) · N배 = 하루 증가 ÷ 평소
    - 회차가 하나뿐이면 cmp="wait"(비교 기다림 · 추천에 안 넣음)"""
    ensure(conn)
    today = today or datetime.now(KST).date()
    seen, last_read = {}, {}
    for date, h, url, views, vt, pin, ra in conn.execute(
            "SELECT date, handle, url, views, views_text, pinned, read_at FROM ig_personal_daily ORDER BY url, date"):
        s = seen.setdefault(url, {"h": h, "found": date, "pts": [], "pin": False})
        s["pin"] = bool(pin)
        s["last"] = date  # 가장 최근 회차의 고정 여부
        last_read[h] = max(last_read.get(h, ""), date)
        if isinstance(views, int) and views >= 0:
            s["pts"].append((date, views, _step(vt, views), ra))
    out, by_h = {}, {}
    for url, s in seen.items():
        try:
            fd = (today - datetime.strptime(s["found"], "%Y-%m-%d").date()).days
        except ValueError:
            fd = None
        g = {"found": s["found"], "found_days": max(0, fd) if fd is not None else None, "cmp": "wait"}
        pts = s["pts"]
        if s["pin"]:
            g["pinned"] = True  # 📌 고정 릴스(오래된 것일 수 있음) → 평소 · N배 · 추천에서 뺌(총괄 12/8)
        if s["last"] < last_read.get(s["h"], ""):
            g["stale"] = "window"  # 그 계정 최근 회차에 안 보임(화면 위 reels_cap 개 밖으로 밀림) → 값이 굳음
        if len(pts) >= 2:
            (d1, v1, p1, r1), (d2, v2, p2, r2) = pts[-2], pts[-1]
            try:
                days = (datetime.strptime(d2, "%Y-%m-%d") - datetime.strptime(d1, "%Y-%m-%d")).days
            except ValueError:
                days = 0
            hrs = _hours(r1, r2)  # 읽은 시각(분까지 · 12/9 부터)이 둘 다 있으면 날짜 대신 실제 시간 차로(시각 맞추기)
            if hrs is not None and hrs >= 6:
                days = round(hrs / 24, 2)
            if days > 0:
                gain = max(0, v2 - v1)
                try:
                    last = (today - datetime.strptime(d2, "%Y-%m-%d").date()).days
                except ValueError:
                    last = None
                g.update(cmp="ok", gain=gain, days=days, gain_day=round(gain / days), since=d1, last_days=last)
                if g.get("pinned") or g.get("stale"):
                    pass  # 보여 주기만 · 평소 · N배에 안 씀
                elif gain < max(p1, p2):  # 화면 숫자 반올림('27.8만' = 1,000 단위)보다 작은 변화 → '변화 작음' · 평소 · N배 · 추천에 안 씀(12/8)
                    g["small"] = True
                    g["step"] = max(p1, p2)
                else:
                    by_h.setdefault(s["h"], []).append(g["gain_day"])
        out[url] = g
    usual = {}
    for h, xs in by_h.items():
        if len(xs) >= USUAL_MIN:
            xs = sorted(xs)
            m = len(xs) // 2
            med = xs[m] if len(xs) % 2 else (xs[m - 1] + xs[m]) / 2
            if med > 0:
                usual[h] = med
    for url, g in out.items():
        u = usual.get(seen[url]["h"])
        if g["cmp"] == "ok" and u and not (g.get("small") or g.get("pinned") or g.get("stale")):
            g["usual"] = round(u)
            g["mult"] = round(g["gain_day"] / u, 1)
    return out


def rows(conn):
    """{handle: {name, posts, followers, private, date, reels[]}} — analyze 가 IG 계정 줄에 붙임
    릴스마다 growth() 값(found · found_days · cmp · gain_day · mult · usual)을 붙여요(12/8)"""
    try:
        ensure(conn)
        try:
            gr = growth(conn)
        except Exception:
            gr = {}
        out = {}
        for h, name, posts, fol, private, day, reels in conn.execute(
                "SELECT handle, name, posts, followers, private, date, reels FROM ig_personal"):
            try:
                rl = json.loads(reels or "[]")
            except ValueError:
                rl = []
            for r in rl:
                if isinstance(r, dict) and r.get("url") in gr:
                    r.update(gr[r["url"]])
                if isinstance(r, dict) and not r.get("thumb_local"):  # 12/21: 이번 파일에 표지 주소가 없어도 전에 받아 둔 같은 릴스 그림을 씀(호출 0)
                    try:
                        import thumbs
                        h0 = thumbs.have("ig", "p_" + _code(r.get("url")))
                        if h0:
                            r["thumb_local"] = h0
                    except Exception:
                        pass
            out[h] = {"name": name, "posts": posts, "followers": fol, "private": bool(private), "date": day, "reels": rl}
        return out
    except Exception:
        return {}
