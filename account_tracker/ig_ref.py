"""Instagram '레퍼런스(장르 밖) · 인스타 저장' 묶음 (2026-12-07 · 총괄 · 비서1 지시 · 사용자 승인)

재료: 루트 '인스타_저장목록_추적나눔_2026-12-07.txt'(git 밖 · 공개 금지) — 줄마다 [A]/[B]/[C] 아이디<TAB>저장 수<TAB>컬렉션
- [A] 91곳: 바로 추적(맨 위 ghs.contents2026 = 우리 팀)
- [B] 302곳([영감] · [그림] 한 번 저장): 프로페셔널 여부 · 팔로워를 하루 CHECK_DAILY 곳 안쪽으로 확인
      → 다 확인되면 팔로워 큰 순으로 A 와 합쳐 TRACK_MAX 곳까지 추적(channels.txt 에 더함 · 한 번만) · 남는 곳은 추천 후보
- [C] 647곳: 추천 후보로만(화면에서 [넣기]로 고르기 · 자동 추가 없음)
- 확인은 business_discovery(username · followers_count 만 · 무료 · 계정 하나 = 1회) · x-app-usage 가 USAGE_STOP% 넘으면 그날은 멈춤
  08:50 정기 수집(A · B+ 계정) 뒤 남은 몫으로 돌고, 12:50 · 16:50 에 한 번 더(같은 launchd · 실제 한도는 한 시간에 약 80회) — 하루 합계 CHECK_DAILY 를 넘지 않음
- 이 묶음 계정은 분류 'ref'(레퍼런스 · 장르 밖)로 따로 보여요 → 로블록스 · 애니 분류 · 자동 추천(YouTube 만)과 섞이지 않음
- 표: ig_ref (instagram.py 의 ig_* 표 · YouTube · TikTok 표는 그대로)
"""
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import instagram
import sources

HERE = Path(__file__).resolve().parent
SPLIT = HERE.parent / "인스타_저장목록_추적나눔_2026-12-07.txt"
KST = timezone(timedelta(hours=9))
TRACK_MAX = 150          # A + (B 중 팔로워 큰 곳) 추적 상한
CHECK_DAILY = 100        # B 확인 하루 상한(시간당 앱 한도 약 200회 안쪽)
PAUSE = 2.0
USAGE_STOP = instagram.USAGE_STOP
GROUP = "레퍼런스(장르 밖) · 인스타 저장"
LINE_RE = re.compile(r"^\[([ABC])\]\s+([A-Za-z0-9._]{1,30})\t(\d+)\t?(.*)$")


def today():
    return datetime.now(KST).strftime("%Y-%m-%d")


