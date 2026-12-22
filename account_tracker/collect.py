"""계정 추적 (YouTube 시험판) — 수집 + 분석 → web/report.json

실행: python3 collect.py   (또는 '수집.command' 더블클릭)
      python3 collect.py --report-only   (API 호출 없이 저장된 기록으로 화면 데이터만 다시 만듦)
저장: data/tracker.db (채널 · 영상 날마다 기록) · logs/quota.log (할당량 사용 기록)
할당량(대략): 채널마다 3단위(channels 1 + playlistItems 1 + videos 1) + 인기 영상 태그 처음 한 번 약 6~12단위
             + 추천이 모자란 채널만 search.list 100단위(하루 최대 5회 · yt.py 의 SEARCH_DAILY_MAX)
실패해도 기존 기록은 지우지 않아요.
"""
import json
import re
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import analyze
import discover
import hooks
import instagram
import social
import tiktok
import trial
import sources
from sources import read_channels
from yt import YT, SEARCH_DAILY_MAX, QuotaExceeded, pt_date, scrub

HERE = Path(__file__).resolve().parent
DB = HERE / "data" / "tracker.db"
OUT = HERE / "web" / "report.json"
KST = timezone(timedelta(hours=9))
RECS_MIN = 3  # 트렌드 추천이 이보다 적을 때만 search.list 를 써요


RUN_START = time.time()
RUN_MAX_S = 4 * 3600  # 한 번 수집이 이보다 오래(맥이 잠들어 조금씩만 돌 때 포함) 걸리거나 날짜가 바뀌면 남은 일은 다음 회차로(12/14 · 12/10 수집이 4일을 끌어 12/11~13 수집이 못 돎)


def overdue(day):
    return today() != day or time.time() - RUN_START > RUN_MAX_S


