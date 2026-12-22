"""사용자 개인 인스타 '저장 · 좋아요' 새것 → 취향 · 추적 후보 · 부계정 읽기 목록 (2026-12-08 · 총괄 · 사용자 지시)

- 파일: 루트 인스타_내저장_갱신/YYYY-MM-DD.json (비서2 · 월 · 목 9시 · git 밖 · 공개 금지 · 형식은 루트 인스타_내저장_갱신_읽는법.md)
- 이 파일 내용은 보기 사본 · 외부에 올리지 않아요. 맥 안(taste_profile · tracker.db · 맥 서버 '자동 추천' 탭)에서만 써요.
- 취향: 새로 저장한 계정 0.9 · 좋아요 0.7 · 같은 계정이 2번 넘으면 1 → taste_profile IG 계정 몫. 캡션 태그 → 태그 몫. 원본 오디오 이름 → profile["audio"].
- 새 계정 나누기(Meta business_discovery 가벼운 호출 · 한 번에 15곳 · 무료): 프로페셔널 → '자동 추천' 탭 추적 후보(누르면 넣기 · 자동 X)
  · 개인 → market_ext/읽기목록.json personal:true(부계정이 매일 9시 읽기). 닮은 계정(남의 원본 오디오 주인)은 후보로만.
"""
import json
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
DIR = HERE.parent / "인스타_내저장_갱신"
FILE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})\.json")
NAME_RE = re.compile(r"[a-z0-9._]{1,30}")
POST_RE = re.compile(r"https://www\.instagram\.com/(?:[a-z0-9._]{1,30}/)?(?:p|reel|reels)/[A-Za-z0-9_-]{5,40}/?")
TAG_RE = re.compile(r"[0-9a-z_À-ɏЀ-ӿ぀-ヿ㐀-鿿가-힣]{2,60}")
CTRL = re.compile(r"[\x00-\x1f\x7f​-‏‪-‮⁦-⁩]")
KST = timezone(timedelta(hours=9))
MAX_FILE = 2_000_000
CHECK_PER_RUN = 15
QUEUE_PER_DAY = 10   # 개인 계정 → 읽기 목록 하루 상한(없는 이름 · 지운 계정도 '개인'으로 보일 수 있어서)
NEVER = {"MY_MAIN_ACCOUNT_1", "MY_MAIN_ACCOUNT_2", "daram_gh", "ghs.contents2026"}  # 사용자 · 부계정 · 우리 팀 계정은 읽기 목록 · 후보에 넣지 않음 (MY_MAIN_ACCOUNT_* 는 새 환경에서 사용자 본인 계정 이름으로 바꿔요)


def _clean(v, n):
    return CTRL.sub("", str(v or "")).strip()[:n]


def posts():
    """모든 회차 파일의 새 게시물(주소로 한 번만) → [{date, source, url, username, tags, audio, original_audio}]"""
    out, seen = [], set()
    if not DIR.is_dir():
        return out
    lim = (datetime.now(KST) + timedelta(days=2)).strftime("%Y-%m-%d")
    for f in sorted(DIR.glob("*.json")):
        m = FILE_RE.fullmatch(f.name)
        if not m or m.group(1) > lim:
            continue
        try:
            if f.stat().st_size > MAX_FILE:
                continue
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            continue
        new = d.get("new") if isinstance(d, dict) else None
        if not isinstance(new, list):
            continue
        for x in new[:400]:
            if not isinstance(x, dict):
                continue
            url = str(x.get("url") or "")
            h = str(x.get("username") or "").strip().lstrip("@").lower()
            if not POST_RE.fullmatch(url) or not NAME_RE.fullmatch(h) or url in seen:
                continue
            seen.add(url)
            src = _clean(x.get("source"), 60)
            tags = x.get("tags") if isinstance(x.get("tags"), list) else []
            tg = []
            for t in tags[:40]:
                t = str(t or "").strip().lstrip("#").lower()
                if TAG_RE.fullmatch(t):
                    tg.append(t)
            out.append({"date": m.group(1), "source": "saved" if src.startswith("saved") else "liked" if src == "liked" else "other",
                        "url": url, "username": h, "tags": tg, "audio": _clean(x.get("audio"), 120),
                        "original_audio": x.get("original_audio") is True})
    return out


