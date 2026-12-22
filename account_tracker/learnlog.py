"""채널 학습 기록 · 빌리빌리 · 도우인 읽기 목록 (2026-12-08 · 총괄 · 채널학습_입력칸_제안_2026-12-08.md)

- learn_log: 화면에서 넣은 채널의 학습 기록(최근 것부터 · 지우지 않음) → 보고서 'learned'(최근 10) · 취향 '학습' 가중치
- 빌리빌리 · 도우인 주소는 API 를 쓰지 않아요(robots) → 루트 market_ext/읽기목록.json 에 {platform, url, added} 를 더하기만
  (비서가 주 2번 사람이 보는 공개 화면을 읽을 때 같이 읽어요)
"""
import contextlib
import fcntl
import json
import os
import re
import tempfile
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
READ_LIST = HERE.parent / "market_ext" / "읽기목록.json"
READ_MAX = 200
KST = timezone(timedelta(hours=9))
_LOCK = threading.Lock()
READ_MSG = {"bilibili": "내일 9시 읽기부터 들어가요", "douyin": "다음 월 · 목 9시 읽기부터 들어가요"}  # 빌리빌리 매일 9시 · 도우인 원본 계정은 월 · 목(사용자 결정 12/8)
PLAT_KO = {"youtube": "YouTube", "tiktok": "TikTok", "instagram": "Instagram", "bilibili": "빌리빌리", "douyin": "도우인"}


def now():
    return datetime.now(KST).strftime("%Y-%m-%d %H:%M")


