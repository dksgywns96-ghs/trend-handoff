"""빌리빌리 · 도우인 학습 채널 추적 (2026-12-08 · 총괄 · 사용자 지시 '빌리·도우인에도 채널 추적' · 비용 0)

- API 는 부르지 않아요(두 곳 robots). 총괄 비서가 앱 내장 브라우저로 읽은 파일만 써요.
  · market_ext/bilibili_YYYY-MM-DD.json 의 "spaces"  (학습 채널 공간 페이지 · 최근 영상 20 · 매일 최대 5곳)
  · market_ext/douyin_YYYY-MM-DD.json   의 "creators" (learned: true 인 것만 · 최근 영상 12 · 월 · 목)
  모양: market_ext/bilibili_읽는법.md · douyin_읽는법.md 맨 아래 절.
- 숫자: 빌리빌리 = 재생 수 · 도우인 = 좋아요(공개 화면에 재생 수가 안 나옴).
- 새로 생긴(또는 바뀐) 파일만 읽어요. 파일 하나가 이상해도 나머지는 계속 · 기존 기록은 지우지 않아요.
- 표지 · 얼굴 그림은 받는 즉시 맥 파일로(긴 변 160 · thumbs.py · data/thumbs/bl|dy|cn/).
- 학습 기록(learn_log): 읽기 목록에 들어가 '대기'였던 채널이 파일에 나오면 '읽음 · 영상 N개'로 바꿔요.
"""
import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import sources
import thumbs

HERE = Path(__file__).resolve().parent
DIR = HERE.parent / "market_ext"
KST = timezone(timedelta(hours=9))
FILE_RE = re.compile(r"(bilibili|douyin)_(\d{4}-\d{2}-\d{2})\.json")
MAX_FILE = 8_000_000
MAX_CH = 30          # 파일 하나에서 받는 채널 수
MAX_VID = 30         # 채널 하나에서 받는 영상 수
KEEP_DAYS = 60       # 이보다 오래된 파일은 처음 붙일 때 읽지 않음
SIDE = 160
BV_RE = re.compile(r"BV[0-9A-Za-z]{10}")
UID_RE = re.compile(r"[0-9]{1,20}")
DY_VID_RE = re.compile(r"(?:https?://)?(?:www\.)?douyin\.com/video/([0-9]{6,25})(?:[/?#].*)?")
CTRL = re.compile(r"[\x00-\x1f\x7f​-‏‪-‮⁦-⁩]")
SRC = {"bilibili": "빌리빌리 공개 화면(비서가 내장 브라우저로 읽음 · API 안 씀 · 숫자 = 재생 수)",
       "douyin": "도우인 공개 화면(비서가 내장 브라우저로 읽음 · API 안 씀 · 재생 수가 안 보여서 숫자 = 좋아요)"}
PLAT = {"bilibili": "bl", "douyin": "dy"}


