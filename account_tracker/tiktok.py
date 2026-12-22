"""TikTok 계정 수집 — 이 맥의 yt-dlp(무료) · 공개 정보만 (사용자 결정 2026-12-07)

- 대상: channels.txt(화면 '채널 · 계정 주소 넣기')의 TikTok 주소 · 최대 TT_MAX_ACCOUNTS 개(넘는 것은 '상한 넘음'으로 두고 안 모음)
- 하루 1회(한국 날짜 기준 · 이미 해 본 계정은 그날 다시 안 함) · 계정마다 최근 영상 TT_VIDEOS 개 · 계정 사이 5~10초 쉼
- 가져오는 것: 제목 · 조회수 · 좋아요 · 댓글 · 공유 · 저장 수 · 올린 시각 · 길이(있으면) · 영상 주소
- 하지 않는 것: 로그인 · 쿠키(--no-cookies · 브라우저 쿠키 X) · 로봇 확인 우회 · 프록시. 설정 파일도 무시(--ignore-config).
- 막히면(오류 · 빈 결과) 기존 자료는 그대로 두고 '수집 실패 · 날짜'. 다음 날 다시. 사흘 연속 실패하면 logs/tiktok_alert.txt 에 적고 화면에 알림.
- 표: tt_accounts · tt_videos · tt_video_daily (YouTube 의 channels · videos 표는 건드리지 않음 → 키워드 세션 내보내기 영향 없음)
"""
import json
import re
import random
import shutil
import sqlite3
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import sources
import thumbs

HERE = Path(__file__).resolve().parent
YTDLP = shutil.which("yt-dlp") or "/opt/homebrew/bin/yt-dlp"
KST = timezone(timedelta(hours=9))
TT_MAX_ACCOUNTS = 200   # (2026-12-07 팀 TikTok 팔로잉 167곳을 넣으며 20→200)
TT_VIDEOS = 15          # 계정당 최근 영상(20→15 · 요청 크기 줄임)
TT_WIDE_N = 30          # 창 넓히기(12/8 · 총괄 승인): 최근 15개가 모두 30일 안인 계정만 30개
WIDEN_OFF = Path(__file__).resolve().parent / "tt_widen.off"  # 이 파일이 있으면 넓히기 멈춤(막힘이 늘면 저절로 생김 · 지우면 다시 켜짐)
WIDEN_FAIL_STOP = 2     # 한 번 돌 때 넓힌 계정이 이만큼 실패(빈 결과 · 막힘 · 오류)하면 15 로 되돌림
PAUSE = (5, 9)          # 계정 사이 쉼(초) — 167곳이면 한 번에 약 25~30분(2026-12-07 첫 수집에 429 한 번 → 4~8 에서 늘림)
RUN_MINUTES = 50        # 한 번 돌 때 최대 시간 · 넘으면 나머지는 다음 실행(08:40 · 14:40)으로
STOP_AFTER_FAILS = 6    # 연달아 이만큼 실패하면 TikTok 이 막는 중으로 보고 멈춤(나머지는 다음 실행)
FAIL_ALERT_DAYS = 3
SOURCE_NOTE = "yt-dlp · 공개 정보 · 비공식이라 멈출 수 있음"
ALERT = HERE / "logs" / "tiktok_alert.txt"
LOG = HERE / "logs" / "tiktok.log"


def today():
    return datetime.now(KST).strftime("%Y-%m-%d")


