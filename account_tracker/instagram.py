"""Instagram 계정 수집 — Meta Graph API business_discovery (무료 · 공식 · 사용자 승인 2026-12-07)

- 대상: channels.txt(화면 '채널 · 계정 주소 넣기')의 instagram.com/<이름> 주소 · 최대 IG_MAX_ACCOUNTS 개(넘는 것은 '상한 넘음')
- 하루 1회(한국 날짜 기준 · 그날 이미 해 본 계정은 다시 안 함) + 화면에서 막 넣었을 때 1회 · 계정 하나 = API 1회
  (앱 호출 한도 시간당 약 200회 → 계정 사이 1초 쉼 · 응답 머리글 x-app-usage 가 80% 넘으면 멈추고 다음에)
- 가져오는 것: 계정(이름 · 팔로워 · 게시물 수 · 사진) + 최근 게시물 IG_MEDIA 개(글 · 올린 시각 · 좋아요 · 댓글 · 종류 · 주소 · 조회수(영상만))
- 프로페셔널(비즈니스 · 크리에이터) 계정만 돼요. 개인 · 나이 제한 계정은 '프로페셔널 계정이 아니라 못 모음'.
- 열쇠: 루트 .env 의 IG_PAGE_TOKEN(만료 없는 페이지 열쇠) · IG_USER_ID. 값은 화면 · 로그 · 오류에 나오지 않게 scrub(yt.EXTRA 에도 등록).
- '자료 접근 기한'(debug_token 의 data_access_expires_at)이 30일 안으로 다가오면 화면에 'Meta 앱 다시 로그인 필요'.
- 막히면 기존 자료는 그대로 두고 '수집 실패 · 날짜'. 사흘 연속 실패하면 logs/instagram_alert.txt + 화면 알림.
- 표: ig_accounts · ig_account_daily · ig_media · ig_media_daily (YouTube · TikTok 표는 건드리지 않음)
"""
import json
import sqlite3
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import blockflag
import sources
import thumbs
import yt

HERE = Path(__file__).resolve().parent
ENV = HERE.parent / ".env"
KST = timezone(timedelta(hours=9))
GRAPH = "https://graph.facebook.com/v21.0"
try:  # 12/16: 150 → 300 단계적(igcap.py · data/ig_cap.json · Meta 한도 오류 나면 바로 줄임)
    import igcap as _igcap
    IG_MAX_ACCOUNTS = _igcap.cap()
except Exception:  # noqa: BLE001
    IG_MAX_ACCOUNTS = 150   # (2026-12-07 인스타 저장 레퍼런스 묶음을 넣으며 30→150 · ig_ref.py)
IG_MEDIA = 25
PAUSE = 1.0
USAGE_STOP = 80          # x-app-usage 의 call_count 등이 80% 넘으면 그날은 멈춤
FAIL_ALERT_DAYS = 3
EXPIRY_WARN_DAYS = 30
SOURCE_NOTE = "Meta Graph API(business_discovery) · 공식 · 무료 · 프로페셔널 계정만"
ALERT = HERE / "logs" / "instagram_alert.txt"
LOG = HERE / "logs" / "instagram.log"
NAME_RE = re.compile(r"[A-Za-z0-9._]{1,30}")
IG_WIDE_N = 50           # 창 넓히기(12/8 · 총괄 승인): 최근 25개가 모두 30일 안인 계정만 50개(호출 수는 같음 · 1회)
FIELDS_T = ("business_discovery.username({u}){{username,name,biography,followers_count,media_count,profile_picture_url,"
            "media.limit(%d){{id,caption,timestamp,like_count,comments_count,media_type,permalink,view_count,thumbnail_url,media_url}}}}")
FIELDS = FIELDS_T % IG_MEDIA


def today():
    return datetime.now(KST).strftime("%Y-%m-%d")