def ensure(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS learn_log (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, platform TEXT, url TEXT,
                    key TEXT, name TEXT, state TEXT, msg TEXT, own INTEGER DEFAULT 0, done_at TEXT)""")
    cols = {r[1] for r in conn.execute("PRAGMA table_info(learn_log)")}
    for c, t in (("plus", "INTEGER"), ("plus_by", "TEXT"), ("via", "TEXT")):  # via 12/20: 'inbox' = 접수함으로 들어온 것  # 학습 효과: 그 학습 뒤 새로 ★★ 이상이 된 영상 수(12/8)
        if c not in cols:
            try:
                conn.execute(f"ALTER TABLE learn_log ADD COLUMN {c} {t}")
            except Exception as e:  # 다른 연결이 먼저 더했으면 그대로
                if "duplicate column" not in str(e):
                    raise


TAB = {"youtube": "youtube", "tiktok": "tiktok", "instagram": "instagram", "bilibili": "china", "douyin": "china"}


def set_plus(conn, lid, by):
    """by = {플랫폼: 수} — 학습 바로 뒤 리포트에서 새로 ★★ 이상이 된 영상 수"""
    if not lid:
        return
    ensure(conn)
    conn.execute("UPDATE learn_log SET plus=?, plus_by=? WHERE id=?", (sum(by.values()), json.dumps(by), lid))
    conn.commit()


def learn_gain(conn, days=7):
    """🏠 '+N': 최근 days 일 학습들의 plus 합 {since, by_platform, total, learns}"""
    out = {"since": None, "by_platform": {"youtube": 0, "tiktok": 0, "instagram": 0}, "total": 0, "learns": 0, "days": days,
           "rule": f"최근 {days}일 학습 칸으로 넣은 채널마다, 학습 바로 뒤 화면 자료에서 새로 ★★ 우리 취향(★2 이상)이 된 영상 수의 합"}
    try:
        ensure(conn)
        cut = (datetime.now(KST) - timedelta(days=days)).strftime("%Y-%m-%d %H:%M")
        rows = conn.execute("SELECT at, plus_by FROM learn_log WHERE state='done' AND plus_by IS NOT NULL AND at>=? ORDER BY at", (cut,)).fetchall()
    except Exception:
        return out
    for at, by in rows:
        out["since"] = out["since"] or (at or "")[:10]
        out["learns"] += 1
        try:
            for p, n in (json.loads(by) or {}).items():
                out["by_platform"][p] = out["by_platform"].get(p, 0) + int(n)
        except (ValueError, TypeError, AttributeError):
            pass
    out["total"] = sum(out["by_platform"].values())
    return out


def mark_stale(conn):
    """서버가 학습 도중 다시 켜졌으면 '학습 중'으로 남은 줄을 '실패(중단됨)'로 바꿈(지우지 않음)"""
    ensure(conn)
    conn.execute("UPDATE learn_log SET state='error', msg='서버가 다시 켜져 학습이 중단됐어요 · 목록에는 남아 있어 다음 수집 때 모아요', done_at=? "
                 "WHERE state='running'", (now(),))
    conn.commit()


def start(conn, platform, url, key, own=False, state="running", msg=None, name=None, via=None):
    ensure(conn)
    cur = conn.execute("INSERT INTO learn_log (at, platform, url, key, name, state, msg, own, via) VALUES (?,?,?,?,?,?,?,?,?)",
                       (now(), platform, url, (key or "").lower(), name, state, msg, int(bool(own)), via))
    conn.commit()
    return cur.lastrowid


def finish(conn, lid, state, msg=None, name=None, key=None):
    if not lid:
        return
    ensure(conn)
    import sources
    conn.execute("UPDATE learn_log SET state=?, msg=?, name=COALESCE(?, name), key=COALESCE(?, key), done_at=? WHERE id=?",
                 (state, (msg or "")[:300], sources.clean_name(name), (key or "").lower() or None, now(), lid))
    conn.commit()


def close_queued(conn):
    """'대기'(queued)로 남은 기록을 실제 수집 결과로 닫음(12/18 총괄 · 사용자 '계속 대기 · 목록') — 호출 0 · DB 만 봄
    · YouTube = channels(key = 채널 id) · TikTok = tt_accounts(@이름) · Instagram = ig_accounts(이름) · 넣은 뒤에 읽혔으면
      ok → 'done'(읽음 · 영상 N개) · error/novideo → 'error'(까닭) · 아직 안 읽힘 → 그대로(다음 수집 뒤 다시 봄)"""
    ensure(conn)
    rows = conn.execute("SELECT id, at, platform, key FROM learn_log WHERE state='queued' AND platform IN ('youtube','tiktok','instagram')").fetchall()
    n = 0
    for lid, at, plat, key in rows:
        key = (key or "").lstrip("@").lower()
        if not key:
            continue
        at16 = str(at or "")[:16]
        if plat == "youtube":
            r = conn.execute("SELECT channel_id, status, error, updated_at FROM channels WHERE lower(channel_id)=?", (key,)).fetchone()
            cnt = (lambda cid: conn.execute("SELECT COUNT(*) FROM videos WHERE channel_id=?", (cid,)).fetchone()[0])
        elif plat == "tiktok":
            r = conn.execute("SELECT handle, status, error, updated_at FROM tt_accounts WHERE lower(handle) IN (?, ?)", (key, "@" + key)).fetchone()
            cnt = (lambda h: conn.execute("SELECT COUNT(*) FROM tt_videos WHERE handle=?", (h,)).fetchone()[0])
        else:
            r = conn.execute("SELECT handle, status, error, updated_at FROM ig_accounts WHERE lower(handle)=?", (key,)).fetchone()
            cnt = (lambda h: conn.execute("SELECT COUNT(*) FROM ig_media WHERE handle=?", (h,)).fetchone()[0])
        if not r or not r[3] or str(r[3])[:16].replace("T", " ") < at16:
            continue  # 아직 넣은 뒤에 읽히지 않음
        if r[1] == "ok":
            conn.execute("UPDATE learn_log SET state='done', msg=?, done_at=? WHERE id=? AND state='queued'",
                         (f"읽음 · 영상 {cnt(r[0])}개", str(r[3])[:16].replace("T", " "), lid))
        elif r[1] in ("error", "novideo", "notpro", "fail"):
            why = {"novideo": "영상이 없어요", "notpro": "프로페셔널 계정이 아니에요"}.get(r[1]) or (str(r[2] or "") or "읽지 못했어요")
            conn.execute("UPDATE learn_log SET state='error', msg=?, done_at=? WHERE id=? AND state='queued'", (why[:200], str(r[3])[:16].replace("T", " "), lid))
        else:
            continue
        n += 1
    conn.commit()
    return n


def _blocked_now(site):
    """비서의 막힘 파일(market_ext/blocked_{site}_날짜.json)이 그 사이트의 마지막 읽기 파일보다 새로우면 그 '보이는 것' 한 줄(12/21 · 읽기만)"""
    try:
        d = Path(__file__).resolve().parent.parent / "market_ext"
        b = max(d.glob(f"blocked_{site}_*.json"), key=lambda f: f.stat().st_mtime, default=None)
        if not b:
            return None
        got = {"instagram": "instagram_personal_*.json"}.get(site, f"{site}_*.json")
        r = max(d.glob(got), key=lambda f: f.stat().st_mtime, default=None)
        if r and r.stat().st_mtime >= b.stat().st_mtime:
            return None
        if b.stat().st_size > 200_000:
            return None
        x = json.loads(b.read_text(encoding="utf-8"))
        seen = " ".join(str(y.get("seen") or "") for y in (x.get("blocked") or []) if isinstance(y, dict))
        return seen or "막힘"
    except Exception:
        return None


def wait_info(platform, state, at, msg=None):
    """대기 · 학습 중 줄의 wait_hours(넣은 뒤 지난 시간) · wait_reason(왜 기다리나 · 쉬운 말) — 12/21 총괄 · 끝난 줄은 {}"""
    if state not in ("queued", "running"):
        return {}
    try:
        t = datetime.strptime(str(at or "")[:16], "%Y-%m-%d %H:%M").replace(tzinfo=KST)
        h = round(max(0.0, (datetime.now(KST) - t).total_seconds() / 3600), 1)
    except ValueError:
        h = None
    if state == "running":
        why = "지금 읽는 중"
    elif platform in ("instagram", "bilibili", "douyin"):
        b = _blocked_now(platform)
        if b and platform == "instagram" and "로그인" in b:
            why = "Instagram 읽기 로그인이 풀려 있어요(다시 로그인하면 다음 읽기 때 들어가요)"
        elif b and ("캡차" in b or "captcha" in b.lower() or "验证" in b):
            why = "확인 창(캡차)이 떠서 못 읽었어요 · 다음 읽기 때 다시 해요"
        elif b:
            why = "읽기가 막혀 있어요 · 다음 읽기 때 다시 해요"
        elif "캡차" in (msg or ""):
            why = "확인 창(캡차)이 떠서 영상 목록을 아직 못 읽었어요 · 다음 읽기 때 이어서 해요"
        elif platform == "douyin":
            why = "다음 9시 읽기 때 들어가요(프로필은 하루 1곳씩 번갈아 읽어요)"
        else:
            why = "다음 9시 읽기 때 들어가요"
    else:
        why = "다음 정기 수집 때 들어가요"
    return {"wait_hours": h, "wait_reason": why}


def recent(conn, n=10):
    """보고서 · 보기 사본용 최근 n개(이름 · 플랫폼 · 날짜 · 상태)"""
    try:
        ensure(conn)
        rows = conn.execute("SELECT at, platform, url, name, state, msg, own, plus, via FROM learn_log ORDER BY id DESC LIMIT ?", (n,)).fetchall()
    except Exception:
        return []
    ko = {"running": "학습 중", "done": "끝", "error": "실패", "queued": "읽기 목록", "dup": "이미 학습함", "trial": "자동 추가 · 7일 시험", "trial_out": "시험 끝 · 뺌", "auto_out": "자동 학습 멈춤"}
    out = []
    for at, p, u, nm, st, m, o, pl, via in rows:
        x = {"at": at, "platform": p, "platform_ko": PLAT_KO.get(p, p), "tab": TAB.get(p, p), "url": u, "name": nm or u, "state": st,
             "state_ko": ko.get(st, st), "msg": (m or "")[:160], "own": bool(o)}
        if pl is not None:
            x["plus"] = pl
        if via:
            x["via"] = via
        x.update(wait_info(p, st, at, m))
        out.append(x)
    return out


def recent_cn(conn, n=30):
    """빌리 · 도우인 학습 줄(12/8 · 총괄 · 대시보드 🏠 '내가 넣은 채널'): 주소마다 가장 최근 한 줄 · 최근 순 n개
    {platform, url, id, at, added, state: queued|done|error, name(모르면 url), read_at, videos_n, tab:'china', …}"""
    try:
        ensure(conn)
        rows = conn.execute("""SELECT l.at, l.platform, l.url, l.key, l.name, l.state, l.msg, l.own, l.done_at, l.id, l.via FROM learn_log l
            WHERE l.platform IN ('bilibili', 'douyin') AND l.id = (SELECT MAX(id) FROM learn_log x WHERE x.platform=l.platform AND x.key=l.key)
            ORDER BY l.id DESC LIMIT ?""", (n,)).fetchall()
    except Exception:
        return []
    try:
        import china
        china.ensure(conn)
        ch = {r[0]: r[1:] for r in conn.execute("SELECT url, cid, name, last_read FROM cn_channels")}
        nv = dict(conn.execute("SELECT cid, COUNT(*) FROM cn_videos GROUP BY cid").fetchall())
    except Exception:
        ch, nv = {}, {}
    ko = {"running": "학습 중", "done": "읽음", "error": "실패", "queued": "대기", "dup": "이미 학습함"}
    out = []
    for at, p, u, k, nm, st, m, o, done, lid, via in rows:
        c = ch.get(u) or ch.get(k) or next((v for kk, v in ch.items() if kk.lower() == (k or "").lower()), None) if p == "bilibili" else ch.get(u)
        read_at, vn = None, 0
        if c:  # 비서가 이미 읽은 채널(전에 읽었거나 이번에 읽음) → 이름 · 읽음
            cid, cname, last = c
            nm, read_at, vn = cname or nm, last, nv.get(cid, 0)
            if st == "queued" and last and last >= (at or "")[:10]:  # 넣은 날 이후에 읽힘 → 기록도 '읽음'으로(채널 줄 learned 표시와 맞춤)
                st, m = "done", f"읽음 · 영상 {vn}개"
                try:
                    finish(conn, lid, "done", m, cname or None, k)
                except Exception:  # 기록이 잠겨 있어도 목록은 그대로 보여 줌(다음 다시 만들기 때 다시 적음)
                    pass
        elif st == "done":
            read_at = (done or "")[:10] or None
        x = {"platform": p, "platform_ko": PLAT_KO.get(p, p), "tab": "china", "url": u, "id": (u or "").rstrip("/").rsplit("/", 1)[-1],
             "at": at, "added": (at or "")[:10], "state": st if st in ("queued", "done", "error") else "queued",
             "state_ko": ko.get(st, st), "name": nm or u, "read_at": read_at, "videos_n": vn, "msg": (m or "")[:160], "own": bool(o)}
        if via:
            x["via"] = via
        x.update(wait_info(p, x["state"], at, m))
        out.append(x)
    return out


def recent_other(conn, n=30):
    """YouTube · TikTok · Instagram 학습 줄(12/8 · 총괄 · 모든 플랫폼 같은 흐름): 주소마다 가장 최근 한 줄 · 최근 순 n개
    칸은 recent_cn 과 같음(id · added · state · name · read_at · videos_n …) — name · videos_n 은 analyze 가 채널 줄로 채움"""
    try:
        ensure(conn)
        rows = conn.execute("""SELECT l.at, l.platform, l.url, l.key, l.name, l.state, l.msg, l.own, l.done_at, l.via FROM learn_log l
            WHERE l.platform IN ('youtube', 'tiktok', 'instagram') AND l.id = (SELECT MAX(id) FROM learn_log x WHERE x.platform=l.platform AND COALESCE(x.key, x.url)=COALESCE(l.key, l.url))
            ORDER BY l.id DESC LIMIT ?""", (n,)).fetchall()
    except Exception:
        return []
    ko = {"running": "학습 중", "done": "끝", "error": "실패", "queued": "대기", "dup": "이미 학습함", "trial": "자동 추가 · 7일 시험", "trial_out": "시험 끝 · 뺌", "auto_out": "자동 학습 멈춤"}
    return [{"platform": p, "platform_ko": PLAT_KO.get(p, p), "tab": TAB.get(p, p), "url": u, "key": k or "",
             "id": (k or u or "").rstrip("/").rsplit("/", 1)[-1], "at": at, "added": (at or "")[:10], "state": st,
             "state_ko": ko.get(st, st), "name": nm or u, "read_at": (done or "")[:10] or None if st in ("done", "dup") else None,
             "videos_n": None, "msg": (m or "")[:160], "own": bool(o), **({"via": via} if via else {}), **wait_info(p, st, at, m)}
            for at, p, u, k, nm, st, m, o, done, via in rows]


def learned(conn):
    """취향에 더할 '학습' 채널(우리 팀 · 실패 제외 · 지금도 목록에 있는 것만): {platform: {key, ...}}"""
    out = {"youtube": set(), "tiktok": set(), "instagram": set(), "bilibili": set(), "douyin": set()}  # 빌리 · 도우인도(12/8 · 열쇠 = 주소 소문자)
    try:
        rows = conn.execute("SELECT DISTINCT platform, key FROM learn_log WHERE state='done' AND own=0 AND key IS NOT NULL AND key<>'' "
                            "AND COALESCE(via, '')<>'auto'").fetchall()  # 12/21: 자동 추가로 통과한 곳(via auto)은 사람 학습(×3)에 안 섞음
    except Exception:
        return out
    for p, k in rows:
        if p in out:
            out[p].add(k)
    return out


def learned_auto(conn):
    """자동 학습(12/21 총괄 · 사용자 지시): 자동 추가 · 다른 자동 출처에서 성과로 통과한 곳(learn_log state done · via auto) — learned() 와 같은 모양
    · 취향에는 ×1(사람 학습 ×3 보다 낮게) · 전체 학습 태그의 30% 까지만(taste.build_profile) · 계정 몫은 안 줌(자기 영상을 스스로 올리지 않게)"""
    out = {"youtube": set(), "tiktok": set(), "instagram": set(), "bilibili": set(), "douyin": set()}
    try:
        rows = conn.execute("SELECT DISTINCT platform, key FROM learn_log WHERE state='done' AND own=0 AND key IS NOT NULL AND key<>'' "
                            "AND via='auto'").fetchall()
    except Exception:
        return out
    for p, k in rows:
        if p in out:
            out[p].add(k)
    human = learned(conn)
    for p in out:  # 사람이 직접 학습시킨 곳은 사람 몫(×3)으로만
        out[p] -= human.get(p, set())
    return out


def queue_read(platform, url, personal=False):
    """빌리빌리 · 도우인 → 읽기 목록에 더함. 반환 (새로 넣었나, 쉬운 말)"""
    with _LOCK, _file_lock():
        try:
            d = json.loads(READ_LIST.read_text(encoding="utf-8")) if READ_LIST.exists() else {}
        except (OSError, ValueError):
            raise ValueError("읽기 목록 파일을 읽지 못했어요(파일이 깨졌을 수 있어요 · 총괄에 알려 주세요).")
        if not isinstance(d, dict) or not isinstance(d.get("items", []), list):
            raise ValueError("읽기 목록 파일 모양이 달라요(덮어쓰지 않았어요 · 총괄에 알려 주세요).")
        items = d.get("items", [])
        same = (lambda a: a.lower() == url.lower()) if platform == "bilibili" and "space.bilibili.com" in url else (lambda a: a == url)  # 도우인 id · b23.tv 짧은 주소는 대소문자 구분
        if any(isinstance(x, dict) and same(str(x.get("url", ""))) for x in items):
            return False, "이미 읽기 목록에 있어요 · " + READ_MSG.get(platform, "다음 비서 읽기부터") + "."
        if len(items) >= READ_MAX:
            raise ValueError(f"읽기 목록은 {READ_MAX}곳까지예요. 안 보는 곳을 먼저 빼 주세요(총괄에 알려 주세요).")
        it = {"platform": platform, "url": url, "added": datetime.now(KST).strftime("%Y-%m-%d")}
        if personal:  # Instagram 개인 계정(공식 도구로 못 읽음) → IG 부계정 준비 뒤 비서가 내장 브라우저로 공개 프로필 읽기
            it["personal"] = True
        items.append(it)
        d.setdefault("note", "계정 추적 화면 · 🏠 학습 칸에서 넣은 빌리빌리 · 도우인 주소 + Instagram 개인 계정(personal:true · 부계정 준비 뒤)(API 안 씀 · 비서가 주 2번 공개 화면만 읽음 · 로그인 · 캡차 나오면 멈춤)")
        d["items"] = items
        d["updated"] = now()
        READ_LIST.parent.mkdir(parents=True, exist_ok=True)
        fd, tp = tempfile.mkstemp(dir=str(READ_LIST.parent), prefix=".읽기목록.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(json.dumps(d, ensure_ascii=False, indent=1))
            os.replace(tp, READ_LIST)
        except BaseException:
            try:
                os.unlink(tp)
            except OSError:
                pass
            raise
        if personal:
            return True, "내일 9시 읽기부터 들어가요(부계정으로 공개 릴스 화면을 읽어요)."
        return True, READ_MSG.get(platform, "다음 비서 읽기부터 들어가요") + " · API 는 쓰지 않아요."


IG_NEVER = {"MY_MAIN_ACCOUNT_1", "MY_MAIN_ACCOUNT_2", "daram_gh", "ghs.contents2026"}  # 사용자 · 부계정 · 우리 팀(ig_mysave.NEVER 와 같음)
try:
    import ig_mysave as _ms
    IG_NEVER |= set(_ms.NEVER)
except Exception:
    pass


@contextlib.contextmanager
def _file_lock():
    """맥의 여러 작업(서버 · 정기 수집 launchd)이 읽기 목록을 동시에 고치지 않게(12/8 보안 점검)"""
    READ_LIST.parent.mkdir(parents=True, exist_ok=True)
    with open(READ_LIST.parent / ".읽기목록.lock", "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def personal_ig_listed():
    """읽기 목록의 Instagram 개인 계정 이름들(소문자)"""
    try:
        d = json.loads(READ_LIST.read_text(encoding="utf-8")) if READ_LIST.exists() else {}
    except (OSError, ValueError):
        return set()
    out = set()
    for x in (d.get("items") or []) if isinstance(d, dict) else []:
        if isinstance(x, dict) and x.get("platform") == "instagram" and x.get("personal"):
            m = re.fullmatch(r"https://www\.instagram\.com/([a-z0-9._]{1,30})/", str(x.get("url") or "").lower())
            if m:
                out.add(m.group(1))
    return out


def sync_personal_ig(conn, log=lambda s: None):
    """넘겨주기(12/8 · 총괄 · 재발 방지): Meta 로 못 읽는 IG 계정(notpro · 개인이거나 이름 틀림)을 비서 읽기 목록에 빠짐없이.
    입구 = 정기 수집(ig_accounts notpro) · 저장 [B] 확인(ig_ref notpro) · 화면 학습(server) — 매 회차 전부 되짚고 없는 것만 더함(두 번 X) → 더한 수"""
    hs = []
    for q in ("SELECT handle FROM ig_accounts WHERE status='notpro' AND active=1 AND own=0 ORDER BY sort",
              "SELECT handle FROM ig_ref WHERE check_status='notpro' ORDER BY saves DESC, sort"):
        try:
            hs += [str(r[0] or "").strip().lstrip("@").lower() for r in conn.execute(q)]
        except Exception:
            pass
    have = personal_ig_listed()
    n = 0
    for h in dict.fromkeys(hs):
        if not re.fullmatch(r"[a-z0-9._]{1,30}", h) or h in IG_NEVER or h in have:
            continue
        try:
            new, _ = queue_read("instagram", f"https://www.instagram.com/{h}/", personal=True)
        except ValueError as e:  # 목록이 가득 · 파일 이상 → 이번엔 멈춤(다음 회차에 다시)
            log(f"  · IG 개인 계정 읽기 목록 넣기 멈춤: {e}")
            break
        if new:
            n += 1
            have.add(h)
    if n:
        log(f"  · Instagram 개인 · 못 읽는 계정 {n}곳을 비서 읽기 목록에 넣었어요(부계정 · 매일 9시 · 한 회차 10곳)")
    try:  # 목록 · 학습 기록에도(화면 Instagram ③ 에 보이게)
        import ig_personal
        ig_personal.adopt(conn, log)
    except Exception as e:
        log(f"  · IG 개인 계정 목록 넣기 실패({type(e).__name__})")
    return n


def learned_at(conn):
    """{(플랫폼, 열쇠 소문자): 학습 끝난 날짜} — 보고서 채널 줄에 learned:true · learned_at 붙이기(우리 팀 포함 · 표시용)"""
    try:
        rows = conn.execute("SELECT platform, key, MAX(COALESCE(done_at, at)) FROM learn_log WHERE state='done' AND key IS NOT NULL AND key<>'' "
                            "AND COALESCE(via, '')<>'auto' GROUP BY platform, key").fetchall()  # 12/21: 자동 학습은 따로(auto_learned)
    except Exception:
        return {}
    return {(p, k): (d or "")[:10] for p, k, d in rows}