def ensure_tables(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS ig_ref (
        handle TEXT PRIMARY KEY, grp TEXT, saves INTEGER, colls TEXT, own INTEGER DEFAULT 0, sort INTEGER,
        check_status TEXT,            -- ok · notpro · error · NULL(확인 전)
        followers INTEGER, checked_at TEXT, error TEXT,
        tracked INTEGER DEFAULT 0     -- channels.txt 에 넣었는지
    )""")
    conn.execute("CREATE TABLE IF NOT EXISTS ig_ref_meta (k TEXT PRIMARY KEY, v TEXT)")


def parse(path=SPLIT):
    """나눔 파일 → [(grp, handle, saves, colls, own)] (이상한 줄은 건너뜀)"""
    out, seen = [], set()
    if not path.exists():
        return out
    for ln in path.read_text(encoding="utf-8").splitlines():
        m = LINE_RE.match(ln.strip("\r"))
        if not m:
            continue
        g, h, n, rest = m.group(1), m.group(2).lower(), int(m.group(3)), m.group(4)
        if h in seen or h.strip(".") == "":
            continue
        seen.add(h)
        own = "우리 팀" in rest
        colls = rest.split("\t")[0].strip()
        out.append((g, h, n, "" if own else colls, int(own)))
    return out


def load(conn):
    """나눔 파일을 표에 넣기(이미 있으면 묶음 · 저장 수만 갱신 · 확인 결과는 그대로) · 반환 개수"""
    ensure_tables(conn)
    rows = parse()
    for i, (g, h, n, colls, own) in enumerate(rows):
        conn.execute("""INSERT INTO ig_ref (handle, grp, saves, colls, own, sort) VALUES (?,?,?,?,?,?)
            ON CONFLICT(handle) DO UPDATE SET grp=excluded.grp, saves=excluded.saves, colls=excluded.colls, own=excluded.own, sort=excluded.sort""",
                     (h, g, n, colls, own, i))
    conn.commit()
    return len(rows)


def _url(h):
    return f"https://www.instagram.com/{h}/"


@sources._locked
def add_group(conn, grp="A", log=print):
    """그 묶음을 channels.txt 끝 한 덩어리로 더함(이미 있는 주소는 건너뜀) · 반환 더한 수"""
    ensure_tables(conn)
    have = {sources._key(ln) for ln in sources._lines() if ln.strip() and not ln.strip().startswith("#")}
    rows = conn.execute("SELECT handle, own FROM ig_ref WHERE grp=? ORDER BY own DESC, sort", (grp,)).fetchall()
    new = [(h, own) for h, own in rows if sources._key(_url(h)) not in have]
    if not new:
        return 0
    if sources.list_count() + len(new) > sources.LIST_MAX:
        raise ValueError(f"목록 상한 {sources.LIST_MAX}개를 넘어요")
    lines = sources._lines()
    if lines and lines[-1].strip():
        lines.append("")
    lines.append(f"# Instagram {GROUP} [{grp}] (2026-12-07 · 총괄 · 비서1 · 루트 '인스타_저장목록_추적나눔_2026-12-07.txt')")
    lines += [("우리팀: " if own else "") + _url(h) for h, own in new]
    sources._write(lines)
    conn.executemany("UPDATE ig_ref SET tracked=1 WHERE handle=?", [(h,) for h, _o in new])
    conn.commit()
    log(f"  Instagram [{grp}] {len(new)}곳을 목록에 더함")
    return len(new)


def check(conn, log=print):
    """B 묶음 확인(프로페셔널 · 팔로워) · 하루 CHECK_DAILY 곳까지 · 한도 넘으면 멈춤 → {checked, ok, notpro, failed, left}"""
    ensure_tables(conn)
    done_today = conn.execute("SELECT COUNT(*) FROM ig_ref WHERE checked_at=?", (today(),)).fetchone()[0]
    room = max(0, CHECK_DAILY - done_today)
    todo = [r[0] for r in conn.execute(
        "SELECT handle FROM ig_ref WHERE grp='B' AND (check_status IS NULL OR (check_status='error' AND checked_at<>?)) ORDER BY saves DESC, sort LIMIT ?",
        (today(), room))]
    out = {"checked": 0, "ok": 0, "notpro": 0, "failed": 0, "left": 0, "stopped": None}
    env = instagram._env()
    if not (env.get("IG_PAGE_TOKEN") and env.get("IG_USER_ID")):
        out["stopped"] = "열쇠 없음"
        return out
    for i, h in enumerate(todo):
        if i:
            time.sleep(PAUSE)
        status, fol, err, usage = None, None, None, 0
        try:
            d, usage = instagram._get(env["IG_USER_ID"], {"fields": f"business_discovery.username({h}){{username,followers_count}}",
                                                          "access_token": env["IG_PAGE_TOKEN"]})
            fol = (d.get("business_discovery") or {}).get("followers_count")
            status = "ok"
            out["ok"] += 1
        except instagram.NotPro as e:
            status, err = "notpro", str(e)[:200]
            out["notpro"] += 1
        except Exception as e:
            status, err = "error", instagram.scrub(e)[:200]
            out["failed"] += 1
            if instagram.net_fail(err):  # 인터넷 끊김: 확인 안 한 것으로 두고(하루 몫도 안 씀) 이번 회차 멈춤 → 다음 회차에 다시(12/8)
                conn.execute("UPDATE ig_ref SET error=? WHERE handle=?", (err, h))
                conn.commit()
                out["stopped"] = "인터넷 연결 실패 · 다음 회차에 다시"
                break
        conn.execute("UPDATE ig_ref SET check_status=?, followers=?, error=?, checked_at=? WHERE handle=?", (status, fol, err, today(), h))
        conn.commit()
        out["checked"] += 1
        if status == "error" and "한도" in (err or ""):
            out["stopped"] = "Meta 호출 한도"
            break
        if usage >= USAGE_STOP:
            out["stopped"] = f"호출 사용률 {usage}%"
            break
    out["left"] = conn.execute("SELECT COUNT(*) FROM ig_ref WHERE grp='B' AND check_status IS NULL").fetchone()[0]
    try:  # [B] 에서 프로페셔널 아님 → 비서 읽기 목록으로(12/8 · 총괄 · 넘겨주기 규칙)
        import learnlog
        out["queued_personal"] = learnlog.sync_personal_ig(conn, log)
    except Exception as e:
        log(f"  · IG 읽기 목록 넘기기 실패({type(e).__name__})")
    log(f"  Instagram 저장 [B] 확인: {out['checked']}곳(팔로워 확인 {out['ok']} · 프로페셔널 아님 {out['notpro']} · 실패 {out['failed']}) · 남은 {out['left']}곳"
        + (f" · 멈춤: {out['stopped']}" if out["stopped"] else ""))
    return out


def promote(conn, log=print):
    """B 확인이 다 끝나면(확인 전 0곳) 한 번만: 팔로워 큰 순으로 TRACK_MAX 까지 channels.txt 에 더함 → 더한 수"""
    ensure_tables(conn)
    if conn.execute("SELECT v FROM ig_ref_meta WHERE k='promoted'").fetchone():
        return 0
    if conn.execute("SELECT COUNT(*) FROM ig_ref WHERE grp='B' AND check_status IS NULL").fetchone()[0]:
        return 0
    n_a = conn.execute("SELECT COUNT(*) FROM ig_ref WHERE grp='A'").fetchone()[0]
    room = max(0, TRACK_MAX - n_a)
    pick = [r[0] for r in conn.execute("SELECT handle FROM ig_ref WHERE grp='B' AND check_status='ok' ORDER BY followers DESC LIMIT ?", (room,))]
    conn.executemany("UPDATE ig_ref SET grp='B+' WHERE handle=?", [(h,) for h in pick])  # B+ = B 중 추적으로 올린 곳
    conn.commit()
    n = add_group(conn, "B+", log) if pick else 0
    conn.execute("INSERT OR REPLACE INTO ig_ref_meta VALUES ('promoted', ?)", (f"{today()} · {n}곳",))
    conn.commit()
    return n


PROMOTE_DAY = 60   # 12/16: 확인(ok)된 저장 계정을 하루에 이만큼씩 추적으로(상한 igcap · 목록 상한 안 · 사람 몫 남김)
IP_RE = re.compile(r"roblox|blox|anime|anim|toon|cartoon|game|gaming|minecraft|fortnite|meme|brainrot|sprunki|pixel|art|draw|comic|manga|3d|blender", re.I)


def promote_more(conn, log=print):
    """[B] 확인이 다 끝나기를 기다리지 않고, 프로 계정으로 확인된 곳(ok)부터 하루 PROMOTE_DAY 곳씩 추적에 올림.
    순서: 우리 IP 말(아이디 · 저장 묶음 · 취향 ★) → 저장 많은 순 → 팔로워 큰 순. Instagram 상한(igcap)에서 10곳 · 목록 상한에서 20곳은 사람 몫으로 남김 → 더한 수"""
    ensure_tables(conn)
    if conn.execute("SELECT COUNT(*) FROM ig_ref_meta WHERE k=?", ("more_" + today(),)).fetchone()[0]:
        return 0
    L = sources.read_list()
    n_ig = sum(1 for x in L if x["platform"] == "instagram")
    room = min(PROMOTE_DAY, instagram.IG_MAX_ACCOUNTS - 10 - n_ig, sources.LIST_MAX - 20 - len(L))
    if room <= 0:
        return 0
    have = {sources._key(x["entry"]) for x in L}
    try:
        import taste
        sc = taste.Scorer(taste.load_profile())
    except Exception:  # noqa: BLE001
        sc = None
    rows = []
    for h, saves, colls, fol in conn.execute("SELECT handle, saves, colls, followers FROM ig_ref WHERE grp='B' AND check_status='ok' AND own=0"):
        if sources._key(_url(h)) in have:
            continue
        st = 0
        if sc:
            try:
                st = sc.score("instagram", f"{h} {colls or ''}", None, h, None)[1] or 0
            except Exception:  # noqa: BLE001
                st = 0
        rows.append((-(st + (1 if IP_RE.search(h) else 0)), -(saves or 0), -(fol or 0), h))
    pick = [h for *_k, h in sorted(rows)[:room]]
    if not pick:
        return 0
    conn.executemany("UPDATE ig_ref SET grp='B+' WHERE handle=?", [(h,) for h in pick])  # B+ = B 중 추적으로 올린 곳
    conn.commit()
    n = add_group(conn, "B+", log)
    conn.execute("INSERT OR REPLACE INTO ig_ref_meta VALUES (?, ?)", ("more_" + today(), f"{n}곳"))
    conn.commit()
    return n


def prepare(conn, log=print):
    """나눔 읽기 → A 넣기(처음 한 번) → 더한 수. 순서: prepare → (새로 넣은 A 수집) → check → promote → (B+ 수집)
    (A 수집이 B 확인보다 먼저여야 시간당 한도를 B 가 먼저 써 버리지 않음)"""
    if not SPLIT.exists():
        return 0
    load(conn)
    return add_group(conn, "A", log)


def ref_handles(conn):
    """이 묶음(우리 팀 제외) 아이디 집합 — analyze 가 분류 'ref' 로 씀"""
    try:
        return {r[0] for r in conn.execute("SELECT handle FROM ig_ref WHERE own=0")}
    except Exception:
        return set()


def payload(conn, tracked):
    """화면 '인스타 저장 추천 후보': 추적 안 하는 B · C (저장 많은 순) + B 확인 현황 + 못 모은 곳"""
    try:
        ensure_tables(conn)
        rows = conn.execute("SELECT handle, grp, saves, colls, check_status, followers FROM ig_ref ORDER BY grp, saves DESC, sort").fetchall()
    except Exception:
        return {"items": [], "note": ""}
    items = [{"handle": h, "url": _url(h), "grp": g, "saves": n, "colls": c, "check": s, "followers": f, "tracked": h in tracked}
             for h, g, n, c, s, f in rows if g in ("B", "C") and h not in tracked]
    b = [r for r in rows if r[1] in ("B", "B+")]
    prom = conn.execute("SELECT v FROM ig_ref_meta WHERE k='promoted'").fetchone()
    return {"items": items, "group": GROUP,
            "b_total": len(b), "b_checked": sum(1 for r in b if r[4]), "b_ok": sum(1 for r in b if r[4] == "ok"),
            "b_notpro": sum(1 for r in b if r[4] == "notpro"), "promoted": prom[0] if prom else None,
            "note": f"[B] 는 하루 {CHECK_DAILY}곳 안쪽으로 프로페셔널 · 팔로워를 확인해요. 다 확인되면 팔로워 큰 순으로 추적 {TRACK_MAX}곳까지 채우고, 나머지와 [C] 는 여기서 골라 넣어요."}