def open_db():
    DB.parent.mkdir(exist_ok=True)
    conn = sqlite3.connect(DB, timeout=60)  # 맥이 켜질 때 TikTok · Instagram 따라잡기가 같이 돌아도 기다렸다 씀(2026-12-08)
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS channels (
        channel_id TEXT PRIMARY KEY, entry TEXT, title TEXT, handle TEXT, thumb TEXT, country TEXT,
        uploads TEXT, active INTEGER DEFAULT 1, sort INTEGER DEFAULT 0, status TEXT, error TEXT, updated_at TEXT,
        own INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS channel_daily (
        date TEXT, channel_id TEXT, subs INTEGER, views INTEGER, videos INTEGER, PRIMARY KEY (date, channel_id));
    CREATE TABLE IF NOT EXISTS videos (
        video_id TEXT PRIMARY KEY, channel_id TEXT, title TEXT, published TEXT, duration_s INTEGER,
        is_short INTEGER, tags TEXT, category TEXT, thumb TEXT, live INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS video_daily (
        date TEXT, video_id TEXT, views INTEGER, likes INTEGER, comments INTEGER, PRIMARY KEY (date, video_id));
    CREATE TABLE IF NOT EXISTS trend_meta (video_id TEXT PRIMARY KEY, meta TEXT, fetched_at TEXT);
    CREATE TABLE IF NOT EXISTS search_cache (
        date TEXT, channel_id TEXT, query TEXT, results TEXT, PRIMARY KEY (date, channel_id));
    CREATE TABLE IF NOT EXISTS hooks (
        video_id TEXT PRIMARY KEY, lang TEXT, kind TEXT, first5 TEXT, fetched_at TEXT, error TEXT);
    """)
    if "shorts_url" not in {r[1] for r in conn.execute("PRAGMA table_info(videos)")}:
        conn.execute("ALTER TABLE videos ADD COLUMN shorts_url INTEGER")  # YouTube /shorts/ 주소 판정(1=쇼츠 · 0=아님 · NULL=모름)
    if "desc200" not in {r[1] for r in conn.execute("PRAGMA table_info(videos)")}:
        conn.execute("ALTER TABLE videos ADD COLUMN desc200 TEXT DEFAULT ''")  # 영상 설명 앞 200자(키워드 IP 매칭용 · 12/21 · 맥에만)
    if "own" not in {r[1] for r in conn.execute("PRAGMA table_info(channels)")}:
        conn.execute("ALTER TABLE channels ADD COLUMN own INTEGER DEFAULT 0")
    cols = {r[1] for r in conn.execute("PRAGMA table_info(video_daily)")}
    if "at" not in cols:  # 같은 나이 비교용: 언제 잰 조회수인지(시각까지)
        conn.execute("ALTER TABLE video_daily ADD COLUMN at TEXT")
        # 2026-12-07 첫 기록은 17:32~17:33 KST 에 잼(시각을 따로 안 남겼던 기록)
        conn.execute("UPDATE video_daily SET at = date || 'T17:33:00+09:00' WHERE at IS NULL")
        conn.commit()
    return conn


def today():
    return datetime.now(KST).strftime("%Y-%m-%d")


def dur_s(iso):
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso or "")
    if not m:
        return 0
    d, h, mi, s = (int(x or 0) for x in m.groups())
    return d * 86400 + h * 3600 + mi * 60 + s


def _int(x):
    return int(x) if x not in (None, "") else None


def fetch_channel(yt, kind, value):
    params = {"part": "snippet,statistics,contentDetails,status"}  # status: madeForKids(유아 기피 판정 · 단위 같음)
    if kind == "id":
        params["id"] = value
    elif kind == "handle":
        params["forHandle"] = value
    else:
        params["forUsername"] = value
    items = yt.get("channels", params).get("items", [])
    return items[0] if items else None


def shorts_by_url(video_id):
    """YouTube 가 직접 판정: /shorts/<id> 가 그대로 열리면(200) 쇼츠, 일반 주소로 넘기면(3xx) 쇼츠 아님.
    API 할당량을 쓰지 않음 · 영상마다 한 번만(결과를 DB 에 저장). 실패하면 None."""
    req = urllib.request.Request(f"https://www.youtube.com/shorts/{video_id}", method="HEAD", headers={"User-Agent": "Mozilla/5.0"})
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(req, timeout=15) as r:
            return r.status == 200
    except urllib.error.HTTPError as e:
        return False if 300 <= e.code < 400 else None
    except Exception:
        return None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def save_videos(conn, yt, cid, ids, date):
    for i in range(0, len(ids), 50):
        batch = ids[i:i + 50]
        data = yt.get("videos", {"part": "snippet,contentDetails,statistics,player,status", "id": ",".join(batch), "maxWidth": "720"})
        discover.save_vid_flags(conn, data.get("items", []), cid)  # madeForKids(단위 같음)
        # 쇼츠 주소 판정은 영상마다 한 번 · 여러 개를 한꺼번에(채널 하나에 50초 → 몇 초)
        known_map = {r[0]: r[1] for r in conn.execute(
            f"SELECT video_id, shorts_url FROM videos WHERE video_id IN ({','.join('?' * len(batch))})", batch)}
        todo = [it["id"] for it in data.get("items", []) if known_map.get(it["id"]) is None
                and 0 < dur_s(it.get("contentDetails", {}).get("duration")) <= 180]
        with ThreadPoolExecutor(max_workers=12) as ex:
            checked = dict(zip(todo, ex.map(shorts_by_url, todo)))
        for it in data.get("items", []):
            sn, st, cd, pl = it["snippet"], it.get("statistics", {}), it.get("contentDetails", {}), it.get("player", {})
            d = dur_s(cd.get("duration"))
            by_url = known_map.get(it["id"])
            if by_url is None:
                by_url = checked.get(it["id"])
            if by_url is not None:  # YouTube 판정이 우선(정사각형 1:1 쇼츠도 잡힘)
                short = bool(by_url) and 0 < d <= 180
            elif "embedHeight" in pl and "embedWidth" in pl:  # 판정 실패 때만: 월별 인기 영상 기준(3분 이하 + 세로)
                short = 0 < d <= 180 and int(pl["embedHeight"]) >= int(pl["embedWidth"])
            else:
                short = 0 < d <= 60
            live = sn.get("liveBroadcastContent") in ("live", "upcoming")
            thumb = (sn.get("thumbnails", {}).get("medium") or sn.get("thumbnails", {}).get("default") or {}).get("url")
            conn.execute("""INSERT INTO videos (video_id, channel_id, title, published, duration_s, is_short, tags, category, thumb, live, shorts_url, desc200)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(video_id) DO UPDATE SET title=excluded.title, duration_s=excluded.duration_s,
                is_short=excluded.is_short, tags=excluded.tags, category=excluded.category, thumb=excluded.thumb, live=excluded.live,
                shorts_url=excluded.shorts_url, desc200=excluded.desc200""",
                         (it["id"], cid, sn.get("title"), sn.get("publishedAt"), d, int(short),
                          json.dumps(sn.get("tags", []), ensure_ascii=False), sn.get("categoryId"), thumb, int(live), by_url,
                          str(sn.get("description") or "")[:200]))
            conn.execute("INSERT OR REPLACE INTO video_daily (date, video_id, views, likes, comments, at) VALUES (?,?,?,?,?,?)",
                         (date, it["id"], _int(st.get("viewCount")), _int(st.get("likeCount")), _int(st.get("commentCount")),
                          datetime.now(KST).isoformat(timespec="seconds")))
    conn.commit()


def prefetch_channels(yt, ids):
    """이미 아는 채널 id 를 50개씩 묶어 channels.list 한 번(1단위)에 받기 → {id: item} (2026-12-07 · 237채널 하루 단위 줄이기)"""
    out = {}
    ids = list(dict.fromkeys(i for i in ids if i))
    for i in range(0, len(ids), 50):
        try:
            for it in yt.get("channels", {"part": "snippet,statistics,contentDetails,status", "id": ",".join(ids[i:i + 50]),
                                          "maxResults": "50"}).get("items", []):
                out[it["id"]] = it
        except Exception as e:  # 묶음이 실패하면 그 채널들은 하나씩 다시 받음
            print("  · 채널 묶음 받기 실패 → 하나씩:", scrub(e)[:120])
    return out


def collect_one(conn, yt, entry, parsed, own, sort, date=None, known_id=None, ch=None):
    """채널 하나: channels.list → 하루 기록 → 최근 영상 50개(playlistItems · videos). 반환 (채널 id, 이름, 영상 수) · 못 찾으면 None"""
    date = date or today()
    ch = ch or (fetch_channel(yt, "id", known_id) if known_id else fetch_channel(yt, *parsed))
    if not ch:
        return None
    try:
        social.save_from_channel(conn, ch)  # 소개글의 TikTok · Instagram 주소(추천 후보로만 · 단위 0)
    except Exception:
        pass
    cid, sn, st = ch["id"], ch["snippet"], ch.get("statistics", {})
    uploads = ch.get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads") or "UU" + cid[2:]
    discover.save_chan_flag(conn, ch)
    thumb = (sn.get("thumbnails", {}).get("default") or {}).get("url")
    conn.execute("""INSERT INTO channels (channel_id, entry, title, handle, thumb, country, uploads, active, sort, status, error, updated_at)
        VALUES (?,?,?,?,?,?,?,1,?,'ok',NULL,?) ON CONFLICT(channel_id) DO UPDATE SET entry=excluded.entry, title=excluded.title,
        handle=excluded.handle, thumb=excluded.thumb, country=excluded.country, uploads=excluded.uploads, active=1,
        sort=excluded.sort, status='ok', error=NULL, updated_at=excluded.updated_at""",
                 (cid, entry, sources.clean_name(sn.get("title")), sn.get("customUrl"), thumb, sn.get("country"), uploads, sort, datetime.now(KST).isoformat()))
    conn.execute("UPDATE channels SET own=? WHERE channel_id=?", (int(own), cid))
    subs = None if st.get("hiddenSubscriberCount") else _int(st.get("subscriberCount"))
    conn.execute("INSERT OR REPLACE INTO channel_daily VALUES (?,?,?,?,?)",
                 (date, cid, subs, _int(st.get("viewCount")), _int(st.get("videoCount"))))
    conn.commit()
    pl = yt.get("playlistItems", {"part": "contentDetails", "playlistId": uploads, "maxResults": "50"})
    ids = [x["contentDetails"]["videoId"] for x in pl.get("items", [])]
    if ids:
        save_videos(conn, yt, cid, ids, date)
    if len(ids) >= 50 and pl.get("nextPageToken") and _widen_yt_ok(conn, ids, cid):  # 창 넓히기(12/8 · 총괄 승인): 30일에 50개 넘게 올린 채널만 2쪽째(+2단위)
        try:
            pl2 = yt.get("playlistItems", {"part": "contentDetails", "playlistId": uploads, "maxResults": "50", "pageToken": pl["nextPageToken"]})
            ids2 = [x["contentDetails"]["videoId"] for x in pl2.get("items", [])]
            if ids2:
                save_videos(conn, yt, cid, ids2, date)
                ids += ids2
        except Exception as e:
            print(f"  · 2쪽째 못 읽음({scrub(e)[:60]})")
    return cid, sn.get("title"), len(ids)


WIDEN_YT_DAILY = 15  # 2쪽째를 읽는 채널 수 하루 상한(채널당 2단위 → 최대 30단위)
def _widen_yt_ok(conn, ids, cid=None):
    """첫 쪽 50개가 모두 최근 30일 안에 올라온 채널(이번 달 영상이 창 밖으로 밀림)인지 · 하루 상한 안인지
    (하루 몇 곳 넓혔는지 DB 에 적어 둠 — 하루에 여러 번 돌아도 합쳐서 WIDEN_YT_DAILY 곳까지 · 같은 채널은 하루 한 번 · 검토 12/8)"""
    d = today()
    conn.execute("CREATE TABLE IF NOT EXISTS widen_yt (date TEXT, channel_id TEXT, PRIMARY KEY (date, channel_id))")
    if cid and conn.execute("SELECT 1 FROM widen_yt WHERE date=? AND channel_id=?", (d, cid)).fetchone():
        return False
    if conn.execute("SELECT COUNT(*) FROM widen_yt WHERE date=?", (d,)).fetchone()[0] >= WIDEN_YT_DAILY:
        return False
    q = f"SELECT MIN(published), COUNT(*) FROM videos WHERE video_id IN ({','.join('?' * len(ids))})"
    mn, n = conn.execute(q, ids).fetchone()
    cut = (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
    if n >= 50 and mn and mn >= cut:
        conn.execute("INSERT OR IGNORE INTO widen_yt VALUES (?,?)", (d, cid or ids[0]))
        conn.commit()
        return True
    return False


def collect_channels(conn, yt):
    date = today()
    problems = []
    entries = read_channels(problems)
    conn.execute("UPDATE channels SET active=0")
    known_ids = {e: r[0] for e, _p, _o in entries for r in [conn.execute("SELECT channel_id FROM channels WHERE entry=?", (e,)).fetchone()] if r}
    pre = prefetch_channels(yt, list(known_ids.values()))
    late = False
    for sort, (entry, parsed, own) in enumerate(entries):
        if not parsed:
            problems.append(f"알아볼 수 없는 주소라 건너뛰었어요: {entry}")
            continue
        known = conn.execute("SELECT channel_id FROM channels WHERE entry=?", (entry,)).fetchone()
        if late or overdue(date):  # 너무 오래 걸림(맥 잠듦 · 느린 인터넷) → 남은 채널은 숫자 없이 목록만 살려 두고 다음 회차에
            if not late:
                late = True
                problems.append("YouTube 수집이 너무 오래 걸려(맥 잠듦 · 느린 인터넷) 남은 채널은 다음 회차에 모아요")
            if known:
                conn.execute("UPDATE channels SET active=1, sort=?, own=? WHERE channel_id=?", (sort, int(own), known[0]))
                conn.commit()
            continue
        try:
            got = collect_one(conn, yt, entry, parsed, own, sort, date, known[0] if known else None, pre.get(known[0]) if known else None)
            if not got:
                problems.append(f"채널을 찾지 못했어요: {entry}")
                continue
            print(f"  ✓ {got[1]} · 최근 영상 {got[2]}개")
        except Exception as e:  # 한 채널이 실패해도 나머지는 계속 · 기존 기록은 그대로
            msg = scrub(e)
            problems.append(f"{entry}: {msg}")
            if known:
                conn.execute("UPDATE channels SET active=1, sort=?, own=?, status='error', error=? WHERE channel_id=?", (sort, int(own), msg[:200], known[0]))
                conn.commit()
            print(f"  ✗ {entry}: {msg}")
    return problems


def fetch_trend_meta(conn, yt, trends):
    """인기 영상의 태그 · 채널 id (videos.list 1단위/50개 · 처음 본 영상만)"""
    if not trends:
        return 0
    have = {r[0] for r in conn.execute("SELECT video_id FROM trend_meta")}
    need = [v for v in trends["videos"] if v not in have]
    for i in range(0, len(need), 50):
        data = yt.get("videos", {"part": "snippet", "id": ",".join(need[i:i + 50])})
        for it in data.get("items", []):
            sn = it["snippet"]
            meta = {"tags": sn.get("tags", []), "channel_id": sn.get("channelId"), "category": sn.get("categoryId")}
            conn.execute("INSERT OR REPLACE INTO trend_meta VALUES (?,?,?)", (it["id"], json.dumps(meta, ensure_ascii=False), today()))
        conn.commit()
    return len(need)


def search_recs(conn, yt, report):
    """트렌드 추천이 모자란 채널만, 하루 한 번, 하루 최대 SEARCH_DAILY_MAX 회 search.list"""
    done = []
    after = (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
    for c in report["channels"]:
        if c.get("auto") or (c.get("platform") or "youtube") != "youtube":  # 자동 추천 · TikTok 은 search.list 를 쓰지 않음
            continue
        trend_recs = [r for r in c.get("recs", []) if r["source"] == "trend"]
        q, top_title = c.get("search_q") or (None, None)
        if len(trend_recs) >= RECS_MIN or not q:
            continue
        if conn.execute("SELECT 1 FROM search_cache WHERE date=? AND channel_id=?", (today(), c["id"])).fetchone():
            continue
        if yt.search_left() <= 0:
            print(f"  · search.list 하루 {SEARCH_DAILY_MAX}회를 다 써서 '{c['title']}' 검색 추천은 건너뛰어요.")
            continue
        try:
            params = {"part": "snippet", "q": q, "type": "video", "order": "viewCount", "publishedAfter": after, "maxResults": "15"}
            if c.get("country"):
                params["regionCode"] = c["country"]
            res = yt.get("search", params).get("items", [])
            ids = [x["id"]["videoId"] for x in res if x.get("id", {}).get("videoId") and x["snippet"].get("channelId") != c["id"]]
            out = []
            if ids:
                vs = yt.get("videos", {"part": "snippet,statistics", "id": ",".join(ids)}).get("items", [])
                for it in vs:
                    sn, st = it["snippet"], it.get("statistics", {})
                    out.append({"id": it["id"], "title": sn.get("title"), "url": f"https://www.youtube.com/watch?v={it['id']}",
                                "channel": sn.get("channelTitle"), "views": _int(st.get("viewCount")),
                                "thumb": (sn.get("thumbnails", {}).get("medium") or {}).get("url"), "published": sn.get("publishedAt"),
                                "why": [f"'{top_title}' 와 비슷한 주제"], "source": "search"})
                out.sort(key=lambda r: -(r["views"] or 0))
            conn.execute("INSERT OR REPLACE INTO search_cache VALUES (?,?,?,?)", (today(), c["id"], q, json.dumps(out[:6], ensure_ascii=False)))
            conn.commit()
            done.append(c["title"])
        except QuotaExceeded as e:
            print("  · " + str(e))
        except Exception as e:
            print(f"  ✗ 검색 추천 실패({c['title']}): {scrub(e)}")
    return done


def tt_wide_step(conn, t):
    """TikTok 넓게 모으기(계정 기반 · tt_wide.py · 12/8) — 추적 수집이 막혔으면 이번엔 건너뜀 → 문제 목록"""
    if t is None or t.get("ratelimit") or t.get("later"):
        print("  넓게(계정): 추적 수집이 막혔거나 덜 끝나서 이번엔 건너뜀")
        return []
    try:
        import tt_wide
        w = tt_wide.collect(conn)
        print(f"  넓게(계정): 성공 {w['ok']}(새 계정 {w['new']}) · 실패 {w['failed']}" + (f" · 멈춤: {w['stopped']}" if w["stopped"] else ""))
        return []
    except Exception as e:
        return ["TikTok 넓게 모으기(계정) 실패(기존 자료는 그대로): " + scrub(e)[:200]]


IG_SECOND_N = 15        # 12/14 총괄 승인(12/16부터): 16:50 칸에 이번 달 TOP · 추천 IG 계정 위 15곳 한 번 더(같은 날 두 번째 기록 → 지금 시간당)
IG_SECOND_FROM = "2026-12-16"
IG_HOUR_CAP = 60        # 그 칸의 다른 읽기와 합쳐 시간당 60 넘지 않게


def ig_second_read(conn, used_calls=0):
    """16시 뒤 칸에서 하루 1번 · 오늘 아침에 이미 읽은(3시간 넘게 지난) 화면 TOP · 추천 IG 계정만 force 로 다시 → ig_media_daily 덮어쓰기 트리거가 vph_obs 에 두 번째 기록"""
    now = datetime.now(KST)
    day = now.strftime("%Y-%m-%d")
    n = min(IG_SECOND_N, IG_HOUR_CAP - used_calls)
    if day < IG_SECOND_FROM or now.hour < 16 or n <= 0 or instagram.gentle() or instagram.paused():
        return 0
    mark = HERE / "logs" / "ig_second.day"  # 하루 1번 표시(그날 날짜)
    try:
        if mark.read_text().strip() == day:
            return 0
    except OSError:
        pass
    try:
        r = json.loads((HERE / "web" / "report.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    order = []
    for v in ((r.get("recs") or {}).get("instagram") or []) + ((((r.get("monthly") or {}).get("data") or {}).get("instagram") or {}).get(now.strftime("%Y-%m")) or []):
        h = str((v or {}).get("channel_id") or "")
        h = h[3:].lower() if h.startswith("ig:") else ""
        if h and h not in order:
            order.append(h)
    cut = (now - timedelta(hours=3)).isoformat()
    pick = []
    for h in order:
        row = conn.execute("SELECT last_try, status FROM ig_accounts WHERE handle=? AND active=1", (h,)).fetchone()
        last_at = conn.execute("SELECT MAX(d.at) FROM ig_media_daily d JOIN ig_media m ON m.media_id=d.media_id WHERE m.handle=? AND d.date=?", (h, day)).fetchone()
        if row and row[0] == day and row[1] == "ok" and last_at and last_at[0] and last_at[0] <= cut:
            pick.append(h)
        if len(pick) >= n:
            break
    if not pick:
        return 0
    t = instagram.collect(conn, only=set(pick), force=True, max_calls=n)
    mark.write_text(day)
    print(f"  · IG 두 번째 읽기(TOP · 추천 위 {len(pick)}곳 · 지금 시간당): 성공 {len(t['ok'])} · 실패 {len(t['failed'])}")
    return len(t["ok"]) + len(t["failed"]) + len(t.get("notpro") or [])  # 쓴 호출 수(다음 읽기 몫 계산)


IG_LAST = {}


def ig_step(conn):
    """Instagram(Meta Graph API · 하루 1회) → 문제 목록"""
    if instagram.paused():  # 12/14 총괄: Meta 개발자 계정 확인 전까지 IG 는 한 번도 안 부름
        print("Instagram: " + instagram.PAUSE_NOTE)
        return ["Instagram 쉬는 중: Meta 개발자 계정 확인 전이라 모으지 않아요(마지막 자료 그대로)"]
    print(f"Instagram 계정(Meta Graph API · 공식 · 하루 1회 · 계정당 최근 게시물 {instagram.IG_MEDIA}개 · 최대 {instagram.IG_MAX_ACCOUNTS}계정)")
    probs = []
    if instagram.gentle():  # 12/14 Meta 막힘이 풀린 날: 계정 수집만 · 한 회차 GENTLE_N곳 · 해시태그 · 전체 기간 · 추가 확인은 쉼(총괄 · 몰아 부르지 않기)
        try:
            t = instagram.collect(conn, max_calls=instagram.GENTLE_N)
            print(f"  살살 모드: 성공 {len(t['ok'])} · 실패 {len(t['failed'])} · 다음 회차 {t['skipped']}")
            if t.get("stop"):
                probs.append("Instagram 수집 멈춤: Meta 가 다시 막았어요(" + t["stop"][:80] + ")")
        except Exception as e:
            probs.append("Instagram 수집 실패(기존 자료는 그대로): " + instagram.scrub(e)[:200])
        return probs
    try:
        t = instagram.collect(conn, max_calls=trial.IG_BASE_ACC if instagram.RUN_CAP else None)
        IG_LAST.clear()
        IG_LAST.update(t)
        print(f"  성공 {len(t['ok'])} · 프로페셔널 아님 {len(t['notpro'])} · 실패 {len(t['failed'])} · 오늘 이미 함 {t['skipped']} · 상한 넘음 {len(t['over'])}")
        probs += [f"Instagram {h} 수집 실패(기존 자료는 그대로 · 내일 다시)" for h in t["failed"]] + t["alerts"]
        if not t.get("stop"):
            used = len(t["ok"]) + len(t["failed"]) + len(t["notpro"])
            try:  # 바깥 IG 위 50줄 직접 읽은 값(12/15 총괄 승인 · 12/16부터 12:50 칸~ · 하루 호출 합 ≤30 · 12/17 직접값 없는 위쪽 줄부터 · 두 번째 읽기보다 먼저)
                import ig_reread
                r = ig_reread.run(print, budget=IG_HOUR_CAP - used)
                used += (r or {}).get("calls") or 0
            except Exception as e:
                probs.append("IG 바깥 다시 읽기 실패(기존 자료는 그대로): " + instagram.scrub(e)[:160])
            if not instagram.RUN_OUT:
                used += ig_second_read(conn, used)
        if t.get("stop"):  # Meta 가 개발자 계정을 막음(12/14) → 계정마다 실패로 세지 않고 한 줄로
            probs.append("Instagram 수집 멈춤: Meta 개발자 계정 확인이 필요해요(사용자가 developers.facebook.com 에서 '계정 확인' · 기존 자료는 그대로)")
    except Exception as e:
        probs.append("Instagram 수집 실패(기존 자료는 그대로): " + instagram.scrub(e)[:200])
    if instagram.RUN_OUT:  # 수집 늘리기 시험(12/17 고침): 회차 호출 몫을 계정 새 글 · 직접값 읽기에 먼저 다 씀 → 나머지 단계는 시도하지 않고 다음 회차에(실패로 세지 않음)
        print(f"  · 이번 회차 호출 몫({instagram.RUN_CAP}회) 끝 → 내 저장 · 해시태그 · 저장 확인 · 놓친 영상은 다음 회차에")
        return probs
    try:  # 인스타 내 저장 · 좋아요 새것(2026-12-08 · ig_mysave.py): 새 계정 나누기(한 번에 15곳) → 개인은 부계정 읽기 목록 · 프로는 후보
        import ig_mysave
        ig_mysave.step(conn)
    except Exception as e:
        probs.append("인스타 내 저장 계정 나누기 실패(기존 자료는 그대로): " + instagram.scrub(e)[:200])
    if instagram.RUN_OUT:
        return probs
    try:  # 넓게 모으기(2026-12-08): 우리 분야 해시태그 공식 검색 · 태그마다 하루 1번 · 한 실행에 9개까지 · 7일 25개 안(ig_tags.py)
        import ig_tags
        ig_tags.collect(conn)
    except Exception as e:
        probs.append("Instagram 해시태그 모으기 실패(기존 자료는 그대로): " + instagram.scrub(e)[:200])
    if instagram.RUN_OUT:
        return probs
    try:  # 인스타 저장 레퍼런스 묶음: 처음 한 번 [A] 넣기 → [B] 하루 100곳 안쪽 확인 → 다 되면 팔로워 순으로 150곳까지(ig_ref.py)
        import ig_ref
        if ig_ref.prepare(conn):  # 처음 한 번: [A] 를 목록에 넣고 바로 수집(B 확인보다 먼저 · 한도 몫)
            t2 = instagram.collect(conn)
            print(f"  새로 넣은 계정 수집: 성공 {len(t2['ok'])} · 프로페셔널 아님 {len(t2['notpro'])} · 실패 {len(t2['failed'])}")
        if ig_ref.SPLIT.exists():
            ig_ref.check(conn)  # 수집 뒤 남은 한도로만(사용률 80% 넘으면 멈춤 · 하루 100곳)
            if ig_ref.promote(conn):
                instagram.collect(conn)
        try:  # 12/16 표본 늘리기: 상한 단계 올림(igcap) → 확인된 저장 계정 하루 60곳씩 추적으로(다음 회차부터 돌려 읽기)
            import igcap
            igcap.step()
            n_more = ig_ref.promote_more(conn) if ig_ref.SPLIT.exists() else 0
            if n_more:
                print(f"  Instagram 저장 계정 {n_more}곳을 추적에 더함(상한 {igcap.cap()})")
        except Exception as e:
            probs.append("Instagram 저장 계정 추적 올리기 실패(기존 자료는 그대로): " + instagram.scrub(e)[:200])
    except Exception as e:
        probs.append("Instagram 저장 레퍼런스 확인 실패(기존 자료는 그대로): " + instagram.scrub(e)[:200])
    if instagram.RUN_OUT:
        return probs
    missed_step(conn, "instagram")  # 더블 체크 장부 → 프로 계정만 넣기(12/16 · 하루 확인 5호출)
    try:
        x = instagram.check_expiry(conn)
        if x["warn"]:
            probs.append("Instagram: " + x["warn"])
    except Exception as e:
        probs.append("Instagram 열쇠 기한 확인 실패: " + instagram.scrub(e)[:120])
    return probs


def ko_step(conn):
    """외국어 제목 한국어로(ko_title.py · 맥 claude -p · 비용 0 · 실패해도 계속)"""
    try:
        import ko_title
        ko_title.run(conn)
    except Exception as e:
        print("  · 제목 번역 건너뜀: " + scrub(e)[:120])


TT_BLOCK_RE = re.compile(r"\b403\b|forbidden|captcha|verify|확인 요구|보안 확인", re.I)


def _tt_log_pos():
    try:
        return tiktok.LOG.stat().st_size
    except OSError:
        return 0


def _tt_trial_after(t, pos, kind):
    """수집 늘리기 시험(12/16): 이번 회차에 429 · 403 · 캡차가 있었으면 그날 TikTok 멈춤 + 시험 되돌림 · 회차 기록"""
    blocked = ""
    try:
        with tiktok.LOG.open("rb") as f:
            f.seek(pos)
            new = f.read().decode("utf-8", "replace")
        m = TT_BLOCK_RE.search(new)
        if m:
            blocked = m.group(0)
    except OSError:
        pass
    if t and t.get("ratelimit"):
        blocked = blocked or "429"
    try:
        import blockflag
        if blocked and not blockflag.stopped("tiktok"):
            blockflag.stop("tiktok", f"수집 중 {blocked}", print)
        if blocked or blockflag.stopped("tiktok"):
            trial.revert("tiktok", f"TikTok {blocked or '막힘'}", print)
    except Exception as e:  # noqa: BLE001
        print("  · 시험 되돌림 확인 실패: " + scrub(e)[:100])
    if trial.on():
        n = len((t or {}).get("ok") or []) + len((t or {}).get("failed") or [])
        trial.record("tiktok", kind, n, n, blocked)


def tiktok_extra():
    """수집 늘리기 시험 추가 회차(TikTok 19:40 · 23:40): 최근 3일 안에 올린 계정만 다시 + 넓게 모음 새 계정 15 → 화면 다시"""
    conn = open_db()
    if not trial.active("tiktok"):
        why = "시험 꺼짐" if not trial.on() else "오늘 막힘 · 되돌림"
        print(f"TikTok 추가 회차({trial.slot(trial.TT_SLOTS)}): 쉼({why})")
        if trial.on():
            trial.record("tiktok", "extra", 0, 0, "", "쉼 · " + why)
        return 0
    print(f"TikTok 추가 회차({trial.slot(trial.TT_SLOTS)} · 수집 늘리기 시험 · yt-dlp · 로그인 없음)")
    probs = []
    try:
        p0 = _tt_log_pos()
        t = tiktok.collect(conn, recent_only=True)
        print(f"  성공 {len(t['ok'])} · 실패 {len(t['failed'])} · 건너뜀 {t['skipped']}")
        _tt_trial_after(t, p0, "extra")
        if trial.active("tiktok"):
            probs += tt_wide_step(conn, t)
    except Exception as e:
        probs = ["TikTok 추가 회차 실패(기존 자료는 그대로): " + scrub(e)[:200]]
    rebuild(conn, tiktok_problems=probs)
    print("저장: web/report.json")
    return 0


def instagram_extra():
    """수집 늘리기 시험 추가 회차(Instagram 10 · 14 · 18 · 20 · 22시 50분): 계정 수집만 · 호출 40회까지 · 오래 안 읽은 계정부터"""
    conn = open_db()
    if instagram.paused() or instagram.gentle() or not trial.active("instagram"):
        why = "IG 쉬는 중" if instagram.paused() or instagram.gentle() else "시험 꺼짐" if not trial.on() else "오늘 막힘 · 되돌림"
        print(f"Instagram 추가 회차({trial.slot(trial.IG_SLOTS)}): 쉼({why})")
        if trial.on():
            trial.record("instagram", "extra", 0, 0, "", "쉼 · " + why)
        return 0
    print(f"Instagram 추가 회차({trial.slot(trial.IG_SLOTS)} · 수집 늘리기 시험 · 호출 {trial.IG_RUN_CAP}회까지)")
    instagram.RUN_CAP = trial.IG_RUN_CAP
    probs, t = [], {}
    try:
        t = instagram.collect(conn, max_calls=trial.IG_RUN_CAP)
        print(f"  성공 {len(t['ok'])} · 프로페셔널 아님 {len(t['notpro'])} · 실패 {len(t['failed'])} · 다음 회차 {t['skipped']}")
        if t.get("stop"):
            probs.append("Instagram 수집 멈춤(" + str(t["stop"])[:80] + ")")
    except Exception as e:
        probs.append("Instagram 추가 회차 실패(기존 자료는 그대로): " + instagram.scrub(e)[:200])
    if not instagram.RUN_OUT and not (t or {}).get("stop"):  # 12/17: 계정을 다 읽고 몫이 남으면 → 직접값 없는 바깥 위쪽 줄 → 전체 기간 되짚기(같은 40회 안)
        try:
            import ig_reread
            ig_reread.run(print, budget=trial.IG_RUN_CAP - instagram.RUN_USED)
        except Exception as e:
            probs.append("IG 바깥 다시 읽기 실패(기존 자료는 그대로): " + instagram.scrub(e)[:160])
        if not instagram.RUN_OUT:
            alltime_step("instagram")
    print(f"  · 이번 회차 IG 호출 {instagram.RUN_USED}/{trial.IG_RUN_CAP}")
    _ig_trial_after(t, "extra")
    rebuild(conn, ig_problems=probs)
    print("저장: web/report.json")
    return 0


def _ig_trial_after(t, kind):
    import blockflag
    stop = (t or {}).get("stop") or ""
    blocked = stop if (stop and not instagram.RUN_OUT) else ""
    if blocked or blockflag.stopped("instagram"):
        trial.revert("instagram", f"Meta {blocked or '막힘 · 한도'}", print)
    if trial.on():
        n = len((t or {}).get("ok") or []) + len((t or {}).get("failed") or []) + len((t or {}).get("notpro") or [])
        trial.record("instagram", kind, n, instagram.RUN_USED, blocked[:60])


def main():
    if "--tiktok-only" in sys.argv and trial.tt_extra():  # 수집 늘리기 시험 추가 회차(19:40 · 23:40 · 12/16 ~ 12/23 · trial.py)
        return tiktok_extra()
    if "--instagram-only" in sys.argv and trial.ig_extra():  # 수집 늘리기 시험 추가 회차(10 · 14 · 18 · 20 · 22시 50분)
        return instagram_extra()
    if "--instagram-only" in sys.argv:  # 하루 1회 자동 실행용: Instagram 만 모으고 화면 자료 다시 만들기(YouTube API 0)
        conn = open_db()
        if trial.active("instagram"):  # 수집 늘리기 시험(12/16): 기본 회차도 호출 40회까지(계정 30 + 해시태그 · 확인 등)
            instagram.RUN_CAP = trial.IG_RUN_CAP
        probs = ig_step(conn)
        if trial.on():
            _ig_trial_after(IG_LAST, "base")
        if not instagram.paused() and not instagram.gentle() and not instagram.RUN_OUT:  # 쉬는 중 · 살살 모드(12/14) · 회차 몫 끝(12/17)이면 전체 기간 IG 도 부르지 않음(릴스 파일 읽기는 보기 사본 30분 회차가 함)
            alltime_step("instagram")  # 전체 기간(하루 20계정 · 시간당 한도 안)
        ko_step(conn)
        rebuild(conn, ig_problems=probs)
        print("저장: web/report.json")
        return 0
    if "--tiktok-only" in sys.argv:  # 하루 1회 자동 실행용: TikTok 만 모으고 화면 자료 다시 만들기(YouTube API 0)
        conn = open_db()
        print(f"TikTok 계정(yt-dlp · 공개 정보 · 하루 1회 · 계정당 {tiktok.TT_VIDEOS}개 · 최대 {tiktok.TT_MAX_ACCOUNTS}계정)")
        try:  # 바깥 순위(vosscore · buzzlytics) TikTok 위 50 다시 읽기(12/14 20 → 50 · 월간 더함 · 그 영상만 못 보는 오류는 막힘으로 안 셈) — 하루 1번 · 08:40 칸은 오늘 vosscore 파일이 있을 때만, 아니면 14:40(12/15 총괄) · 막힘 2번이면 그날 멈춤(12/8 · 총괄 승인 · tt_reread.py)
            import tt_reread
            tt_reread.run(print)
        except Exception as e:
            print("  · TikTok 바깥 다시 읽기 실패(수집은 계속): " + scrub(e)[:120])
        try:  # TikTok 놓친 큰 영상(총괄 recall · 12/14 승인 · yt-dlp 하루 20개) → 전체 기간 + 작성자는 추천 후보
            import alltime
            alltime.ensure(conn)
            alltime.recall_pull_tt(conn)
        except Exception as e:
            print("  · TikTok 놓친 큰 영상 읽기 실패(수집은 계속): " + scrub(e)[:120])
        missed_step(conn, "tiktok")  # 더블 체크 장부(12/16) · 하루 20개 · 막힌 날 쉼
        try:  # ③ 비슷한 추천: 추천 피드 TikTok 줄 숫자(yt-dlp · 하루 30 · 12/16 · similar.py)
            import similar
            similar.fill_feed_tt(conn, print)
        except Exception as e:
            print("  · 추천 피드 TikTok 숫자 채우기 실패(수집은 계속): " + scrub(e)[:120])
        try:
            _p0 = _tt_log_pos()
            t = tiktok.collect(conn)
            print(f"  성공 {len(t['ok'])} · 실패 {len(t['failed'])} · 오늘 이미 함 {t['skipped']} · 상한 넘음 {len(t['over'])}")
            _tt_trial_after(t, _p0, "base")
            probs = list(t["alerts"])  # 계정별 실패는 화면 위 한 줄 요약(tt_status)으로 · 사흘 연속 알림만 문제 목록에(2026-12-07)
            probs += tt_wide_step(conn, t)
            if not (t.get("ratelimit") or t.get("later")):  # 추적 수집이 막혔으면 전체 기간도 쉼
                try:  # 오후 칸(14:40)에 추천 · TOP 영상 두 번째 읽기(12/14 총괄 · 숫자 신뢰 · 같은 날 두 기록 → 지금 시간당)
                    import tt_reread
                    tt_reread.afternoon(print)
                except Exception as e:  # noqa: BLE001
                    print("  · TikTok 오후 두 번째 읽기 실패(수집은 계속): " + scrub(e)[:120])
                alltime_step("tiktok")  # 전체 기간(하루 30계정 · 쉼)
                if datetime.now(KST).hour >= 14:  # 영상 추적 학습 A(12/15 · 총괄 승인 · 14:40 칸 끝 · 하루 10개 · 장면 5장 → 맥 claude -p · 비용 0)
                    try:
                        import scene_ai
                        scene_ai.run(print)
                    except Exception as e:  # noqa: BLE001
                        print("  · 장면 분석 실패(수집은 계속): " + scrub(e)[:120])
                try:  # 대시보드 TikTok 영상 숫자 매일 다시 읽기(12/15 · 사용자 승인 · 하루 1번 · TikTok 회차 맨 끝 · 10개씩 한 프로세스 · 끊김이면 5분 쉬고 한 번 이어 · tt_refresh.off 로 끔)
                    import tt_refresh
                    tt_refresh.run(print)
                except Exception as e:  # noqa: BLE001
                    print("  · TikTok 대시보드 숫자 다시 읽기 실패(수집은 계속): " + scrub(e)[:120])
        except Exception as e:
            probs = ["TikTok 수집 실패(기존 자료는 그대로): " + scrub(e)[:200]]
        ko_step(conn)
        rebuild(conn, tiktok_problems=probs)
        print("저장: web/report.json")
        return 0
    if "--youtube-only" in sys.argv:  # 매일 08:45 자동 실행용(2026-12-08 · 총괄 · 사용자 승인): YouTube 채널 · 영상 숫자만
        return youtube_only()
    only = "--report-only" in sys.argv  # API 를 부르지 않고 저장된 기록으로 화면 데이터만 다시 만듦
    conn = open_db()
    yt = YT(conn)
    print("1) 채널 수집" + (" — 건너뜀(--report-only)" if only else ""))
    problems = [] if only else collect_channels(conn, yt)
    print("1-2) 자동 추천 채널(다른 탭 자료로 고름 · 하루 %d단위까지 · search.list 안 씀)" % discover.AUTO_DAILY_UNITS + (" — 목록만 맞춤" if only else ""))
    if only:
        try:
            discover.ensure_tables(conn)
            discover.sync(conn, discover.compute(conn)[0])
        except Exception as e:
            problems.append("자동 추천 계산 실패: " + scrub(e))
    else:
        a = discover.run(conn)
        print(f"  새로 넣음 {len(a['added'])}개 · 수집 {len(a['collected'])}개 · 하루 몫이 모자라 미룸 {a['skipped']}개")
        if a["error"]:
            problems.append("자동 추천: " + a["error"])
        try:  # 추천 후보(suggest.py · 12/8): 이름만 아는 YouTube 후보 → 채널 id(하루 몇 단위)
            import suggest
            suggest.resolve(conn, print)
        except Exception as e:
            problems.append("추천 후보 채널 확인: " + scrub(e))
        try:  # ④ YouTube '추천 채널' 칸(채널마다 주 1회 · 하루 100단위 안 · 12/8)
            import suggest
            suggest.sections(conn, print)
            suggest.rep_videos(conn, print)  # 칸 후보의 대표 영상(하루 ≤20단위 · ★ · 🎯 재료)
        except Exception as e:
            problems.append("추천 후보 추천 채널 칸: " + scrub(e))
    if not only:
        print(f"1-3) TikTok 계정(yt-dlp · 공개 정보 · 하루 1회 · 계정당 {tiktok.TT_VIDEOS}개 · 최대 {tiktok.TT_MAX_ACCOUNTS}계정)")
        try:
            _p0 = _tt_log_pos()
            t = tiktok.collect(conn)
            print(f"  성공 {len(t['ok'])} · 실패 {len(t['failed'])} · 오늘 이미 함 {t['skipped']} · 상한 넘음 {len(t['over'])}")
            _tt_trial_after(t, _p0, "base")
            problems += t["alerts"]
            problems += tt_wide_step(conn, t)
        except Exception as e:
            problems.append("TikTok 수집 실패(기존 자료는 그대로): " + scrub(e)[:200])
        print("1-4) ", end="")
        problems += ig_step(conn)
    print("2) 대시보드 트렌드 읽기(읽기만)")
    trends = analyze.trend_context()
    if trends:
        n = 0 if only else fetch_trend_meta(conn, yt, trends)
        print(f"  인기 태그 {len(trends['tags'])}개 · 인기 영상 {len(trends['videos'])}개 ({trends['video_date']}) · 새로 태그 받은 영상 {n}개")
    else:
        problems.append("대시보드 데이터(data/trends.db)를 찾지 못해 트렌드 겹침 · 추천을 건너뛰었어요.")
    print("3) 분석")
    report = analyze.build(conn, trends)
    if not only:  # ③ 추천 후보 취향 검색(suggest.py · 하루 1회 · search.list 5회 상한 안 · 12/8 · 총괄) — 채널별 검색 추천보다 먼저 1회 몫을 씀
        try:
            import suggest
            suggest.search_one(conn, yt, print)
        except Exception as e:
            problems.append("추천 후보 취향 검색: " + scrub(e))
    if not only:  # ② 추천 후보 자동 추가 · 7일 시험(YouTube 3 · TikTok 2 · Instagram 프로 2 · suggest_trial.on 이 있을 때만 · 플랫폼별 suggest_trial_<p>.off · 12/8)
        try:
            import suggest
            suggest.trial(conn, report, print)
        except Exception as e:
            problems.append("추천 후보 7일 시험: " + scrub(e))
    searched = [] if only else search_recs(conn, yt, report)
    if searched:
        print(f"  검색 추천: {', '.join(searched)}")
    hook_note = None if only else hooks_step(conn, report)
    if searched or hook_note:
        report = analyze.build(conn, trends)
    log = yt.write_log("(화면만 다시 만듦)" if only else "")
    finish(conn, yt, report, problems)
    print("4) 저장: web/report.json")
    print("   " + log)
    for p in problems:
        print("   ! " + p)
    return 0


def youtube_only():
    """YouTube 추적 채널의 하루 숫자(channel_daily) · 최근 영상 숫자(video_daily)만 모아요.
    channels.list(50개 묶음) · playlistItems · videos.list 만 · search.list · 자동 추천 · 훅 자막은 안 함(채널 약 270 → 하루 약 550단위).
    같은 날 이미 모았으면(활성 채널의 90% 이상이 오늘 기록) 건너뜀(--force 면 다시). 실패해도 기존 기록은 그대로."""
    conn = open_db()
    day = today()
    active = conn.execute("SELECT COUNT(*) FROM channels WHERE active=1").fetchone()[0]
    done = conn.execute("SELECT COUNT(DISTINCT d.channel_id) FROM channel_daily d JOIN channels c ON c.channel_id=d.channel_id "
                        "WHERE c.active=1 AND d.date=?", (day,)).fetchone()[0]
    if active and done >= active * 0.9 and "--force" not in sys.argv:
        print(f"YouTube: 오늘({day}) 이미 모았어요({done}/{active}채널) · 건너뜀")
        missed_step(conn, "youtube")
        trial_step(conn)  # 오늘 몫을 아직 안 넣었으면(놓친 회차 따라잡기)
        alltime_step()  # 전체 기간 모으기는 따로 하루 몫이 있어 이어서(이미 다 썼으면 바로 끝)
        return 0
    yt = YT(conn)
    print(f"YouTube 채널 · 영상 숫자({day} · search.list 안 씀)")
    problems = collect_channels(conn, yt)
    trends = analyze.trend_context()
    if trends:
        try:
            fetch_trend_meta(conn, yt, trends)
        except Exception as e:
            problems.append("인기 영상 태그 받기 실패: " + scrub(e)[:120])
    log = yt.write_log("(YouTube 만 · 매일 08:45)")
    try:  # TikTok · Instagram 문제 줄은 그대로 두고 YouTube 몫만 바꿔 끼움
        keep = [x for x in json.loads(OUT.read_text(encoding="utf-8")).get("problems", []) if x.startswith(("TikTok", "Instagram"))]
    except Exception:
        keep = []
    ko_step(conn)
    report = analyze.build(conn, trends)
    finish(conn, yt, report, keep + problems)
    print("저장: web/report.json")
    print("   " + log)
    print(f"   이번 실행 단위: {sum(yt.run_units.values())} · {dict(yt.run_units)}")
    for p in problems:
        print("   ! " + p)
    missed_step(conn, "youtube")
    trial_step(conn, report)
    try:  # ③ 비슷한 추천: 추천 피드 YouTube 줄 videos.list(하루 30개 · 1단위 · 12/16 · similar.py)
        import similar
        similar.fill_feed_yt(conn, print)
    except Exception as e:
        print("  · 추천 피드 YouTube 채우기 실패(수집은 계속): " + scrub(e)[:120])
    if overdue(day):
        print("   ! 수집이 너무 오래 걸려 전체 기간 모으기는 다음 회차에")
    else:
        alltime_step()
        revive_step(conn)  # 12/21: 되짚기 다음, 남는 몫으로(취향 검색 · 첫 5초 자막)
    return 0


def hooks_step(conn, report):
    """잘 된 영상(채널마다 조회수 상위) 첫 5초 자막(hooks · yt-dlp · YouTube API 0 · 하루 HOOKS_DAILY_MAX) → 한 줄 | None
    · 채널마다 돌아가며(한 채널이 다 차지하지 않게) 조회수 높은 것부터 · 12/21 총괄 승인: 08:45 youtube-only 끝에서도 부름"""
    have = {r[0] for r in conn.execute("SELECT video_id FROM hooks")}

    def hit_q(c):
        return [v["id"] for v in sorted(c.get("hits", []), key=lambda v: -(v.get("views") or 0))  # 조회수 높은 순(2026-12-07)
                if v["id"] not in have]
    own = [c for c in report["channels"] if c.get("own") and (c.get("platform") or "youtube") == "youtube"]  # 훅 자막은 YouTube 만
    others = [c for c in report["channels"] if not c.get("own") and not c.get("auto") and (c.get("platform") or "youtube") == "youtube"]  # 훅 자막(하루 10개)은 직접 넣은 채널 몫
    cands = []
    for c in own:  # 우리 팀: 터진 영상 + 비교용으로 '범위 안' 보통 영상 3개(첫 5초를 터진 것과 견주려고)
        cands += hit_q(c)
        cands += [v["id"] for v in c.get("videos", []) if v.get("band") == "안" and v["id"] not in have][:3]
    queues = [hit_q(c) for c in others]
    cands += [q[i] for i in range(max(map(len, queues), default=0)) for q in queues if i < len(q)]
    got, tried, left = hooks.fetch(conn, cands)
    note = f"자막 {got}/{tried}개 받음 · 오늘 남은 {left}개"
    print("  훅(자막 앞 5초): " + note)
    return note if tried else None


SEARCH_SKIP_AT = 8000  # 12/21 총괄: 오늘 할당량 합계가 이 근처면 되살린 검색은 그날 건너뜀(9,000 멈춤은 그대로)


def revive_step(conn):
    """12/8 뒤 멈췄던 '전체 수집에만 있던' 단계 되살리기(12/21 총괄 승인 · H54) — 08:45 youtube-only 맨 끝(전체 기간 되짚기 다음):
    ① 취향 검색 suggest.search_one(search.list 1 + videos 1 ≈ 101단위 · 하루 1번) ② 첫 5초 자막 hooks(API 0 · 하루 10개).
    전체 기간 되짚기 · 시간당 레이더(먼저 승인된 몫)가 쓴 뒤 남는 몫으로만. 실패해도 수집 결과는 그대로."""
    changed = False
    try:
        yt = YT(conn)
        total = yt.used()[1]
        if total >= SEARCH_SKIP_AT:
            print(f"  · 취향 검색 건너뜀(오늘 합계 {total}단위 ≥ {SEARCH_SKIP_AT})")
        else:
            import suggest
            n = suggest.search_one(conn, yt, print)
            changed = bool(n)
            yt.write_log("(취향 검색 · 08:45 끝)")
    except Exception as e:  # noqa: BLE001
        print("  · 취향 검색 실패(수집은 계속): " + scrub(e)[:120])
    try:
        rep = json.loads(OUT.read_text(encoding="utf-8"))
        if hooks_step(conn, rep):
            changed = True
    except Exception as e:  # noqa: BLE001
        print("  · 첫 5초 자막 실패(수집은 계속): " + scrub(e)[:120])
    if changed:
        rebuild(conn)


def trial_step(conn, report=None):
    """추천 후보 자동 추가 · 7일 판정(suggest.trial · 12/8 승인 · 12/21 총괄: '전체 수집'에만 있어 12/8 뒤로 안 돌았음 → 08:45 회차 끝으로)
    search.list 0 · IG 프로 확인 하루 4호출까지 · 하루 몇 곳은 trial_log 로 세서 여러 번 불려도 YouTube 3 · TikTok 2 · Instagram 2 를 안 넘음.
    넣거나 뺀 게 있으면 화면 자료를 다시 만듦. 실패해도 수집 결과는 그대로."""
    try:
        import suggest
        if report is None:
            report = json.loads(OUT.read_text(encoding="utf-8"))
        r = suggest.trial(conn, report, print)
        got = _trial_fetch(conn, r.get("in") or [])
        changed = bool(r.get("in") or r.get("out") or r.get("keep") or got)
        if changed:
            report = rebuild(conn) or report
        import autolearn  # 12/21: 자동 출처 성과 판정 → 통과는 취향 ×1(30% 상한) · 떨어지면 멈춤
        a = autolearn.judge(conn, json.loads(OUT.read_text(encoding="utf-8")) if changed else report, print)
        if a.get("pass") or a.get("stop"):
            rebuild(conn)
    except Exception as e:  # noqa: BLE001
        print("  · 추천 후보 7일 시험 · 자동 학습 실패(수집은 계속): " + scrub(e)[:120])


def _trial_fetch(conn, added):
    """오늘 자동으로 넣은 곳의 최근 영상을 바로 모음(12/21 · 시험 첫날부터 표본에) — YouTube 채널당 약 3단위(add 몫) · TikTok yt-dlp · IG 프로 1~2호출.
    실패해도 다음 정기 회차가 모음. 반환 모은 곳 수"""
    import sources
    n = 0
    yt_keys = [k.split(":", 1)[1] for k in added if k.startswith("youtube:")]
    tt_keys = [k.split(":", 1)[1] for k in added if k.startswith("tiktok:")]
    ig_keys = [k.split(":", 1)[1] for k in added if k.startswith("instagram:")]
    if yt_keys:
        try:
            import suggest
            yt = YT(conn, bucket="add")
            order = [e for e, _p, _o in sources.read_channels()]
            for k in yt_keys:
                url = suggest.canon_url("youtube", k)
                sort = order.index(url) if url in order else len(order)
                if collect_one(conn, yt, url, ("id", k), False, sort, known_id=k):
                    n += 1
            yt.write_log("(자동 추가 첫 수집)")
        except Exception as e:  # noqa: BLE001
            print("  · 자동 추가 YouTube 첫 수집 실패(다음 회차에): " + scrub(e)[:120])
    try:
        import blockflag
        tt_stop = blockflag.stopped("tiktok")  # 오늘 막혀서 멈춘 날이면 다시 시도 안 함(force 로 넘지 않게)
    except Exception:
        tt_stop = False
    if tt_keys and not tt_stop:
        try:
            t = tiktok.collect(conn, only=["@" + k for k in tt_keys], force=True, log=lambda s: None)
            n += len(t.get("ok") or [])
        except Exception as e:  # noqa: BLE001
            print("  · 자동 추가 TikTok 첫 수집 실패(다음 회차에): " + scrub(e)[:120])
    if ig_keys and not instagram.paused() and not instagram.gentle():
        try:
            t = instagram.collect(conn, only=set(ig_keys), force=True, log=lambda s: None, max_calls=4)
            n += len(t.get("ok") or [])
        except Exception as e:  # noqa: BLE001
            print("  · 자동 추가 Instagram 첫 수집 실패(다음 회차에): " + scrub(e)[:120])
    return n


def missed_step(conn, plat):
    """놓친 영상 자동 보강(missed_fill.py · 12/16 총괄 · 사용자 승인) — 더블 체크 장부 → 영상 채우기 · 계정 넣기 · 까닭 세기 · 21일 판정.
    YouTube 이 일 하루 250단위 안 · search.list 0 · Apify 0 · 끄기 missed_fill.off. 실패해도 수집 결과는 그대로."""
    try:
        import missed_fill
        {"youtube": missed_fill.youtube, "tiktok": missed_fill.tiktok_step, "instagram": missed_fill.instagram_step}[plat](conn, print)
    except Exception as e:
        print(f"  · 놓친 영상 보강({plat}) 실패(수집은 계속): " + scrub(e)[:120])


def alltime_step(plat="youtube"):
    """TOP '전체 기간(2024~)' 모으기(alltime.py · 12/8 총괄 승인). YouTube = 하루 최대 1,500단위 · quota 합계 9,000 넘으면 멈춤 · search.list 0
    · TikTok = yt-dlp 정보만 하루 30계정 · Instagram = business_discovery 하루 20계정.
    각 수집 작업(catchup 으로 감싼 08:45 · 08:40/14:40 · 08:50/12:50/16:50) 뒤에 붙어 돌아요. 실패해도 수집 결과는 그대로."""
    try:
        import alltime
        alltime.run() if plat == "youtube" else alltime.run_platform(plat)
    except Exception as e:  # noqa: BLE001
        print("   ! 전체 기간 모으기 실패: " + scrub(e)[:160])


def attach_ai(conn, report, scene_ai):
    """분석된 영상(video_ai)만 보고서의 영상 줄에 'ai' 를 붙이고, report['refs'] 에 최근 레퍼런스 30개(메모 · 분석)"""
    scene_ai.ensure(conn)
    done = {(p, str(v)) for p, v in conn.execute("SELECT DISTINCT platform, video_id FROM video_ai WHERE ok=1")}
    report["refs"] = scene_ai.refs(conn)
    report["ref_counts"] = scene_ai.ref_counts(conn)
    if not done:
        return
    cache = {}

    def put(pl, row):
        vid = str(row.get("id") or "")
        if (pl, vid) in done:
            if (pl, vid) not in cache:
                cache[(pl, vid)] = scene_ai.ai_of(conn, pl, vid)
            if cache[(pl, vid)]:
                row["ai"] = cache[(pl, vid)]
    for c in report.get("channels") or []:
        pl = c.get("platform") or "youtube"
        for key in ("videos", "hits"):
            for v in c.get(key) or []:
                put(pl, v)
    for pl, rows in ((report.get("recs") or {}).items()):
        if isinstance(rows, list):
            for r in rows:
                put(pl, r)
    for src in ((report.get("monthly") or {}).get("data") or {}, (report.get("wide") or {}).get("data") or {}):
        for pl, months in src.items():
            for rows in months.values():
                for r in rows:
                    put(pl, r)


def _yt_gate_band():
    try:
        import scene_ai
        return scene_ai.gate_band()
    except Exception:  # noqa: BLE001
        return {"cooldown": False, "minutes_left": 0, "until": 0}


def finish(conn, yt, report, problems, last_run=None):
    """report.json 에 할당량 · 자동 추천 몫을 붙여 저장(수집 끝 · 화면 서버의 자동 추천 수집 뒤 공통)"""
    calls, units = yt.used()
    report.update({
        "generated_at": datetime.now(KST).isoformat(timespec="minutes"),
        "problems": problems,
        "yt_gate": _yt_gate_band(),  # 유튜브 문지기 쉬는 중(보기 사본 띠 · 12/21)
        "quota": {"run_units": last_run.get("run_units", 0) if last_run else sum(yt.run_units.values()),
                  "run_detail": last_run.get("run_detail", {}) if last_run else yt.run_units, "today_units": units,
                  "search_calls": yt.used("search")[0], "search_max": SEARCH_DAILY_MAX,
                  "per_run_estimate": 2 * len(report["channels"]) + len(report["channels"]) // 50 + 2},  # 채널당 playlistItems 1 + videos 1 · channels.list 는 50개 묶음(첫 수집 때만 채널당 1)
        "hooks_limit": {"max": hooks.HOOKS_DAILY_MAX, "used_today": hooks.used_today(conn)},
        "auto_units": {"used": discover.auto_used(conn), "max": discover.AUTO_DAILY_UNITS},
        "add_units": conn.execute("SELECT COALESCE(SUM(units),0) FROM quota WHERE pt_date=? AND method LIKE 'add:%'",
                                  (pt_date(),)).fetchone()[0],  # 화면에서 채널을 넣어 바로 학습한 몫
    })
    try:  # 🎬 영상 AI 분석(화면 A + 내용 B/C) · 레퍼런스(12/15 · 영상 학습 순환 1단계) → 카드 한 줄 · 실패해도 보고서는 그대로
        import scene_ai
        attach_ai(conn, report, scene_ai)
    except Exception as e:  # noqa: BLE001
        print("  · AI 분석 붙이기 실패(보고서는 그대로): " + scrub(e)[:120])
    OUT.parent.mkdir(exist_ok=True)
    tmp = OUT.with_suffix(".tmp")
    tmp.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    tmp.replace(OUT)
    try:  # 보기 사본 올리기(snapshot_deploy.py · 켜기 스위치 snapshot.on 이 있을 때만 · 뒤에서 · 실패해도 수집은 그대로)
        sh = HERE / "snapshot_deploy.py"
        if sh.exists() and (HERE / "snapshot.on").exists():
            subprocess.Popen([sys.executable, "-B", str(sh)], cwd=str(HERE), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
    except Exception:
        pass


def rebuild(conn, tiktok_problems=None, ig_problems=None):
    """API 없이 저장된 기록으로 report.json 다시 만들기(직전 수집의 문제 메시지는 이어서 보여 줌)"""
    try:  # 12/18: '대기'로 남은 학습 기록을 실제 수집 결과로 닫기(호출 0 · 모든 수집 · 30분 회차 뒤에 지남)
        import learnlog
        learnlog.close_queued(conn)
    except Exception as e:  # noqa: BLE001
        print(f"  · 대기 기록 닫기 실패({type(e).__name__})")
    try:
        problems = json.loads(OUT.read_text(encoding="utf-8")).get("problems", [])
        last = json.loads(OUT.read_text(encoding="utf-8")).get("quota", {})
    except Exception:
        problems, last = [], {}
    if tiktok_problems is not None:  # TikTok 만 다시 모았을 때: 지난 TikTok 문제는 바꿔 끼움
        problems = [p for p in problems if not p.startswith("TikTok")] + tiktok_problems
    if ig_problems is not None:  # Instagram 만 다시 모았을 때도 같은 방식
        problems = [p for p in problems if not p.startswith("Instagram")] + ig_problems
    report = analyze.build(conn, analyze.trend_context())
    report["generated_at"] = json.loads(OUT.read_text(encoding="utf-8")).get("generated_at") if OUT.exists() else None
    report["rebuilt_at"] = datetime.now(KST).isoformat(timespec="minutes")
    yt = YT(conn)
    finish(conn, yt, report, problems, last_run=last)


if __name__ == "__main__":
    sys.exit(main())