def taste_parts(ps=None):
    """→ (계정 몫 {이름: 0.7|0.9|1}, 태그 Counter(게시물 수), 원본 오디오 Counter)"""
    ps = posts() if ps is None else ps
    cnt, saved = Counter(), set()
    tags, audio = Counter(), Counter()
    for p in ps:
        h = p["username"]
        if h in NEVER:
            continue
        cnt[h] += 1
        if p["source"] == "saved":
            saved.add(h)
        tags.update(set(p["tags"]))
        if p["original_audio"] and p["audio"]:
            audio[p["audio"]] += 1
    acc = {h: (1.0 if n > 2 else 0.9 if h in saved else 0.7) for h, n in cnt.items()}
    return acc, tags, audio


def _owner(audio):
    """'이름 · 원본 오디오' 같은 글에서 원본 오디오 주인 이름(없으면 None)"""
    first = re.split(r"\s*[·•\-–—|]\s*", audio or "", maxsplit=1)[0].strip().lstrip("@").lower()
    return first if NAME_RE.fullmatch(first) and re.search(r"[._0-9]", first) else None


def ensure(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS ig_mysave_acc (handle TEXT PRIMARY KEY, kind TEXT, n_saved INTEGER, n_liked INTEGER,
                    followers INTEGER, name TEXT, why TEXT, first_date TEXT, checked TEXT, error TEXT)""")
    if "queued" not in {r[1] for r in conn.execute("PRAGMA table_info(ig_mysave_acc)")}:
        try:
            conn.execute("ALTER TABLE ig_mysave_acc ADD COLUMN queued TEXT")  # 읽기 목록에 넣은 날
        except Exception as e:
            if "duplicate column" not in str(e):
                raise


def step(conn, log=print):
    """수집 때(Instagram 08:50 · 12:50 · 16:50) 한 번: 새 계정 나누기(한 번에 15곳) → 개인은 읽기 목록 · 프로는 후보. 반환 요약"""
    import instagram
    import learnlog
    ensure(conn)
    instagram.ensure_tables(conn)
    ps = posts()
    out = {"posts": len(ps), "checked": 0, "pro": 0, "personal": 0, "queued": 0, "stopped": None}
    if not ps:
        return out
    listed = {r[0] for r in conn.execute("SELECT handle FROM ig_accounts")}
    per, sim = {}, {}
    for p in ps:
        h = p["username"]
        if h in NEVER:
            continue
        a = per.setdefault(h, {"s": 0, "l": 0, "d": p["date"], "why": "내 저장 · 좋아요"})
        a["s" if p["source"] == "saved" else "l"] += 1
        a["d"] = min(a["d"], p["date"])
        o = _owner(p["audio"]) if p["original_audio"] else None
        if o and o != h and o not in NEVER:
            sim.setdefault(o, {"s": 0, "l": 0, "d": p["date"], "why": f"닮은 계정: @{h} 게시물의 원본 오디오 주인", "sim": True})
    for o, a in sim.items():
        per.setdefault(o, a)  # 직접 저장 · 좋아요한 계정이면 그쪽이 먼저
    for h, a in per.items():
        kind0 = "similar" if a.get("sim") else None
        conn.execute("""INSERT INTO ig_mysave_acc (handle, kind, n_saved, n_liked, why, first_date) VALUES (?,?,?,?,?,?)
            ON CONFLICT(handle) DO UPDATE SET n_saved=excluded.n_saved, n_liked=excluded.n_liked,
                kind=CASE WHEN ig_mysave_acc.kind='similar' AND excluded.kind IS NULL THEN NULL ELSE ig_mysave_acc.kind END,
                why=CASE WHEN ig_mysave_acc.kind='similar' AND excluded.kind IS NULL THEN excluded.why ELSE ig_mysave_acc.why END""",
                     (h, kind0, a["s"], a["l"], a["why"], a["d"]))
    conn.commit()
    todo = [h for (h,) in conn.execute("SELECT handle FROM ig_mysave_acc WHERE checked IS NULL AND (kind IS NULL) ORDER BY n_saved + n_liked DESC, first_date")
            if h not in listed][:CHECK_PER_RUN]
    env = instagram._env()
    if todo and not (env.get("IG_PAGE_TOKEN") and env.get("IG_USER_ID")):
        out["stopped"] = "Meta 열쇠 없음"
        return out
    for h in todo:
        now = learnlog.now()
        try:
            d, usage = instagram._get(env["IG_USER_ID"], {"fields": f"business_discovery.username({h}){{username,name,followers_count}}",
                                                          "access_token": env["IG_PAGE_TOKEN"]})
            b = d.get("business_discovery") or {}
            if not b:
                raise instagram.NotPro("")
            conn.execute("UPDATE ig_mysave_acc SET kind='pro', followers=?, name=?, checked=?, error=NULL WHERE handle=?",
                         (b.get("followers_count") if isinstance(b.get("followers_count"), int) else None, _clean(b.get("name"), 80) or None, now, h))
            out["pro"] += 1
            if usage and usage >= 80:
                out["stopped"] = "Meta 사용률 80% 넘음(다음 회차에)"
        except instagram.NotPro:
            conn.execute("UPDATE ig_mysave_acc SET kind='personal', checked=?, error=NULL WHERE handle=?", (now, h))
            out["personal"] += 1
        except Exception as e:
            msg = instagram.scrub(e)[:120]
            if "한도" in msg or "열쇠" in msg or instagram.net_fail(msg):  # 잠깐 문제 → 이 계정은 다음 회차에 다시 · 이번 회차 멈춤
                conn.execute("UPDATE ig_mysave_acc SET error=? WHERE handle=?", (msg, h))
                out["stopped"] = msg[:80]
            else:  # 이 계정만의 문제 → 확인한 것으로 적고 다음 계정
                conn.execute("UPDATE ig_mysave_acc SET checked=?, error=? WHERE handle=?", (now, msg, h))
        out["checked"] += 1
        conn.commit()
        if out["stopped"]:
            break
    today = datetime.now(KST).strftime("%Y-%m-%d")  # 개인 계정 → 읽기 목록(하루 QUEUE_PER_DAY 곳)
    left = QUEUE_PER_DAY - conn.execute("SELECT COUNT(*) FROM ig_mysave_acc WHERE queued LIKE ?", (today + "%",)).fetchone()[0]
    for (h,) in conn.execute("SELECT handle FROM ig_mysave_acc WHERE kind='personal' AND queued IS NULL ORDER BY n_saved * 2 + n_liked DESC, first_date LIMIT ?",
                             (max(0, left),)).fetchall():
        try:
            new, _msg = learnlog.queue_read("instagram", f"https://www.instagram.com/{h}/", personal=True)
            out["queued"] += int(new)
            conn.execute("UPDATE ig_mysave_acc SET queued=? WHERE handle=?", (learnlog.now(), h))
        except ValueError as e:
            conn.execute("UPDATE ig_mysave_acc SET error=? WHERE handle=?", (str(e)[:120], h))
            break
    conn.commit()
    log(f"  · 인스타 내 저장: 새 게시물 {out['posts']} · 확인 {out['checked']}(프로 {out['pro']} · 개인 {out['personal']} → 읽기 목록 {out['queued']})"
        + (f" · 멈춤: {out['stopped']}" if out["stopped"] else ""))
    return out


def candidates(conn, limit=40):
    """맥 서버 '자동 추천' 탭용(사본에는 안 들어감): 추적 후보(프로) + 닮은 계정(후보로만)"""
    try:
        ensure(conn)
        listed = {r[0] for r in conn.execute("SELECT handle FROM ig_accounts WHERE active=1")}
        rows = conn.execute("""SELECT handle, kind, n_saved, n_liked, followers, name, why, first_date FROM ig_mysave_acc
                               WHERE kind IN ('pro', 'similar') ORDER BY kind='similar', n_saved * 2 + n_liked DESC, followers DESC LIMIT ?""",
                            (limit * 2,)).fetchall()
        st = dict(zip(("n", "pro", "personal", "similar", "wait"), conn.execute(
            """SELECT COUNT(*), SUM(kind='pro'), SUM(kind='personal'), SUM(kind='similar'), SUM(kind IS NULL AND checked IS NULL) FROM ig_mysave_acc""").fetchone()))
    except Exception:
        return {"items": [], "status": None}
    items = [{"handle": h, "kind": k, "saved": s or 0, "liked": l or 0, "followers": f, "name": nm, "why": w, "first": d}
             for h, k, s, l, f, nm, w, d in rows if h not in listed][:limit]
    files = sorted(p.name for p in DIR.glob("*.json")) if DIR.is_dir() else []
    return {"items": items, "status": {**{k: v or 0 for k, v in st.items()}, "files": len(files), "last": files[-1][:10] if files else None}}