def ensure(conn):
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS cn_channels (
        cid TEXT PRIMARY KEY,          -- 'bl:<UID>' · 'dy:<sec_uid>'
        platform TEXT, url TEXT, name TEXT, followers INTEGER, avatar TEXT, avatar_file TEXT,
        first_seen TEXT, last_read TEXT);
    CREATE TABLE IF NOT EXISTS cn_channel_daily (date TEXT, cid TEXT, followers INTEGER, PRIMARY KEY (date, cid));
    CREATE TABLE IF NOT EXISTS cn_videos (
        vid TEXT PRIMARY KEY,          -- 'bl:<BV>' · 'dy:<숫자>'
        cid TEXT, platform TEXT, title TEXT, url TEXT, published TEXT, duration_s INTEGER,
        cover TEXT, thumb_file TEXT, pinned INTEGER DEFAULT 0, first_seen TEXT);
    CREATE TABLE IF NOT EXISTS cn_video_daily (date TEXT, vid TEXT, views INTEGER, at TEXT, PRIMARY KEY (date, vid));
    CREATE TABLE IF NOT EXISTS cn_files (name TEXT PRIMARY KEY, mtime REAL, at TEXT, n INTEGER);
    """)
    conn.commit()


def _now():
    return datetime.now(KST).isoformat(timespec="seconds")


def _txt(x, n=200):
    return CTRL.sub("", str(x or "")).strip()[:n] if isinstance(x, (str, int, float)) else ""


def _int(x):
    if isinstance(x, bool):
        return None
    if isinstance(x, (int, float)) and x >= 0:
        return int(x)
    if isinstance(x, str) and x.strip().isdigit():
        return int(x.strip())
    return None


CDN = {"bilibili": ("hdslb.com", "biliimg.com"), "douyin": ("douyinpic.com", "douyinstatic.com", "douyincdn.com", "douyinvod.com")}
MAX_JOBS = 150       # 파일 하나에서 받는 그림 수(보안 점검 12/8 · 이상한 파일이 수집을 오래 붙잡지 않게)


def _img(u, platform):
    """그 플랫폼의 그림 서버 주소만(빌리 → hdslb · biliimg · 도우인 → douyin*)"""
    u = (u or "").strip() if isinstance(u, str) else ""
    if u.startswith("//"):
        u = "https:" + u
    if not thumbs.ok_url(u):
        return None
    h = (urlsplit(u).hostname or "").lower()
    return u if any(h == d or h.endswith("." + d) for d in CDN.get(platform, ())) else None


def _pub(x, file_day):
    """'YYYY-MM-DD' → 'YYYY-MM-DDT03:00:00Z'(한국 정오 · 날짜만 보이므로) · 이상하면 None"""
    if not isinstance(x, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", x.strip()):
        return None
    try:
        d = datetime.strptime(x.strip(), "%Y-%m-%d").date()
    except ValueError:
        return None
    if d.year < 2009 or d > file_day + timedelta(days=1):
        return None
    return f"{d.isoformat()}T03:00:00Z"


def _dur(x):
    if not isinstance(x, str) or not re.fullmatch(r"\d{1,3}(:\d{1,2}){1,2}", x.strip()):
        return None
    s = 0
    for part in x.strip().split(":"):
        s = s * 60 + int(part)
    return s


def _avatar_id(cid):
    return hashlib.sha1(cid.encode()).hexdigest()[:20]


def _learn_done(conn, platform, key, name, n):
    """읽기 목록 '대기'(queued) → 첫 파일이 들어오면 '읽음 · 영상 N개'"""
    import learnlog
    learnlog.ensure(conn)
    for (lid,) in conn.execute("SELECT id FROM learn_log WHERE platform=? AND key=? AND state='queued'", (platform, key)).fetchall():
        learnlog.finish(conn, lid, "done", f"읽음 · 영상 {n}개", name or None, key)


def _one_channel(conn, platform, url, ch, day, at, jobs):
    """채널 하나 저장 → 받은 영상 수"""
    if platform == "bilibili":
        uid = str(ch.get("uid") or "").strip()
        p = sources.platform(url or f"https://space.bilibili.com/{uid}")
        if not p or p[0] != "bilibili":
            return None
        key = p[1]
        cid = "bl:" + key.rsplit("/", 1)[-1]
    else:
        p = sources.platform(url or "")
        if not p or p[0] != "douyin":
            return None
        key = p[1]
        cid = "dy:" + key.rsplit("/", 1)[-1]
    name = _txt(ch.get("name"), 80) or None
    fol = _int(ch.get("followers"))
    av = _img(ch.get("avatar"), platform)
    conn.execute("""INSERT INTO cn_channels (cid, platform, url, name, followers, avatar, first_seen, last_read) VALUES (?,?,?,?,?,?,?,?)
        ON CONFLICT(cid) DO UPDATE SET name=COALESCE(excluded.name, cn_channels.name), followers=COALESCE(excluded.followers, cn_channels.followers),
        avatar=COALESCE(excluded.avatar, cn_channels.avatar), last_read=MAX(COALESCE(cn_channels.last_read, ''), excluded.last_read)""",
                 (cid, platform, key, name, fol, av, day, day))
    if fol is not None:
        conn.execute("INSERT OR REPLACE INTO cn_channel_daily VALUES (?,?,?)", (day, cid, fol))
    if av:
        jobs.append(("cn", _avatar_id(cid), av, ("ch", cid)))
    fday = datetime.strptime(day, "%Y-%m-%d").date()
    n = 0
    vids = ch.get("videos") if isinstance(ch.get("videos"), list) else []
    for v in vids[:MAX_VID]:
        if not isinstance(v, dict):
            continue
        if platform == "bilibili":
            bv = str(v.get("bv") or "").strip()
            if not BV_RE.fullmatch(bv):
                m = re.search(r"bilibili\.com/video/(BV[0-9A-Za-z]{10})", str(v.get("url") or ""))
                bv = m.group(1) if m else ""
            if not BV_RE.fullmatch(bv):
                continue
            raw, vurl, num = bv, f"https://www.bilibili.com/video/{bv}", _int(v.get("views"))
        else:
            m = DY_VID_RE.fullmatch(str(v.get("url") or "").strip())
            if not m:
                continue
            raw, vurl, num = m.group(1), f"https://www.douyin.com/video/{m.group(1)}", _int(v.get("likes"))
        vid = PLAT[platform] + ":" + raw
        cover = _img(v.get("cover"), platform)
        conn.execute("""INSERT INTO cn_videos (vid, cid, platform, title, url, published, duration_s, cover, pinned, first_seen) VALUES (?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(vid) DO UPDATE SET title=COALESCE(NULLIF(excluded.title, ''), cn_videos.title),
            published=COALESCE(cn_videos.published, excluded.published), duration_s=COALESCE(excluded.duration_s, cn_videos.duration_s),
            cover=COALESCE(excluded.cover, cn_videos.cover), pinned=excluded.pinned""",
                     (vid, cid, platform, _txt(v.get("title"), 200), vurl, _pub(v.get("published") or v.get("posted"), fday), _dur(v.get("duration")),
                      cover, int(v.get("pinned") is True), day))
        if num is not None:
            conn.execute("INSERT OR REPLACE INTO cn_video_daily VALUES (?,?,?,?)", (day, vid, num, at))
        if cover:
            jobs.append((PLAT[platform], raw, cover, ("v", vid)))
        n += 1
    if n or vids:  # 12/19: 캡차 등으로 영상 목록을 못 읽은 회차(videos 빈 것)는 '읽음 · 영상 0개'로 닫지 않고 대기 그대로
        _learn_done(conn, platform, key, name, n)
    return n


def _one_file(conn, f, platform, day):
    d = json.loads(f.read_text(encoding="utf-8"))
    if not isinstance(d, dict):
        return 0
    lst = d.get("spaces" if platform == "bilibili" else "creators")
    if not isinstance(lst, list):
        return 0
    jobs, got = [], 0
    for ch in lst[:MAX_CH]:
        if not isinstance(ch, dict):
            continue
        if platform == "douyin" and ch.get("learned") is not True:  # 학습 계정만(비서가 고른 후보 프로필은 빼요)
            continue
        at = ch.get("read_at") if isinstance(ch.get("read_at"), str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?\+09:00", ch["read_at"]) else _now()
        url = ch.get("url") if isinstance(ch.get("url"), str) else ""
        if _one_channel(conn, platform, url[:300], ch, day, at, jobs) is not None:
            got += 1
    conn.commit()
    jobs = jobs[:MAX_JOBS]  # 그림(긴 변 160) · 4개씩 같이 · 실패해도 계속
    got_img = thumbs.fetch_many([(k, rid, u) for k, rid, u, _ in jobs], limit=MAX_JOBS, workers=4, side=SIDE)
    for kind, rid, u, (what, key) in jobs:
        r = got_img.get(str(rid))
        if r and not r.startswith(kind + "/"):  # 종류가 다른 그림과 섞이지 않게
            r = None
        if r and what == "v":
            conn.execute("UPDATE cn_videos SET thumb_file=? WHERE vid=?", (r, key))
        elif r:
            conn.execute("UPDATE cn_channels SET avatar_file=? WHERE cid=?", (r, key))
    conn.commit()
    return got


def ingest(conn, log=lambda s: None):
    """새로 생긴(또는 바뀐) 파일만 읽어요. 반환 받은 채널 수"""
    ensure(conn)
    seen = dict(conn.execute("SELECT name, mtime FROM cn_files").fetchall())
    today = datetime.now(KST).date()
    got = 0
    for f in sorted(DIR.glob("*_????-??-??.json")):
        m = FILE_RE.fullmatch(f.name)
        if not m or not f.is_file() or f.is_symlink():
            continue
        try:
            st = f.stat()
            day = datetime.strptime(m.group(2), "%Y-%m-%d").date()
        except (OSError, ValueError):
            continue
        if seen.get(f.name) == st.st_mtime or st.st_size > MAX_FILE or not (today - timedelta(days=KEEP_DAYS) <= day <= today + timedelta(days=1)):
            continue
        n = 0
        try:
            n = _one_file(conn, f, m.group(1), m.group(2))
            got += n
        except Exception as e:  # noqa: BLE001 — 파일 하나가 이상해도 나머지는 계속 · '읽음'으로 적어 매번 다시 시도하지 않음
            conn.rollback()
            log(f"  · {f.name} 를 못 읽었어요({type(e).__name__})")
        conn.execute("INSERT OR REPLACE INTO cn_files (name, mtime, at, n) VALUES (?,?,?,?)", (f.name, st.st_mtime, _now(), n))
        conn.commit()
    try:
        k = backfill_pub(conn)
        if k:
            log(f"중국 영상 올린 날 되짚어 채움 {k}개")
    except Exception as e:  # noqa: BLE001
        log(f"중국 올린 날 되짚기 실패: {type(e).__name__}")
    return got


def targets(conn):
    """analyze 채널 줄: (cid, entry, title, handle, thumb, country, status, error, updated, own, platform, last_try)"""
    ensure(conn)
    return [(cid, url, name or url, url, av, None, "ok", None, lr, 0, plat, lr)
            for cid, url, name, av, plat, lr in conn.execute(
                "SELECT cid, url, name, avatar, platform, last_read FROM cn_channels ORDER BY first_seen, cid")]


def avatar_local(conn, cid):
    r = conn.execute("SELECT avatar_file FROM cn_channels WHERE cid=?", (cid,)).fetchone()
    return thumbs.have("cn", _avatar_id(cid)) if r and r[0] else None


def history(conn, cid):
    return [{"date": d, "subs": f, "views": None, "videos": None} for d, f in conn.execute(
        "SELECT date, followers FROM cn_channel_daily WHERE cid=? ORDER BY date", (cid,))]


def channel_rows(conn, cid, limit=50):
    """analyze.channel_rows 와 같은 모양 · 올린 날짜가 있는 영상만(N배는 나이가 필요) · 빌리 = 재생 · 도우인 = 좋아요"""
    rows = conn.execute("""SELECT v.vid, v.title, v.published, v.duration_s, v.cover, v.url, d.views, d.date, v.platform, v.thumb_file
        FROM cn_videos v JOIN cn_video_daily d ON d.vid=v.vid
        WHERE v.cid=? AND v.published IS NOT NULL AND d.date=(SELECT MAX(date) FROM cn_video_daily WHERE vid=v.vid)
        ORDER BY v.published DESC LIMIT ?""", (cid, limit)).fetchall()
    out = []
    for r in rows:
        snaps = conn.execute("SELECT date, at, views FROM cn_video_daily WHERE vid=? AND views IS NOT NULL ORDER BY date", (r[0],)).fetchall()
        prev = [x for x in snaps if x[0] < r[7]]
        gain = None
        if prev and r[6] is not None:
            dd = max(1, (datetime.fromisoformat(r[7]) - datetime.fromisoformat(prev[-1][0])).days)
            gain = round((r[6] - prev[-1][2]) / dd)
        dy = r[8] == "douyin"
        raw = r[0].split(":", 1)[1]
        out.append({"id": r[0], "title": r[1] or "", "published": r[2], "duration": r[3], "is_short": dy or (r[3] is not None and r[3] <= 60),
                    "tags": [], "thumb": r[4], "thumb_local": thumbs.have(PLAT[r[8]], raw) if r[9] else None,
                    "views": r[6], "likes": r[6] if dy else None, "comments": None, "gain_per_day": gain, "url": r[5], "platform": r[8],
                    "metric": "likes" if dy else "views",
                    "_snaps": [(x[1] if (x[1] or "").startswith(x[0]) else x[0] + "T12:00:00+09:00", x[2]) for x in snaps]})
    return out


def backfill_pub(conn):
    """올린 날이 빈 영상 → 지난 읽기 파일(market_ext/{bilibili,douyin}_*.json)의 published · posted 로 채움(12/16 · 칸 이름이 바뀌어 빠졌던 것) · 호출 0"""
    need = {r[0] for r in conn.execute("SELECT vid FROM cn_videos WHERE published IS NULL")}
    if not need:
        return 0
    n = 0
    for f in sorted(list(DIR.glob("bilibili_????-??-??.json")) + list(DIR.glob("douyin_????-??-??.json"))):
        m = FILE_RE.fullmatch(f.name)
        if not m or not f.is_file() or f.is_symlink() or f.stat().st_size > MAX_FILE:
            continue
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        fday = datetime.strptime(m.group(2), "%Y-%m-%d").date()
        dy = m.group(1) == "douyin"
        for sp in (d.get("creators") if dy else d.get("spaces")) or []:
            for v in (sp.get("videos") if isinstance(sp, dict) else None) or []:
                if not isinstance(v, dict):
                    continue
                if dy:
                    mm = DY_VID_RE.fullmatch(str(v.get("url") or "").strip())
                    vid = "dy:" + mm.group(1) if mm else None
                else:
                    bv = str(v.get("bv") or "").strip()
                    vid = "bl:" + bv if BV_RE.fullmatch(bv) else None
                if vid not in need:
                    continue
                pub = _pub(v.get("published") or v.get("posted"), fday)
                if pub:
                    conn.execute("UPDATE cn_videos SET published=? WHERE vid=? AND published IS NULL", (pub, vid))
                    need.discard(vid)
                    n += 1
    conn.commit()
    return n


def undated(conn, cid):
    return conn.execute("SELECT COUNT(*) FROM cn_videos WHERE cid=? AND published IS NULL", (cid,)).fetchone()[0]