def _env():
    """루트 .env 의 IG_* 읽기 · 값은 yt.EXTRA 에 넣어 scrub 되게"""
    env = {}
    if ENV.exists():
        for ln in ENV.read_text(encoding="utf-8").splitlines():
            ln = ln.strip()
            if ln.startswith("IG_") and "=" in ln:
                k, v = ln.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    for k, v in env.items():
        if len(v) >= 8 and k != "IG_TOKEN_EXPIRES":
            yt.EXTRA.add(v)
    return env


def scrub(text):
    _env()
    return yt.scrub(text)


def ensure_tables(conn):
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS ig_accounts (
        handle TEXT PRIMARY KEY,      -- 이름(@ 없이 · 소문자)
        entry TEXT, title TEXT, thumb TEXT, own INTEGER DEFAULT 0, active INTEGER DEFAULT 1, sort INTEGER DEFAULT 0,
        status TEXT,                  -- ok · error · notpro(프로페셔널 아님) · over(상한 넘음)
        error TEXT, fail_days INTEGER DEFAULT 0, last_try TEXT, last_ok TEXT, updated_at TEXT);
    CREATE TABLE IF NOT EXISTS ig_account_daily (date TEXT, handle TEXT, followers INTEGER, media_count INTEGER, PRIMARY KEY (date, handle));
    CREATE TABLE IF NOT EXISTS ig_media (
        media_id TEXT PRIMARY KEY, handle TEXT, caption TEXT, published TEXT, media_type TEXT, url TEXT);
    CREATE TABLE IF NOT EXISTS ig_media_daily (
        date TEXT, media_id TEXT, views INTEGER, likes INTEGER, comments INTEGER, at TEXT, PRIMARY KEY (date, media_id));
    CREATE TABLE IF NOT EXISTS ig_meta (k TEXT PRIMARY KEY, v TEXT);
    """)
    add_cols(conn, "ig_media")
    conn.commit()


def add_cols(conn, table):
    """thumb(그림 주소 · 서명이라 만료) · thumb_file(맥에 받아 둔 그림 · data/thumbs/ 기준 상대 경로) 칸 더하기(2026-12-08)"""
    for col in ("thumb", "thumb_file"):
        try:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} TEXT")
        except sqlite3.OperationalError as e:
            if "duplicate column" not in str(e):
                raise


def thumb_of(m):
    """영상 · 릴스는 thumbnail_url, 사진 · 묶음은 media_url(그림). 영상 파일 주소는 쓰지 않음"""
    t = m.get("thumbnail_url")
    if not t and m.get("media_type") != "VIDEO":
        t = m.get("media_url")
    return t if thumbs.ok_url(t) else None


def accounts():
    """목록의 Instagram 주소 → [(handle, entry, own)] (적힌 순서)"""
    out = []
    for x in sources.read_others():
        if x["platform"] == "instagram":
            p = sources.platform(x["entry"])
            if p and NAME_RE.fullmatch(p[1]):
                out.append((p[1].lower(), x["entry"], bool(x["own"])))
    return out


def net_fail(msg):
    """인터넷 끊김 · 시간 초과 · Meta 가 잠깐 막음('API access blocked' · 12/9 · 계정 탓이 아님) → 그 회차는 멈추고 다음 회차에 다시"""
    m = str(msg or "")
    return "연결 실패" in m or "연결 끊김" in m or "timed out" in m or "access blocked" in m or "쉬는 중" in m


BLOCKED = False  # Meta 가 개발자 계정 · 앱을 막음(12/14 · '계정 확인 필요') → 1시간 동안 남은 호출은 보내지 않음(더 의심받지 않게 · 서버처럼 오래 도는 곳도 1시간 뒤 다시 시도)
BLOCKED_AT = 0.0
BLOCK_NOTE = "Meta 오류 200: API access blocked. (Meta 개발자 계정 확인이 필요해요 · 이번 실행은 더 부르지 않음)"


PAUSE_FILE = HERE / "ig_pause.on"  # 있으면 IG Graph API 호출을 모두 멈춤(지우면 다시 · 12/14 총괄 · Meta 계정 확인 전)
PAUSE_NOTE = "Instagram 쉬는 중(Meta 개발자 계정 확인 전 · 호출 안 함 · 마지막 자료 그대로)"
DAY_STOP_NOTE = "Instagram 오늘은 멈춤(앞서 한도 · 막힘 · 열쇠 만료 · 재시도 없음 · 마지막 자료 그대로 · 내일 다시)"


def paused():
    return PAUSE_FILE.exists()


GENTLE_FILE = HERE / "ig_gentle.on"  # 첫 줄 = 마지막 날(YYYY-MM-DD) · 그날까지 '살살 모드'(12/14 Meta 막힘 풀린 뒤 · 계정 수집만 · 한 회차 GENTLE_N곳)
GENTLE_N = 45


def gentle():
    try:
        last = GENTLE_FILE.read_text(encoding="utf-8").split()[0]
    except (OSError, IndexError):
        return False
    return today() <= last


RUN_CAP = None   # 수집 늘리기 시험(12/16 · trial.py): 한 회차(프로세스)에 보내는 IG 호출 상한 · None = 상한 없음(예전)
RUN_USED = 0     # 이번 회차에 보낸 호출 수
RUN_OUT = False  # 상한에 닿음(막힘이 아님)


class BudgetOut(RuntimeError):
    """이번 회차 몫을 다 씀(막힘 아님 · 다음 회차에 이어서)"""


def _get(path, params):
    """Graph API GET · 반환 (json, 사용률 %) · 오류는 scrub 된 RuntimeError
    RUN_CAP 이 있으면 그만큼 보낸 뒤에는 사용률을 100 으로 알려(부르는 쪽이 80% 멈춤 규칙으로 조용히 멈춤) · 그 뒤 호출은 BudgetOut"""
    global BLOCKED, BLOCKED_AT, RUN_USED, RUN_OUT
    if RUN_CAP is not None and RUN_USED >= RUN_CAP:
        RUN_OUT = True
        raise BudgetOut(f"이번 회차 호출 한도({RUN_CAP}회)를 다 썼어요 · 다음 회차에 이어서")  # '한도' 낱말 → 부르는 쪽 반복이 바로 멈춤(Meta 막힘 표시는 안 함)
    if paused():  # 총괄 지시 12/14: Meta 개발자 계정 확인 전까지 IG Graph API 를 한 번도 부르지 않음
        raise RuntimeError(PAUSE_NOTE)
    # 12/16 막혔을_때.md: 한도 · 막힘 · 열쇠 만료면 그날 IG 끝(재시도 없음)
    if blockflag.stopped("instagram"):
        raise RuntimeError(DAY_STOP_NOTE)
    if BLOCKED and time.time() - BLOCKED_AT < 3600:
        raise RuntimeError(BLOCK_NOTE)
    BLOCKED = False
    u = f"{GRAPH}/{path}?{urllib.parse.urlencode(params)}"
    RUN_USED += 1
    try:
        with urllib.request.urlopen(u, timeout=30) as r:
            body, head = r.read(), r.headers
    except urllib.error.HTTPError as e:
        body, head = e.read() or b"{}", e.headers
    except urllib.error.URLError as e:
        raise RuntimeError(scrub(f"연결 실패: {e.reason}")) from None
    except (TimeoutError, ConnectionError, OSError) as e:  # 읽다가 시간 초과 · 끊김도 '연결 실패'(인터넷 끊김 · 12/8 점검) → 받는 쪽이 다음 회차에 다시
        raise RuntimeError(scrub(f"연결 끊김: {e}")) from None
    try:
        d = json.loads(body)
    except ValueError:
        raise RuntimeError("Meta 응답을 읽지 못했어요") from None
    usage = 0
    try:
        usage = max(json.loads(head.get("x-app-usage") or "{}").values() or [0])
    except (ValueError, TypeError, AttributeError):
        pass
    if "error" in d:
        e = d["error"]
        sub, code = e.get("error_subcode"), e.get("code")
        em = str(e.get("message") or "")
        if code == 200 and ("access blocked" in em or "on behalf of user" in em):
            BLOCKED, BLOCKED_AT = True, time.time()
            blockflag.stop("instagram", "Meta 오류 200 access blocked")
            raise RuntimeError(BLOCK_NOTE)
        if sub == 2207013 or code == 110:
            raise NotPro("계정을 찾지 못했어요(이름이 틀렸거나 프로페셔널 계정이 아니라 못 모음 · 개인 · 나이 제한 계정은 안 돼요)")
        if code in (4, 17, 32, 613):
            blockflag.stop("instagram", f"Meta 호출 한도(코드 {code})")
            raise RuntimeError("Meta 호출 한도에 걸렸어요(오늘은 Instagram 멈춤 · 내일 다시)")
        if code == 190:
            blockflag.stop("instagram", "Meta 열쇠 만료 · 무효(190)")
            blockflag.flag("instagram", "Meta 열쇠 만료 · 무효(오류 190) · Instagram 수집 멈춤(기존 자료 그대로)",
                           "Meta 화면에서 다시 로그인해 주세요")
            raise RuntimeError("Meta 열쇠가 만료 · 무효예요(Meta 앱 다시 로그인 필요)")
        raise RuntimeError(scrub(f"Meta 오류 {code}: {e.get('error_user_msg') or e.get('message') or ''}")[:200])
    if RUN_CAP is not None and RUN_USED >= RUN_CAP:
        RUN_OUT = True
        usage = max(usage, 100)
    return d, usage


class NotPro(RuntimeError):
    pass


def widen_set(conn):
    """최근 게시물 25개가 모두 30일 안인 계정 → {handle}(이번 달 게시물이 창 밖으로 밀림)"""
    cut = (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%S")
    out = set()
    for (h,) in conn.execute("SELECT handle FROM ig_accounts WHERE active=1").fetchall():
        pubs = [r[0] for r in conn.execute("SELECT published FROM ig_media WHERE handle=? AND published IS NOT NULL ORDER BY published DESC LIMIT ?", (h, IG_MEDIA))]
        if len(pubs) >= IG_MEDIA and min(pubs) >= cut:
            out.add(h)
    return out


def fetch(handle, n=None):
    """business_discovery 로 공개 프로페셔널 계정 정보 + 최근 게시물. 반환 (계정 dict, 사용률) · n = 게시물 수(기본 IG_MEDIA · 넓히기 IG_WIDE_N)"""
    if not NAME_RE.fullmatch(handle or ""):
        raise RuntimeError("Instagram 이름 형식이 맞지 않아요")
    env = _env()
    if not env.get("IG_PAGE_TOKEN") or not env.get("IG_USER_ID"):
        raise RuntimeError("루트 .env 에 IG_PAGE_TOKEN · IG_USER_ID 가 없어요")
    n = n if n in (IG_MEDIA, IG_WIDE_N) else IG_MEDIA
    d, usage = _get(env["IG_USER_ID"], {"fields": (FIELDS_T % n).format(u=handle), "access_token": env["IG_PAGE_TOKEN"]})
    b = d.get("business_discovery")
    if not b:
        raise NotPro("프로페셔널 계정이 아니라 못 모음")
    return b, usage


def save(conn, handle, b):
    day, at = today(), datetime.now(KST).isoformat(timespec="seconds")
    conn.execute("INSERT OR REPLACE INTO ig_account_daily VALUES (?,?,?,?)", (day, handle, b.get("followers_count"), b.get("media_count")))
    media = (b.get("media") or {}).get("data") or []
    jobs = []
    for m in media:
        if not m.get("id"):
            continue
        ts = m.get("timestamp")  # 2026-12-02T20:01:03+0000
        pub = datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S%z").astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if ts else None
        th = thumb_of(m)
        conn.execute("""INSERT INTO ig_media (media_id, handle, caption, published, media_type, url, thumb) VALUES (?,?,?,?,?,?,?)
            ON CONFLICT(media_id) DO UPDATE SET caption=excluded.caption, published=COALESCE(excluded.published, ig_media.published),
            media_type=excluded.media_type, url=excluded.url, thumb=COALESCE(excluded.thumb, ig_media.thumb)""",
                     (m["id"], handle, (m.get("caption") or "")[:500], pub, m.get("media_type"), m.get("permalink"), th))
        cands = [u for u in [m.get("thumbnail_url")] + ([m.get("media_url")] if m.get("media_type") != "VIDEO" else []) if thumbs.ok_url(u)]
        if cands and _thumb_retry_ok(conn, m["id"], day):  # thumbnail_url → media_url(사진) 순 · 실패는 하루 1번 · 최대 3일(12/8)
            jobs.append(("ig", m["id"], list(dict.fromkeys(cands))))
        conn.execute("INSERT OR REPLACE INTO ig_media_daily VALUES (?,?,?,?,?,?)",
                     (day, m["id"], m.get("view_count"), m.get("like_count"), m.get("comments_count"), at))
    conn.commit()
    need = [j[1] for j in jobs if not thumbs.have("ig", j[1])][:40]
    got = thumbs.fetch_many(jobs, limit=40)  # 받은 즉시 그림 파일로(서명 주소 만료 대비)
    # 영상인데 Meta 가 표지 주소(thumbnail_url)를 안 준 것: 영상 파일 주소(media_url · 같은 호출 결과)의 1초 장면을 그림으로(12/8 · 계정마다 5개까지 · 새 호출 0)
    fr = 0
    for m in media:
        if fr >= 5:
            break
        mid = m.get("id")
        if (mid and m.get("media_type") == "VIDEO" and not m.get("thumbnail_url") and thumbs.ok_url(m.get("media_url"))
                and not thumbs.have("ig", mid) and mid not in got and _thumb_retry_ok(conn, mid, day)):
            fr += 1
            r = thumbs.frame("ig", mid, m["media_url"])
            if r:
                got[mid] = r
            elif mid not in need:
                need.append(mid)
    for mid, r in got.items():
        conn.execute("UPDATE ig_media SET thumb_file=? WHERE media_id=?", (r, mid))
    for mid in need:
        if mid not in got:
            conn.execute("""INSERT INTO ig_thumb_try VALUES (?,1,?) ON CONFLICT(media_id) DO UPDATE SET
                tries = tries + (CASE WHEN last_day = excluded.last_day THEN 0 ELSE 1 END), last_day = excluded.last_day""", (mid, day))
    conn.commit()
    return len(media)


def _thumb_retry_ok(conn, mid, day):
    conn.execute("CREATE TABLE IF NOT EXISTS ig_thumb_try (media_id TEXT PRIMARY KEY, tries INTEGER, last_day TEXT)")
    r = conn.execute("SELECT tries, last_day FROM ig_thumb_try WHERE media_id=?", (mid,)).fetchone()
    return not r or (r[0] < 3 and r[1] != day)


def _log(line):
    LOG.parent.mkdir(exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(f"{datetime.now(KST).strftime('%Y-%m-%d %H:%M')} KST · {line}\n")


def collect(conn, only=None, force=False, log=print, max_calls=None):
    """하루 1회 수집. only=[handle] 이면 그 계정만(화면에서 막 넣었을 때 · force=True). 반환 {ok, failed, notpro, skipped, over, alerts}"""
    ensure_tables(conn)
    accs = accounts()
    keep = {h for h, _e, _o in accs}
    conn.execute(f"UPDATE ig_accounts SET active=0 WHERE handle NOT IN ({','.join('?' * len(keep)) or 'NULL'})", list(keep))
    out = {"ok": [], "failed": [], "notpro": [], "skipped": 0, "over": [], "alerts": []}
    first = True
    try:
        wide = widen_set(conn) if not only else set()
    except Exception:
        wide = set()
    if wide:
        log(f"  · 창 넓히기: 최근 25개가 모두 30일 안인 계정 {len(wide)}곳은 {IG_WIDE_N}개씩(호출 수 같음)")
    order = list(enumerate(accs))
    if RUN_CAP is not None and not only:  # 수집 늘리기 시험(12/16): 상한 안 계정을 가장 오래 안 읽은 것부터(상한 판단은 목록 순번 그대로)
        _upd = {r[0]: r[1] or "" for r in conn.execute("SELECT handle, updated_at FROM ig_accounts")}
        order.sort(key=lambda x: (x[0] >= IG_MAX_ACCOUNTS, _upd.get(x[1][0], "")))
    for i, (h, entry, own) in order:
        conn.execute("""INSERT INTO ig_accounts (handle, entry, own, active, sort, status) VALUES (?,?,?,1,?,NULL)
            ON CONFLICT(handle) DO UPDATE SET entry=excluded.entry, own=excluded.own, active=1, sort=excluded.sort""", (h, entry, int(own), i))
        if i >= IG_MAX_ACCOUNTS:
            conn.execute("UPDATE ig_accounts SET status='over', error=? WHERE handle=?", (f"Instagram 계정은 {IG_MAX_ACCOUNTS}개까지만 모아요", h))
            out["over"].append(h)
            continue
        if only and h not in only:
            continue
        last = conn.execute("SELECT last_try, status, fail_days FROM ig_accounts WHERE handle=?", (h,)).fetchone()
        if not force and last and last[0] == today():
            out["skipped"] += 1
            continue
        if not force and last and last[1] == "notpro" and last[0] and last[0] >= (datetime.now(KST) - timedelta(days=7)).strftime("%Y-%m-%d"):
            out["skipped"] += 1  # 프로페셔널 아님은 일주일에 한 번만 다시 봄(호출 아끼기)
            continue
        conn.commit()
        if max_calls is not None and len(out["ok"]) + len(out["failed"]) + len(out["notpro"]) >= max_calls:
            out["skipped"] += 1  # 살살 모드 상한 → 다음 회차에
            continue
        if not first:
            time.sleep(PAUSE)
        first = False
        try:
            if h in wide:
                try:
                    b, usage = fetch(h, IG_WIDE_N)
                except NotPro:
                    raise
                except Exception:  # 넓힌 요청이 실패하면(자료가 너무 많음 등) 그날은 보통 개수로 한 번 더(검토 12/8)
                    wide.discard(h)
                    time.sleep(PAUSE)
                    b, usage = fetch(h, None)
            else:
                b, usage = fetch(h, None)
            n = save(conn, h, b)
            conn.execute("""UPDATE ig_accounts SET title=?, thumb=?, status='ok', error=NULL, fail_days=0, last_try=?, last_ok=?, updated_at=?
                WHERE handle=?""", (sources.clean_name(b.get("name")) or b.get("username") or h, b.get("profile_picture_url"), today(), today(),
                                    datetime.now(KST).isoformat(timespec="seconds"), h))
            out["ok"].append(h)
            log(f"  ✓ Instagram {h} · 팔로워 {b.get('followers_count')} · 최근 게시물 {n}개")
            _log(f"{h} 성공 {n}개")
            if usage >= USAGE_STOP:
                log(f"  · Instagram 호출 한도 {usage}% → 나머지는 다음에")
                _log(f"한도 {usage}% 라 멈춤")
                break
        except NotPro as e:  # 프로페셔널 아님 · 없는 이름: 실패로 세지 않고 상태만
            conn.execute("UPDATE ig_accounts SET status='notpro', error=?, last_try=?, updated_at=? WHERE handle=?",
                         (str(e)[:200], today(), datetime.now(KST).isoformat(timespec="seconds"), h))
            out["notpro"].append(h)
            log(f"  · Instagram {h}: {e}")
            _log(f"{h} 못 모음: {e}")
        except Exception as e:
            msg = scrub(e)[:200]
            if isinstance(e, BudgetOut):  # 이번 회차 몫 다 씀 → 실패로 세지 않고 다음 회차에
                out["skipped"] += 1
                break
            if BLOCKED or paused() or blockflag.stopped("instagram"):  # 계정 탓이 아니라(12/16 · 한도 · 열쇠 만료도 그날 멈춤) Meta 가 우리를 막음 · 쉬는 중 → 계정 실패로 세지 않고 이번 회차 멈춤
                log(f"  ✗ Instagram: {msg}")
                _log(f"멈춤: {msg}")
                out["stop"] = msg
                break
            prev_try, prev_status, prev_fail = last or (None, None, 0)
            yday = (datetime.fromisoformat(today()) - timedelta(days=1)).strftime("%Y-%m-%d")
            fails = (prev_fail or 0) + 1 if (prev_status == "error" and prev_try in (yday, today())) else 1
            if prev_try == today() and prev_status == "error":
                fails = prev_fail or 1
            conn.execute("UPDATE ig_accounts SET status='error', error=?, fail_days=?, last_try=?, updated_at=? WHERE handle=?",
                         (msg, fails, today(), datetime.now(KST).isoformat(timespec="seconds"), h))
            out["failed"].append(h)
            log(f"  ✗ Instagram {h}: {msg}")
            _log(f"{h} 실패({fails}일째): {msg}")
            if fails >= FAIL_ALERT_DAYS:
                line = f"{today()} Instagram {h} {fails}일 연속 수집 실패: {msg}"
                out["alerts"].append(line)
                ALERT.parent.mkdir(exist_ok=True)
                with ALERT.open("a", encoding="utf-8") as f:
                    f.write(line + "\n")
        conn.commit()
    conn.commit()
    try:  # 못 읽는 계정(notpro)은 비서 읽기 목록으로 넘김(12/8 · 총괄 · 넘겨주기 규칙)
        import learnlog
        learnlog.sync_personal_ig(conn, log)
    except Exception as e:
        log(f"  · IG 읽기 목록 넘기기 실패({type(e).__name__})")
    if not only:  # 추천 후보: 캡션 @언급 계정 확인(suggest.py · 정기 수집 회차만 · 하루 21회 상한 · 12/8 · 총괄) — 화면 '주소 넣기' 길에서는 안 부름
        try:
            import suggest
            suggest.ig_mentions(conn, log)
        except Exception as e:
            log(f"  · IG 언급 계정 확인 실패({type(e).__name__})")
        try:  # 바깥 IG 게시물 표지 · 계정 소개 찾기(12/8 · 총괄 · 하루 40계정 · 남는 몫만 · 사용률 70% 면 멈춤 · ig_lookup.py)
            import ig_lookup
            ig_lookup.run(conn, log)
        except Exception as e:
            log(f"  · IG 표지 찾기 실패({type(e).__name__})")
    return out


def check_expiry(conn, force=False):
    """열쇠의 '자료 접근 기한' 확인(하루 1번 · debug_token) → {"expires": 'YYYY-MM-DD' | None, "days": n, "warn": 문구 | None}"""
    ensure_tables(conn)
    row = conn.execute("SELECT v FROM ig_meta WHERE k='data_access'").fetchone()
    info = json.loads(row[0]) if row else {}
    if force or info.get("checked") != today():
        env = _env()
        try:
            if not (env.get("IG_PAGE_TOKEN") and env.get("IG_APP_ID") and env.get("IG_APP_SECRET")):
                raise RuntimeError("열쇠 없음")
            d, _u = _get("debug_token", {"input_token": env["IG_PAGE_TOKEN"], "access_token": f"{env['IG_APP_ID']}|{env['IG_APP_SECRET']}"})
            dd = d.get("data") or {}
            ts = dd.get("data_access_expires_at")
            info = {"checked": today(), "valid": bool(dd.get("is_valid")),
                    "expires": datetime.fromtimestamp(ts, KST).strftime("%Y-%m-%d") if ts else None}
        except Exception as e:
            info = {"checked": today(), "valid": None, "expires": info.get("expires"), "error": scrub(e)[:120]}
        conn.execute("INSERT OR REPLACE INTO ig_meta VALUES ('data_access', ?)", (json.dumps(info),))
        conn.commit()
    out = {"expires": info.get("expires"), "days": None, "warn": None}
    if info.get("valid") is False:
        out["warn"] = "Meta 열쇠가 무효예요 — Meta 앱 다시 로그인 필요(Instagram 수집이 멈춰요)"
        blockflag.flag("instagram", "Meta 열쇠 무효(debug_token) · Instagram 수집 멈춤", "Meta 화면에서 다시 로그인해 주세요")
    if out["expires"]:
        days = (datetime.fromisoformat(out["expires"]).date() - datetime.now(KST).date()).days
        out["days"] = days
        if days <= EXPIRY_WARN_DAYS:
            out["warn"] = (f"Meta 앱 다시 로그인 필요 — Instagram 자료 접근 기한 {out['expires']}"
                           + (f"({days}일 남음)" if days >= 0 else "(지남 · 수집이 멈춰요)"))
    return out


def status_of(conn, handle):
    """화면 목록용 상태 한 줄"""
    ensure_tables(conn)
    r = conn.execute("SELECT status, last_try, last_ok, fail_days, error FROM ig_accounts WHERE handle=?", (handle.lower(),)).fetchone()
    md = lambda d: f"{int(d[5:7])}/{int(d[8:10])}" if d else ""
    if not r or not r[0]:
        return "수집 중 · 첫 수집 대기"
    if r[0] == "over":
        return f"상한({IG_MAX_ACCOUNTS}개) 넘음 · 수집 안 함"
    if r[0] == "notpro":
        return f"프로페셔널 계정이 아니라 못 모음 · {md(r[1])} 확인"
    if r[0] == "error":
        return f"수집 실패 · {md(r[1])}" + (f" ({r[3]}일 연속)" if (r[3] or 0) >= 2 else "") + (f" · 마지막 성공 {md(r[2])}" if r[2] else "")
    return f"수집 중 · {md(r[2])} 수집"


def history(conn, handle):
    """analyze 의 채널 하루 기록과 같은 모양: [{date, subs(=팔로워), views(None), videos(=게시물 수)}]"""
    return [{"date": d, "subs": f, "views": None, "videos": n} for d, f, n in conn.execute(
        "SELECT date, followers, media_count FROM ig_account_daily WHERE handle=? ORDER BY date", (handle,))]


def channel_rows(conn, handle, limit=50):
    """analyze.channel_rows 와 같은 모양. N배는 조회수로 재므로 조회수가 있는 게시물(릴스 · 영상)만 · 사진 · 묶음은 빼요"""
    rows = conn.execute("""SELECT m.media_id, m.caption, m.published, m.media_type, m.url, d.views, d.likes, d.comments, d.date, m.thumb, m.thumb_file
        FROM ig_media m JOIN ig_media_daily d ON d.media_id=m.media_id
        WHERE m.handle=? AND m.published IS NOT NULL AND d.views IS NOT NULL
        AND d.date=(SELECT MAX(date) FROM ig_media_daily WHERE media_id=m.media_id)
        ORDER BY m.published DESC LIMIT ?""", (handle, limit)).fetchall()
    out = []
    for r in rows:
        snaps = conn.execute("SELECT date, at, views FROM ig_media_daily WHERE media_id=? AND views IS NOT NULL ORDER BY date", (r[0],)).fetchall()
        prev = [x for x in snaps if x[0] < r[8]]
        gain = None
        if prev and r[5] is not None:
            dd = max(1, (datetime.fromisoformat(r[8]) - datetime.fromisoformat(prev[-1][0])).days)
            gain = round((r[5] - prev[-1][2]) / dd)
        title = re.sub(r"\s+", " ", r[1] or "").strip()[:120]
        out.append({"id": r[0], "title": title, "published": r[2], "duration": None, "is_short": True, "tags": [], "thumb": r[9] if thumbs.ok_url(r[9]) else None,
                    "thumb_local": thumbs.have("ig", r[0]) if r[10] else None,
                    "views": r[5], "likes": r[6], "comments": r[7], "gain_per_day": gain, "url": r[4], "platform": "instagram",
                    "_snaps": [(x[1] or x[0] + "T12:00:00+09:00", x[2]) for x in snaps]})
    return out


def media_counts(conn, handle):
    """최근 게시물 종류별 개수(화면 설명용)"""
    return dict(conn.execute("SELECT media_type, COUNT(*) FROM ig_media WHERE handle=? GROUP BY media_type", (handle,)).fetchall())