def ensure_tables(conn):
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS tt_accounts (
        handle TEXT PRIMARY KEY,      -- '@이름'
        entry TEXT, title TEXT, thumb TEXT, own INTEGER DEFAULT 0, active INTEGER DEFAULT 1, sort INTEGER DEFAULT 0,
        status TEXT,                  -- ok · error · over(상한 넘음)
        error TEXT, fail_days INTEGER DEFAULT 0, last_try TEXT, last_ok TEXT, updated_at TEXT);
    CREATE TABLE IF NOT EXISTS tt_videos (
        video_id TEXT PRIMARY KEY, handle TEXT, title TEXT, published TEXT, duration_s INTEGER, thumb TEXT, url TEXT);
    CREATE TABLE IF NOT EXISTS tt_video_daily (
        date TEXT, video_id TEXT, views INTEGER, likes INTEGER, comments INTEGER, shares INTEGER, saves INTEGER, at TEXT,
        PRIMARY KEY (date, video_id));
    CREATE TABLE IF NOT EXISTS tt_suspect (     -- yt-dlp 숫자가 전날보다 줄었거나 0 → 의심(그날 기록은 tt_video_daily 에 안 덮고 여기 따로 남김)
        date TEXT, video_id TEXT, field TEXT, prev INTEGER, prev_date TEXT, new INTEGER, at TEXT, PRIMARY KEY (date, video_id, field));
    CREATE TABLE IF NOT EXISTS tt_check (       -- TikTok 공식 oEmbed 확인(의심 영상 · 새 영상만 · 키 없음 · 무료)
        video_id TEXT PRIMARY KEY, reason TEXT, added TEXT, checked_at TEXT, exists_ok INTEGER, author_ok INTEGER, note TEXT);
    """)
    # thumb_file: 맥에 받아 둔 표지 그림(data/thumbs/ 기준 'tt/<id>.jpg' · 2026-12-08)
    # music_*: 그 영상의 음원(같은 yt-dlp 목록 결과의 track · artists · album · 추가 호출 0 · 12/8 총괄 '음악 탭 재료')
    for col in ("thumb_file", "music_title", "music_artist", "music_album", "music_original"):
        try:
            conn.execute(f"ALTER TABLE tt_videos ADD COLUMN {col} {'INTEGER' if col == 'music_original' else 'TEXT'}")
        except sqlite3.OperationalError as e:
            if "duplicate column" not in str(e):
                raise
    conn.commit()


def accounts():
    """목록의 TikTok 주소 → [(handle, entry, own)] (적힌 순서)"""
    out = []
    for x in sources.read_others():
        if x["platform"] == "tiktok":
            p = sources.platform(x["entry"])
            if p:
                out.append((p[1], x["entry"], bool(x["own"])))
    return out


def _int(x):
    try:
        return int(x) if x not in (None, "") else None
    except (TypeError, ValueError):
        return None


def fetch(handle, n=None):
    """yt-dlp 로 공개 계정의 최근 영상 목록(평평한 목록 · 영상 파일 X). 반환 (계정 이름, [영상]) · n = 받을 개수(기본 TT_VIDEOS)"""
    n = n if isinstance(n, int) and 1 <= n <= TT_WIDE_N else TT_VIDEOS
    cmd = [YTDLP, "--ignore-config", "--no-cookies", "--no-cookies-from-browser", "--flat-playlist",
           "--playlist-end", str(n), "-J", "--no-warnings", "--", f"https://www.tiktok.com/{handle}"]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        err = (r.stderr or "").strip().splitlines()
        raise RuntimeError((err[-1] if err else f"yt-dlp 종료 코드 {r.returncode}")[:200])
    d = json.loads(r.stdout or "{}")
    ents = [e for e in (d.get("entries") or []) if e and e.get("id")]
    name = next((e.get("channel") for e in ents if e.get("channel")), None) or d.get("title") or handle
    return name, ents


def widen_set(conn):
    """최근 영상 15개가 모두 30일 안에 올라온 계정(이번 달 영상이 창 밖으로 밀림) → {handle}"""
    cut = (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = set()
    for h in [r[0] for r in conn.execute("SELECT handle FROM tt_accounts WHERE active=1")]:
        pubs = [r[0] for r in conn.execute("SELECT published FROM tt_videos WHERE handle=? AND published IS NOT NULL ORDER BY published DESC LIMIT ?",
                                           (h, TT_VIDEOS))]
        if len(pubs) >= TT_VIDEOS and min(pubs) >= cut:
            out.add(h)
    return out


NUM_FIELDS = ("views", "likes", "comments")
OEMBED = "https://www.tiktok.com/oembed?url="
OEMBED_MAX = 60       # 한 번 돌 때 공식 확인 최대 개수(천천히)
OEMBED_PAUSE = 1.5
NEW_DAYS = 7          # '새 영상' = 처음 본 영상 중 올린 지 7일 안
THUMB_DAYS = 365      # 표지 그림 파일은 올린 지 1년 안 영상만(수집 목록은 계정마다 최근 영상뿐 · 오래된 영상도 이번 달 TOP 에 들어서 · 한 장 약 22KB)


def _suspect(conn, vid, vals, day, at):
    """전날(가장 최근 다른 날 · 같은 날 이미 있으면 그것) 기록과 견줘 줄었거나 0 이면 의심 → 의심 필드 목록"""
    prev = conn.execute("SELECT date, views, likes, comments FROM tt_video_daily WHERE video_id=? AND date<=? ORDER BY date DESC LIMIT 1",
                        (vid, day)).fetchone()
    if not prev:
        return []
    bad = []
    for i, f in enumerate(NUM_FIELDS):
        old, new = prev[1 + i], vals[i]
        if old and (new is None or new == 0 or new < old):
            bad.append(f)
            conn.execute("INSERT OR REPLACE INTO tt_suspect VALUES (?,?,?,?,?,?,?)", (day, vid, f, old, prev[0], new, at))
    return bad


# 실패 까닭 나누기(2026-12-07 · 비서2 · 사용자 지시): 진짜 오류만 'error'(빨강 · 연속 실패 셈)
SOFT = {"ratelimit": "잠깐 막힘(429) · 다음 수집 때 다시", "private": "비공개 계정 · 일주일에 한 번만 확인",
        "novideo": "보이는 영상 0개 또는 확인 불가 · 일주일에 한 번만 확인"}
WEEKLY = ("private", "novideo")


def kind_of(msg):
    m = (msg or "").lower()
    if "429" in m or "too many requests" in m:
        return "ratelimit"
    if "private" in m or "비공개" in m or "10222" in m:
        return "private"
    if "secondary user id" in m or "빈 결과" in m:
        return "novideo"
    return "error"


def save(conn, handle, ents, check=True):  # check=False: 넓게 모으기 계정(tt_wide.py) — 공식 확인 줄에는 안 넣음
    day, at = today(), datetime.now(KST).isoformat(timespec="seconds")
    cutoff = (datetime.now(timezone.utc) - timedelta(days=NEW_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    th_cut = (datetime.now(timezone.utc) - timedelta(days=THUMB_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    jobs = []
    for e in ents:
        seen = conn.execute("SELECT 1 FROM tt_videos WHERE video_id=?", (e["id"],)).fetchone()
        ts = _int(e.get("timestamp"))
        pub = datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if ts else None
        cands = cover_cands(e)
        thumb = cands[0] if cands else None
        url = e.get("url") or e.get("webpage_url") or ""
        if not url.startswith("https://www.tiktok.com/"):  # 링크는 TikTok https 주소만(보안 점검 2026-12-07)
            url = f"https://www.tiktok.com/{handle}/video/{e['id']}"
        conn.execute("""INSERT INTO tt_videos (video_id, handle, title, published, duration_s, thumb, url) VALUES (?,?,?,?,?,?,?)
            ON CONFLICT(video_id) DO UPDATE SET title=excluded.title, published=COALESCE(excluded.published, tt_videos.published),
            duration_s=COALESCE(excluded.duration_s, tt_videos.duration_s), thumb=excluded.thumb, url=excluded.url""",
                     (e["id"], handle, e.get("title") or e.get("description"), pub, _int(e.get("duration")), thumb, url))
        mus = music_of(e)
        if mus:
            conn.execute("UPDATE tt_videos SET music_title=?, music_artist=?, music_album=?, music_original=? WHERE video_id=?", (*mus, e["id"]))
        if cands and pub and pub >= th_cut and thumb_retry_ok(conn, e["id"], day):
            jobs.append(("tt", e["id"], cands))
        vals = (_int(e.get("view_count")), _int(e.get("like_count")), _int(e.get("comment_count")))
        if check and _suspect(conn, e["id"], vals, day, at):  # 의심: 기존 기록은 덮지 않고(tt_video_daily 그대로) tt_suspect 에만 남김 → 공식 확인 줄에
            conn.execute("INSERT INTO tt_check (video_id, reason, added) VALUES (?,?,?) ON CONFLICT(video_id) DO UPDATE SET reason='suspect', added=excluded.added, checked_at=NULL",
                         (e["id"], "suspect", day))
            continue
        conn.execute("INSERT OR REPLACE INTO tt_video_daily VALUES (?,?,?,?,?,?,?,?)",
                     (day, e["id"]) + vals + (_int(e.get("repost_count")), _int(e.get("save_count")), at))
        if check and not seen and pub and pub >= cutoff:  # 새 영상 → 공식 확인 줄에
            conn.execute("INSERT OR IGNORE INTO tt_check (video_id, reason, added) VALUES (?,?,?)", (e["id"], "new", day))
    conn.commit()
    need = [j[1] for j in jobs if not thumbs.have("tt", j[1])][:40]  # 이번에 실제로 받아 볼 것(limit 40 과 같은 순서)
    got = thumbs.fetch_many(jobs, limit=40)  # 같은 yt-dlp 결과의 표지 주소로 바로 그림 파일(서명 만료 대비 · 새 TikTok 요청 0)
    for vid, r in got.items():
        conn.execute("UPDATE tt_videos SET thumb_file=? WHERE video_id=?", (r, vid))
    for vid in need:
        if vid not in got:  # 후보 모두 빈 그림 · 실패 → thumb_file 비움('그림 없음') · 다음 날 다시(최대 THUMB_TRIES 일)
            thumb_failed(conn, vid, day)
    conn.commit()


COVER_ORDER = ("cover", "dynamicCover", "originCover")  # 12/8 · originCover 가 3KB 빈 그림인 경우가 있어 맨 뒤로
THUMB_TRIES = 3


ORIGINAL_RE = re.compile(r"^\s*(original sound|original audio|오리지널 사운드|son original|sonido original|som original|suono originale|originalton|originalsound|оригинальный звук|оригінальний звук|oryginalny dźwięk|originální zvuk|originele audio|orijinal ses|eredeti hang|sunet original|الصوت الأصلي|เสียงต้นฉบับ|suara asli|tunog orihinal|âm thanh gốc|オリジナル楽曲|オリジナル音源|原声|原聲|原創音樂|原创音乐)(?=$|[\s\-–—:(（·•])", re.I)  # 12/8 · 러시아어 · 폴란드어 등 더함(취향 음원에 섞여 나옴)


def music_of(e):
    """yt-dlp 영상 줄 → (곡 이름, 가수, 앨범, 오리지널 사운드면 1) 또는 None(음원 칸 없음)"""
    t = e.get("track")
    if not isinstance(t, str) or not t.strip():
        return None
    arts = e.get("artists") if isinstance(e.get("artists"), list) else ([e["artist"]] if isinstance(e.get("artist"), str) else [])
    a = ", ".join(str(x).strip() for x in arts if str(x).strip())[:200] or None
    alb = e.get("album") if isinstance(e.get("album"), str) else None
    t = t.strip()[:200]
    return t, a, (alb or "")[:200] or None, 1 if ORIGINAL_RE.match(t) else 0


def cover_cands(e):
    """yt-dlp 표지 후보 주소 → cover · dynamicCover · originCover · 나머지 순(같은 주소는 한 번)"""
    ts = [t for t in (e.get("thumbnails") or []) if isinstance(t, dict) and isinstance(t.get("url"), str)]
    order = sorted(ts, key=lambda t: COVER_ORDER.index(t.get("id")) if t.get("id") in COVER_ORDER else len(COVER_ORDER))
    return list(dict.fromkeys(t["url"] for t in order))


def _thumb_try_table(conn):
    conn.execute("CREATE TABLE IF NOT EXISTS tt_thumb_try (video_id TEXT PRIMARY KEY, tries INTEGER, last_day TEXT)")


def thumb_retry_ok(conn, vid, day):
    """그림 다시 받기: 하루 1번 · 최대 THUMB_TRIES 일(실패 기록이 있을 때만 제한)"""
    _thumb_try_table(conn)
    r = conn.execute("SELECT tries, last_day FROM tt_thumb_try WHERE video_id=?", (vid,)).fetchone()
    return not r or (r[0] < THUMB_TRIES and r[1] != day)


def thumb_failed(conn, vid, day):
    _thumb_try_table(conn)
    conn.execute("""INSERT INTO tt_thumb_try VALUES (?,1,?) ON CONFLICT(video_id) DO UPDATE SET
        tries = tries + (CASE WHEN last_day = excluded.last_day THEN 0 ELSE 1 END), last_day = excluded.last_day""", (vid, day))


def verify(conn, log=print):
    """의심 영상 · 새 영상만 TikTok 공식 oEmbed 로 '영상이 있나 · 작성자가 맞나' 확인(천천히 · 실패해도 수집은 계속) → 요약"""
    rows = conn.execute("""SELECT c.video_id, v.url, v.handle FROM tt_check c JOIN tt_videos v ON v.video_id=c.video_id
        WHERE c.checked_at IS NULL ORDER BY c.reason='suspect' DESC, c.added DESC LIMIT ?""", (OEMBED_MAX,)).fetchall()
    out = {"checked": 0, "ok": 0, "missing": 0, "author_bad": 0, "error": 0, "unsupported": False}
    for i, (vid, url, handle) in enumerate(rows):
        if i:
            time.sleep(OEMBED_PAUSE)
        page = url if (url or "").startswith("https://www.tiktok.com/") else f"https://www.tiktok.com/{handle}/video/{vid}"
        ex = au = None
        note = ""
        try:
            req = urllib.request.Request(OEMBED + urllib.parse.quote(page, safe=""), headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=20) as r:
                d = json.loads(r.read() or b"{}")
            if not (d.get("author_unique_id") or d.get("author_url") or d.get("title")):
                # 2026-12-07 시험: 지금 TikTok oEmbed 는 작성자 · 제목 없이 iframe 만 주고, 없는 번호(…/video/1)에도 같은 답 → 확인 불가
                out["unsupported"] = True
                _log("공식 oEmbed 가 작성자 · 제목을 주지 않아 확인할 수 없음 → 1번만 부르고 멈춤(확인 줄은 그대로 둠)")
                break
            ex = 1 if d.get("html") or d.get("title") is not None else 0
            who = (d.get("author_unique_id") or (d.get("author_url") or "").rstrip("/").rsplit("/", 1)[-1] or "").lstrip("@").lower()
            au = 1 if who and who == handle.lstrip("@").lower() else 0
            note = "" if au else f"작성자 다름({who[:40]})"
        except urllib.error.HTTPError as e:
            if e.code in (400, 404):
                ex, au, note = 0, 0, f"영상 없음(HTTP {e.code})"
            else:
                note = f"확인 실패(HTTP {e.code})"
        except Exception as e:
            note = f"확인 실패({type(e).__name__})"
        if ex is None:
            out["error"] += 1
            if out["error"] >= 5 and out["ok"] == 0:  # 계속 막히면 그만(다음 실행에)
                break
            continue
        conn.execute("UPDATE tt_check SET checked_at=?, exists_ok=?, author_ok=?, note=? WHERE video_id=?", (today(), ex, au, note, vid))
        conn.commit()
        out["checked"] += 1
        out["ok"] += int(bool(ex and au))
        out["missing"] += int(not ex)
        out["author_bad"] += int(bool(ex and not au))
    conn.execute("CREATE TABLE IF NOT EXISTS tt_meta (k TEXT PRIMARY KEY, v TEXT)")
    conn.execute("INSERT OR REPLACE INTO tt_meta VALUES ('oembed', ?)",
                 (f"{today()} · " + ("확인 불가 — 지금 TikTok 공식 oEmbed 는 작성자 · 제목을 주지 않고 없는 영상에도 같은 답을 줘요" if out["unsupported"]
                                     else f"확인 {out['checked']}개 · 맞음 {out['ok']} · 영상 없음 {out['missing']} · 작성자 다름 {out['author_bad']}"),))
    conn.commit()
    return out


def check_summary(conn):
    """화면 · 로그용: 오늘 의심 수 · 최근 7일 의심 영상 수 · 공식 확인 결과"""
    try:
        d7 = (datetime.fromisoformat(today()) - timedelta(days=7)).strftime("%Y-%m-%d")
        s_today = conn.execute("SELECT COUNT(DISTINCT video_id) FROM tt_suspect WHERE date=?", (today(),)).fetchone()[0]
        s_7 = conn.execute("SELECT COUNT(DISTINCT video_id) FROM tt_suspect WHERE date>=?", (d7,)).fetchone()[0]
        r = conn.execute("""SELECT COUNT(*), SUM(exists_ok=1 AND author_ok=1), SUM(exists_ok=0), SUM(exists_ok=1 AND author_ok=0),
            SUM(checked_at IS NULL) FROM tt_check""").fetchone()
        m = conn.execute("SELECT v FROM tt_meta WHERE k='oembed'").fetchone() if conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name='tt_meta'").fetchone() else None
        return {"suspect_today": s_today, "suspect_7d": s_7, "queued": r[0] or 0, "confirmed": r[1] or 0, "missing": r[2] or 0,
                "author_bad": r[3] or 0, "waiting": r[4] or 0, "oembed": m[0] if m else None}
    except Exception:
        return None


def _log(line):
    LOG.parent.mkdir(exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(f"{datetime.now(KST).strftime('%Y-%m-%d %H:%M')} KST · {line}\n")


def collect(conn, only=None, force=False, log=print, recent_only=False):
    """하루 1회 수집. only=[handle] 이면 그 계정만(화면에서 막 넣었을 때 · force=True). 반환 {ok, failed, skipped, over, alerts}
    recent_only=True: 수집 늘리기 시험(trial.py · 19:40 · 23:40) — 최근 3일 안에 영상 올린 계정만 · 60곳까지 · 4시간 안에 읽은 곳은 건너뜀"""
    ensure_tables(conn)
    accs = accounts()
    keep = {h for h, _e, _o in accs}
    conn.execute(f"UPDATE tt_accounts SET active=0 WHERE handle NOT IN ({','.join('?' * len(keep)) or 'NULL'})", list(keep))
    out = {"ok": [], "failed": [], "skipped": 0, "over": [], "alerts": [], "later": 0}
    first = True
    todo = []
    import blockflag  # 막혔을 때 공통(12/16 · market_ext/막혔을_때.md)
    from tt_reread import BLOCK_RE, SKIP_RE
    day_stop, block_hits = (blockflag.stopped("tiktok") and not force), 0
    if day_stop:
        log("  · TikTok: 오늘은 앞서 막혀서 멈춘 날(재시도 없음 · 내일 다시)")
    for i, (h, entry, own) in enumerate(accs):
        conn.execute("""INSERT INTO tt_accounts (handle, entry, own, active, sort, status) VALUES (?,?,?,1,?,NULL)
            ON CONFLICT(handle) DO UPDATE SET entry=excluded.entry, own=excluded.own, active=1, sort=excluded.sort""", (h, entry, int(own), i))
        if i >= TT_MAX_ACCOUNTS:
            conn.execute("UPDATE tt_accounts SET status='over', error=? WHERE handle=?", (f"TikTok 계정은 {TT_MAX_ACCOUNTS}개까지만 모아요", h))
            out["over"].append(h)
            continue
        if only and h not in only:
            continue
        todo.append((h, entry, own))
    conn.commit()
    # 오래 안 모은 계정부터(처음 넣은 계정 → 가장 옛날 수집 순) · 시간 · 연속 실패로 멈추면 나머지는 다음 실행
    last_map = {r[0]: r[1] or "" for r in conn.execute("SELECT handle, last_try FROM tt_accounts")}
    try:  # 놓친 영상 보강으로 넣은 계정 중 큰 영상을 자주 먼저 잡는 곳은 먼저 읽기(missed_fill.hot · 12/16)
        import missed_fill
        hot = missed_fill.hot(conn, "tiktok")
    except Exception:
        hot = set()
    todo.sort(key=lambda x: (x[0].lstrip("@").lower() not in hot, last_map.get(x[0], "")))
    if recent_only:  # 수집 늘리기 시험(12/16): 최근 3일 안에 영상 올린 추적 계정만 · 오래 안 읽은 순 · 60곳까지
        import trial
        since = (datetime.now(KST) - timedelta(days=trial.TT_EXTRA_DAYS)).strftime("%Y-%m-%d")
        fresh = {r[0] for r in conn.execute("SELECT DISTINCT handle FROM tt_videos WHERE published >= ?", (since,))}
        gap = (datetime.now(KST) - timedelta(hours=trial.TT_EXTRA_GAP_H)).isoformat(timespec="seconds")
        upd = {r[0]: r[1] or "" for r in conn.execute("SELECT handle, updated_at FROM tt_accounts")}
        todo = [x for x in todo if x[0] in fresh and not x[2] and upd.get(x[0], "") < gap]
        todo.sort(key=lambda x: upd.get(x[0], ""))
        todo = todo[:trial.TT_EXTRA_MAX]
        log(f"  · 수집 늘리기 시험 추가 회차: 최근 {trial.TT_EXTRA_DAYS}일 안에 올린 계정 {len(todo)}곳 다시 읽기")
    t0, fails_in_row = time.monotonic(), 0
    try:  # 멈춤 파일은 7일 뒤 저절로 풀림(그동안 다른 까닭의 실패로 멈췄을 수 있어서 · 검토 12/8)
        if WIDEN_OFF.exists() and time.time() - WIDEN_OFF.stat().st_mtime > 7 * 86400:
            WIDEN_OFF.unlink()
    except OSError:
        pass
    wide_set, wide_fail = (set() if WIDEN_OFF.exists() else widen_set(conn)), 0
    if wide_set:
        log(f"  · 창 넓히기: 최근 15개가 모두 30일 안인 계정 {len(wide_set)}곳은 {TT_WIDE_N}개씩")
    for h, entry, own in todo:
        if not force and (day_stop or time.monotonic() - t0 > RUN_MINUTES * 60 or fails_in_row >= STOP_AFTER_FAILS):
            out["later"] += 1
            continue
        last = conn.execute("SELECT last_try, status, fail_days, last_ok FROM tt_accounts WHERE handle=?", (h,)).fetchone()
        if not force and not recent_only and last and last[0] == today():
            out["skipped"] += 1
            continue
        recent_ok = bool(last and last[3] and last[0] and last[3] >= (datetime.fromisoformat(last[0]) - timedelta(days=3)).strftime("%Y-%m-%d"))
        if not force and last and last[1] in WEEKLY and last[0] and last[0] >= (datetime.fromisoformat(today()) - timedelta(days=7)).strftime("%Y-%m-%d") \
                and not (last[1] == "novideo" and recent_ok):  # 며칠 전까지 잘 되던 계정의 '영상 0개'는 조용한 실패일 수 있어 다음 날 다시(12/8)
            out["skipped"] += 1  # 비공개 · 영상 0개는 일주일에 한 번만
            continue
        n_get = TT_WIDE_N if h in wide_set else None
        conn.commit()
        if not first:
            time.sleep(random.uniform(*PAUSE))  # 계정 사이 5~9초 쉼
        first = False
        try:
            name, ents = fetch(h, n_get)  # 429 는 재시도 없음(12/16 막혔을_때.md · 그날 멈춤)
            if not ents:
                raise RuntimeError("빈 결과(공개 영상이 없거나 TikTok 이 막음)")
            save(conn, h, ents)
            conn.execute("UPDATE tt_accounts SET title=?, status='ok', error=NULL, fail_days=0, last_try=?, last_ok=?, updated_at=? WHERE handle=?",
                         (sources.clean_name(name), today(), today(), datetime.now(KST).isoformat(timespec="seconds"), h))
            out["ok"].append(h)
            fails_in_row = 0
            log(f"  ✓ TikTok {h} · 최근 영상 {len(ents)}개")
            _log(f"{h} 성공 {len(ents)}개")
        except Exception as e:
            msg = str(e)[:200]
            kind = kind_of(msg)
            if n_get:
                wide_fail += 1
                if wide_fail >= WIDEN_FAIL_STOP and not WIDEN_OFF.exists():  # 넓힌 계정 실패가 늘면 바로 15 로 되돌리고 알림
                    try:
                        WIDEN_OFF.write_text(f"{datetime.now(KST).isoformat(timespec='seconds')} 넓힌 계정 {wide_fail}곳 실패 → 15개로 되돌림\n", encoding="utf-8")
                    except OSError:
                        pass
                    wide_set.clear()
                    line = f"{today()} TikTok 창 넓히기(30개) 중 실패 {wide_fail}곳 → 15개로 되돌림(tt_widen.off · 지우면 다시 켜짐)"
                    out["alerts"].append(line)
                    ALERT.parent.mkdir(exist_ok=True)
                    with ALERT.open("a", encoding="utf-8") as f:
                        f.write(line + "\n")
                    log("  ⚠ " + line)
            if kind != "error":  # 잠깐 막힘 · 비공개 · 영상 0개: 연속 실패 · 알림에 세지 않음(기존 기록은 그대로)
                conn.execute("UPDATE tt_accounts SET status=?, error=?, last_try=?, updated_at=? WHERE handle=?",
                             (kind, msg, today(), datetime.now(KST).isoformat(timespec="seconds"), h))
                out.setdefault(kind, []).append(h)
                if kind == "ratelimit":
                    fails_in_row += 1
                    day_stop = True  # 429 → 그날 TikTok 끝(12/16)
                    blockflag.stop("tiktok", "429 · " + msg[:100], log)
                log(f"  · TikTok {h}: {SOFT[kind]} ({msg[:80]})")
                _log(f"{h} {SOFT[kind]}: {msg}")
                conn.commit()
                continue
            prev_try, prev_status, prev_fail = last or (None, None, 0)
            yday = (datetime.fromisoformat(today()) - timedelta(days=1)).strftime("%Y-%m-%d")
            fails = (prev_fail or 0) + 1 if (prev_status == "error" and prev_try in (yday, today())) else 1
            if prev_try == today() and prev_status == "error":
                fails = prev_fail or 1  # 같은 날 다시 해 본 건 하루로 셈
            conn.execute("UPDATE tt_accounts SET status='error', error=?, fail_days=?, last_try=?, updated_at=? WHERE handle=?",
                         (msg, fails, today(), datetime.now(KST).isoformat(timespec="seconds"), h))
            out["failed"].append(h)
            fails_in_row += 1
            if BLOCK_RE.search(msg) and not SKIP_RE.search(msg):  # 403 · 캡차 · 'Sign in to confirm' 2번 → 그날 멈춤(12/16)
                block_hits += 1
                if block_hits >= 2:
                    day_stop = True
                    blockflag.stop("tiktok", msg[:120], log)
            log(f"  ✗ TikTok {h}: {msg}")
            _log(f"{h} 실패({fails}일째): {msg}")
            if fails >= FAIL_ALERT_DAYS:
                line = f"{today()} TikTok {h} {fails}일 연속 수집 실패: {msg}"
                out["alerts"].append(line)
                ALERT.parent.mkdir(exist_ok=True)
                with ALERT.open("a", encoding="utf-8") as f:
                    f.write(line + "\n")
        conn.commit()
    conn.commit()
    if not only:  # 공식 oEmbed 확인(의심 · 새 영상만 · 실패해도 수집 결과는 그대로)
        try:
            v = verify(conn, log)
            sm = check_summary(conn) or {}
            line = (f"숫자 확인: 오늘 의심 {sm.get('suspect_today', 0)}개 · " + ("공식 oEmbed 확인 불가(작성자 · 제목을 주지 않음 · 1번만 부르고 멈춤)" if v["unsupported"] else
                    f"공식 확인 이번 {v['checked']}개(영상 · 작성자 맞음 {v['ok']} · 영상 없음 {v['missing']} · 작성자 다름 {v['author_bad']} · 확인 실패 {v['error']})")
                    + f" · 확인 기다림 {sm.get('waiting', 0)}개")
            out["oembed_unsupported"] = v["unsupported"]
            log("  " + line)
            _log(line)
            out["check"] = v
        except Exception as e:
            log(f"  · 공식 확인 건너뜀: {str(e)[:120]}")
    return out


def status_of(conn, handle):
    """화면 목록용 상태 한 줄"""
    ensure_tables(conn)
    r = conn.execute("SELECT status, last_try, last_ok, fail_days FROM tt_accounts WHERE handle=?", (handle,)).fetchone()
    md = lambda d: f"{int(d[5:7])}/{int(d[8:10])}" if d else ""
    if not r or not r[0]:
        return "수집 중 · 첫 수집 대기"
    if r[0] == "over":
        return f"상한({TT_MAX_ACCOUNTS}개) 넘음 · 수집 안 함"
    if r[0] in SOFT:
        return f"{SOFT[r[0]]} · {md(r[1])} 확인" + (f" · 마지막 성공 {md(r[2])}" if r[2] else "")
    if r[0] == "error":
        return f"수집 실패 · {md(r[1])}" + (f" ({r[3]}일 연속)" if (r[3] or 0) >= 2 else "") + (f" · 마지막 성공 {md(r[2])}" if r[2] else "")
    return f"수집 중 · {md(r[2])} 수집"


def status_summary(conn):
    """화면 위 한 줄 요약: TikTok 성공/전체 · 비공개 · 영상 0개 · 다시 시도 · 오류(계정 목록 포함)"""
    try:
        rows = conn.execute("SELECT handle, status, error FROM tt_accounts WHERE active=1").fetchall()
    except Exception:
        return None
    if not rows:
        return None
    g = {}
    for h, st, err in rows:
        g.setdefault(st or "wait", []).append({"handle": h, "error": (err or "")[:160]})
    return {"total": len(rows), "ok": len(g.get("ok", [])), "private": g.get("private", []), "novideo": g.get("novideo", []),
            "ratelimit": g.get("ratelimit", []), "error": g.get("error", []), "wait": len(g.get("wait", [])), "over": len(g.get("over", []))}


def channel_rows(conn, handle, limit=50):
    """analyze.channel_rows 와 같은 모양(TikTok 은 모두 짧은 세로 영상 → is_short=True)"""
    rows = conn.execute("""SELECT v.video_id, v.title, v.published, v.duration_s, v.thumb, v.url, d.views, d.likes, d.comments, d.date, d.shares, d.saves, v.thumb_file
        FROM tt_videos v JOIN tt_video_daily d ON d.video_id=v.video_id
        WHERE v.handle=? AND v.published IS NOT NULL AND d.date=(SELECT MAX(date) FROM tt_video_daily WHERE video_id=v.video_id)
        ORDER BY v.published DESC LIMIT ?""", (handle, limit)).fetchall()
    out = []
    try:  # 표지 후보가 모두 까만 영상(thumb_heal 이 영상 장면으로 바꾼 것 · 12/8): 원래 표지 주소는 쓰지 않음 → 우리 그림 또는 얼굴 칸
        blackc = {x[0] for x in conn.execute("SELECT video_id FROM tt_cover_blank")}
    except Exception:
        blackc = set()
    for r in rows:
        snaps = conn.execute("SELECT date, at, views FROM tt_video_daily WHERE video_id=? AND views IS NOT NULL ORDER BY date", (r[0],)).fetchall()
        prev = [x for x in snaps if x[0] < r[9]]
        gain = None
        if prev and r[6] is not None:
            dd = max(1, (datetime.fromisoformat(r[9]) - datetime.fromisoformat(prev[-1][0])).days)
            gain = round((r[6] - prev[-1][2]) / dd)
        out.append({"id": r[0], "title": r[1] or "", "published": r[2], "duration": r[3], "is_short": True, "tags": [], "thumb": None if r[0] in blackc else r[4],
                    "thumb_local": thumbs.have("tt", r[0]) if r[12] else None,
                    "views": r[6], "likes": r[7], "comments": r[8], "shares": r[10], "saves": r[11], "gain_per_day": gain,
                    "url": r[5], "platform": "tiktok", "_snaps": [(x[1] or x[0] + "T12:00:00+09:00", x[2]) for x in snaps]})
    return out
