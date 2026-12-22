"""③ 우리 취향 '비슷한 추천'(YouTube · TikTok · Instagram) — 2026-12-16 총괄 · 사용자 승인('3번까지 전부' · '인스타까지')

1) 맥에 이미 있는 인기 영상 전부(새 호출 0)에 취향 점수(taste.Scorer ★ · 🎯) → ★2 이상 또는 🎯2 이상만 recs 후보 풀에 더함
   · 기존 recs 점수 그대로 보는 계정과 같이 경쟁 · 줄에 similar: true + similar_why(짧은 한국어)
   · 입구: YouTube = 오늘 인기(market_ext/today_youtube_*) · 대시보드 순위(data/trends.db 쇼츠 · 인기 · 주간 · 후보) · 월별(youtube_monthly/plain/data 이번 달)
           · 전체 기간 자료(at_videos · 놓친 영상 보강 · 받은 것) / TikTok = at_videos(보강 · 인기 탭 · 태그 · 넓게 모음 계정) · 대시보드 TikTok 영상
           / Instagram = at_videos(공식 · 릴스) / 세 플랫폼 = 추천 피드(market_ext/feed_recs_날짜.json · 비서 2)
   · 해시태그 넓게 모음(wide)은 이미 recs 풀에 있어 거기서 문턱만 표시.
2) 같은 채널 · 계정에서 문턱 넘은 서로 다른 영상 2개↑(30일 · 표 sim_seen) → 추천 후보 출처 tracker_similar → 기존 7일 시험(하루 상한 · 단위 · 목록 상한 그대로)
3) 추천 피드 줄: 숫자가 없으면 맥에 있는 자료(at_videos · 레이더)에서 채움 · TikTok 은 TikTok 칸에서 yt-dlp 숫자 읽기(fill_feed_tt · 하루 30 · 막힌 날 쉼)
   · YouTube 는 YouTube 칸(08:45)에서 videos.list(fill_feed_yt · 하루 30개 = 1단위 · 공용 합계 9,000 넘으면 안 함)
   · 못 채우면 순위 경쟁에는 안 넣고 2) 세기에만. 피드 파일은 맥에만(올리지 않음).
비용 0 · search.list 0 · Apify 0 · 예약 시각 그대로(보고서 만들 때 같이 돎).
"""
import glob
import json
import random
import re
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
MARKET = ROOT / "market_ext"
KST = timezone(timedelta(hours=9))
PLATS = ("youtube", "tiktok", "instagram")
DAYS = 30
FEED_DAYS = 7
MIN_STAR, MIN_LV = 2, 2
TRIAL_MIN = 2           # 같은 계정 문턱 넘은 영상 수 → 시험 후보
TT_FILL_DAY = 30        # 추천 피드 TikTok 숫자 채우기(yt-dlp) 하루 상한
POOL_MAX = 400          # 플랫폼마다 풀에 넣는 줄 상한(점수 높은 것부터)
KO = {"roblox": "로블록스", "robloxanimation": "로블록스 애니", "robloxedit": "로블록스", "robloxshorts": "로블록스", "animation": "애니",
      "anime": "애니", "animationmeme": "애니 밈", "minecraft": "마인크래프트", "brainrot": "브레인롯", "italianbrainrot": "브레인롯",
      "fortnite": "포트나이트", "gaming": "게임", "game": "게임", "lego": "레고", "doors": "DOORS", "pou": "Pou", "sprunki": "스프런키",
      "skibiditoilet": "스키비디", "meme": "밈", "memes": "밈", "story": "스토리", "storytime": "스토리", "pixelart": "픽셀아트",
      "cartoon": "만화", "comedy": "코미디", "funny": "웃긴", "dance": "춤", "edit": "에딧", "3danimation": "3D 애니", "blender": "블렌더"}
TT_URL = re.compile(r"tiktok\.com/@([A-Za-z0-9._]{1,40})/video/(\d{8,25})")
IG_URL = re.compile(r"instagram\.com/(?:[A-Za-z0-9._]+/)?(?:reel|reels|p)/([A-Za-z0-9_-]{5,40})")
YT_URL = re.compile(r"(?:watch\?v=|/shorts/|youtu\.be/)([\w-]{11})")


def now():
    return datetime.now(KST)


def ensure(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS sim_seen (platform TEXT, account TEXT, video_id TEXT, day TEXT, stars INTEGER, lv INTEGER,
        views INTEGER, src TEXT, title TEXT, url TEXT, PRIMARY KEY(platform, video_id))""")
    conn.execute("CREATE TABLE IF NOT EXISTS sim_fill (platform TEXT, video_id TEXT, day TEXT, views INTEGER, PRIMARY KEY(platform, video_id))")
    have = {r[1] for r in conn.execute("PRAGMA table_info(sim_fill)")}
    for col, typ in (("published", "TEXT"), ("channel_id", "TEXT"), ("channel", "TEXT"), ("tags", "TEXT"), ("duration", "INTEGER"), ("thumb", "TEXT")):
        if col not in have:  # YouTube 피드 줄 videos.list 로 채운 값(12/16)
            conn.execute(f"ALTER TABLE sim_fill ADD COLUMN {col} {typ}")
    conn.commit()


def _pub(x):
    try:
        d = datetime.fromisoformat(str(x).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def _int(x):
    return x if isinstance(x, int) and not isinstance(x, bool) and x >= 0 else None


def why_ko(hits):
    out = []
    for h in hits:
        k = str(h or "").lstrip("#").lower().replace(" ", "")
        if not k:
            continue
        w = KO.get(k) or ("#" + k if len(k) <= 18 else None)
        if w and w not in out:
            out.append(w)
        if len(out) >= 2:
            break
    return " · ".join(out) or "우리 취향 태그"


def _tracked(conn):
    s = {r[0] for r in conn.execute("SELECT channel_id FROM channels WHERE active=1")}
    s |= {"tt:@" + (r[0] or "").lstrip("@").lower() for r in conn.execute("SELECT handle FROM tt_accounts WHERE active=1")}
    s |= {"ig:" + (r[0] or "").lower() for r in conn.execute("SELECT handle FROM ig_accounts WHERE active=1")}
    return s


# ───────────────────────── 입구별 줄 모으기(호출 0) ─────────────────────────
def _row(p, vid, title, url, views, published, channel, cid, author=None, tags=None, duration=None, thumb=None, thumb_local=None, src="", metric="views"):
    return {"id": vid, "title": title or "", "url": url, "views": views, "gain": views, "total": views, "metric": metric, "published": published,
            "channel": channel or "", "channel_id": cid, "author": author, "tags": tags or [], "duration": duration, "thumb": thumb,
            "thumb_local": thumb_local, "platform": p, "src": "similar", "from": src, "in_month": True, "own": False,
            "vertical": True if p != "youtube" else None}


def _yt_rows(conn, t0):
    rows = {}
    fs = sorted(glob.glob(str(MARKET / "today_youtube_*.json")))
    if fs:
        try:
            for x in (json.loads(Path(fs[-1]).read_text(encoding="utf-8")).get("items") or [])[:600]:
                if isinstance(x, dict) and x.get("id"):
                    rows[x["id"]] = _row("youtube", x["id"], x.get("title"), f"https://www.youtube.com/{'shorts/' if x.get('is_short') else 'watch?v='}{x['id']}",
                                         _int(x.get("views")), x.get("published"), x.get("channel"), x.get("channelId"), None, x.get("tags"), x.get("duration"),
                                         x.get("thumb"), None, "오늘 인기")
                    rows[x["id"]].update(likes=x.get("likes"), comments=x.get("comments"), ad_suspect=x.get("ad_suspect"))  # 광고 추정(12/16)
        except (OSError, ValueError):
            pass
    month = now().strftime("%Y-%m")
    for f in sorted(glob.glob(str(ROOT / "youtube_monthly" / "plain" / "data" / f"{month}_*.json"))):
        try:
            d = json.loads(Path(f).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for x in list(d.get("items") or []) + list(d.get("pool") or []):
            if isinstance(x, dict) and x.get("id") and x["id"] not in rows:
                rows[x["id"]] = _row("youtube", x["id"], x.get("title"), x.get("url") or f"https://www.youtube.com/watch?v={x['id']}", _int(x.get("views")),
                                     x.get("published"), x.get("channel"), x.get("channelId"), None, x.get("tags"), x.get("duration"), x.get("thumb"), None, "월별")
                rows[x["id"]].update(likes=x.get("likes"), comments=x.get("comments"), ad_suspect=x.get("ad_suspect"))
    tdb = ROOT / "data" / "trends.db"
    if tdb.exists():
        try:
            t = sqlite3.connect(f"file:{tdb}?mode=ro", uri=True, timeout=10)
            day = (now() - timedelta(days=3)).strftime("%Y-%m-%d")
            for kind, eid, title, url, extra in t.execute("""SELECT kind, external_id, title, url, extra FROM items WHERE platform='youtube' AND date>=?
                    AND kind IN ('shorts','video','week','candidate','shorts_cand') ORDER BY date DESC, rank""", (day,)):
                if not eid or eid in rows:
                    continue
                try:
                    e = json.loads(extra or "{}")
                except ValueError:
                    e = {}
                rows[eid] = _row("youtube", eid, title, url, _int(e.get("views")), e.get("published"), e.get("channel"), e.get("channelId") or e.get("channel_id"),
                                 None, e.get("tags"), e.get("duration"), e.get("thumb"), None, "대시보드 순위")
                rows[eid].update(likes=e.get("likes"), comments=e.get("comments"), ad_suspect=e.get("ad_suspect"))
            t.close()
        except sqlite3.Error:
            pass
    return rows


def _at_rows(conn, p, t0, rows):
    for vid, cid, ch, title, url, thumb, thl, pub, dur, views, likes, comments, tags, src in conn.execute(
            """SELECT video_id, channel_id, channel, title, url, thumb, thumb_local, published, duration_s, views, likes, comments, tags, src
               FROM at_videos WHERE platform=? AND published>=? AND COALESCE(own,0)=0""", (p, t0.strftime("%Y-%m-%dT%H:%M:%SZ"))):
        if vid in rows:
            continue
        try:
            tg = json.loads(tags or "[]")
        except ValueError:
            tg = []
        au = (cid or "").lstrip("@").lower() if p != "youtube" else None
        key = cid if p == "youtube" else ("tt:@" + au if p == "tiktok" else "ig:" + au)
        metric, v = "views", views
        if p == "instagram" and not views:
            metric, v = "likes_comments", (likes or 0) + (comments or 0) or None
        rows[vid] = _row(p, vid, title, url, v, pub, ch if p == "youtube" else "@" + au, key, au, tg, dur, thumb, thl,
                         {"double_check": "놓친 영상 보강", "popular": "인기 탭", "tag": "태그", "recall": "놓친 큰 영상", "reels": "릴스", "graph": "공식"}.get(src or "", "전체 기간"),
                         metric)


def _tt_dash(rows):
    tdb = ROOT / "data" / "trends.db"
    if not tdb.exists():
        return
    try:
        t = sqlite3.connect(f"file:{tdb}?mode=ro", uri=True, timeout=10)
        days = [r[0] for r in t.execute("SELECT DISTINCT date FROM items WHERE platform='tiktok' AND kind='video' ORDER BY date DESC LIMIT 2")]
        for eid, title, url, extra in t.execute(f"SELECT external_id, title, url, extra FROM items WHERE platform='tiktok' AND kind='video' AND date IN ({','.join('?' * len(days))})", days) if days else []:
            m = TT_URL.search(url or "")
            vid = (m.group(2) if m else str(eid or ""))
            if not vid or vid in rows:
                continue
            try:
                e = json.loads(extra or "{}")
            except ValueError:
                e = {}
            au = (e.get("author") or (m.group(1) if m else "")).lstrip("@").lower()
            pub = datetime.fromtimestamp(int(vid) >> 32, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if vid.isdigit() else None
            rows[vid] = _row("tiktok", vid, e.get("desc") or title, url, _int(e.get("views")), pub, "@" + au, "tt:@" + au, au, None, e.get("duration"),
                             e.get("cover"), None, "대시보드 TikTok")
        t.close()
    except (sqlite3.Error, ValueError):
        pass


def _feed_rows(conn, log):
    """추천 피드 파일(7일) → {platform: {id: row}} · 숫자는 맥 자료에서 채움 · TikTok 은 yt-dlp(하루 상한)"""
    out = {p: {} for p in PLATS}
    cut = (now() - timedelta(days=FEED_DAYS)).strftime("%Y-%m-%d")
    for f in sorted(MARKET.glob("feed_recs_*.json")):
        m = re.fullmatch(r"feed_recs_(\d{4}-\d{2}-\d{2})\.json", f.name)
        if not m or m.group(1) < cut:
            continue
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for x in (d.get("items") or [])[:300]:
            if not isinstance(x, dict) or x.get("platform") not in PLATS:
                continue
            p, url = x["platform"], str(x.get("url") or "")
            if not url.startswith("https://"):
                url = ""
            vid = str(x.get("id") or "")
            if p == "youtube":
                mm = YT_URL.search(url)
                vid = vid if re.fullmatch(r"[\w-]{11}", vid) else (mm.group(1) if mm else "")
            elif p == "tiktok":
                mm = TT_URL.search(url)
                vid = vid if re.fullmatch(r"\d{8,25}", vid) else (mm.group(2) if mm else "")
            else:
                mm = IG_URL.search(url)
                vid = vid if re.fullmatch(r"[A-Za-z0-9_-]{5,40}", vid) else (mm.group(1) if mm else "")
            if not vid:
                continue
            au = str(x.get("author") or "").strip().lstrip("@")
            au_l = au.lower() if p != "youtube" else au
            cid = x.get("channel_id") if p == "youtube" and re.fullmatch(r"UC[\w-]{22}", str(x.get("channel_id") or "")) else None
            key = cid if p == "youtube" else ("tt:@" + au_l if p == "tiktok" else "ig:" + au_l) if au_l else None
            pub = datetime.fromtimestamp(int(vid) >> 32, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if p == "tiktok" else None
            tags = [str(t) for t in (x.get("tags") or []) if isinstance(t, str)][:20]
            r = _row(p, vid, str(x.get("title") or "")[:300], url or None, _int(x.get("views")), pub, ("@" + au_l) if p != "youtube" and au_l else au,
                     key, au_l if p != "youtube" else None, tags, None, None, None, "추천 피드")
            if r["views"] is None and p == "instagram" and _int(x.get("likes")):
                r["metric"], r["gain"], r["total"] = "likes_comments", x["likes"], x["likes"]
            out[p][vid] = r
    # 숫자 채우기: 맥 자료 먼저
    for p in PLATS:
        need = [v for v, r in out[p].items() if r["gain"] is None]
        if not need:
            continue
        q = ",".join("?" * len(need))
        for vid, views, pub, cid in conn.execute(f"SELECT video_id, views, published, channel_id FROM at_videos WHERE platform=? AND video_id IN ({q})", [p] + need):
            r = out[p][vid]
            r["gain"] = r["total"] = r["views"] = views or None
            r["published"] = r["published"] or pub
            if p == "youtube" and cid and not r["channel_id"]:
                r["channel_id"] = cid
        if p == "youtube":
            for vid, views in conn.execute(f"""SELECT video_id, MAX(views) FROM vph_obs WHERE platform='youtube' AND video_id IN ({q}) GROUP BY video_id""", need):
                if out[p][vid]["gain"] is None and views:
                    out[p][vid]["gain"] = out[p][vid]["total"] = out[p][vid]["views"] = views
            for vid, pub, ch in conn.execute(f"SELECT video_id, published, channel FROM vph_vid WHERE platform='youtube' AND video_id IN ({q})", need):
                out[p][vid]["published"] = out[p][vid]["published"] or pub
                out[p][vid]["channel"] = out[p][vid]["channel"] or ch or ""
        for vid, day, views, pub, cid, ch, tags, dur, thumb in conn.execute(
                f"SELECT video_id, day, views, published, channel_id, channel, tags, duration, thumb FROM sim_fill WHERE platform=? AND video_id IN ({q})", [p] + need):
            r = out[p][vid]
            if r["gain"] is None and views:
                r["gain"] = r["total"] = r["views"] = views
            r["published"] = r["published"] or pub
            if cid and not r["channel_id"]:
                r["channel_id"] = cid
            r["channel"] = r["channel"] or ch or ""
            try:
                r["tags"] = list(dict.fromkeys(list(r.get("tags") or []) + json.loads(tags or "[]")))[:30]
            except ValueError:
                pass
            r["duration"] = r["duration"] or dur
            r["thumb"] = r["thumb"] or thumb
    return out


def fill_feed_tt(conn, log=print):
    """TikTok 칸(08:40 · 14:40)에서만: 추천 피드 TikTok 줄 중 문턱을 넘었는데 숫자 없는 것 → yt-dlp 숫자(하루 30 · 5~9초 쉼 · 막힘 2번이면 그날 TikTok 멈춤) → 표 sim_fill"""
    import blockflag
    import tt_reread
    ensure(conn)
    feed = _feed_rows(conn, log)
    day = now().strftime("%Y-%m-%d")
    used = conn.execute("SELECT COUNT(*) FROM sim_fill WHERE platform='tiktok' AND day=?", (day,)).fetchone()[0]
    tried = {r[0] for r in conn.execute("SELECT video_id FROM sim_fill WHERE platform='tiktok'")}
    ok = {r[0] for r in conn.execute("SELECT video_id FROM sim_seen WHERE platform='tiktok'")}  # 문턱(★2 · 🎯2)을 넘은 줄만 숫자를 채움(보고서 만들 때 기록)
    need = [r for r in feed["tiktok"].values() if r["gain"] is None and r["id"] not in tried and r["id"] in ok][:max(0, TT_FILL_DAY - used)]
    n = fails = 0
    for i, r in enumerate(need):
        if blockflag.stopped("tiktok"):
            break
        if i:
            time.sleep(random.uniform(*tt_reread.PAUSE))
        try:
            got = tt_reread.read_one(r["url"] or f"https://www.tiktok.com/@/video/{r['id']}")
        except Exception as e:  # noqa: BLE001
            msg = str(e)[:160]
            conn.execute("INSERT OR REPLACE INTO sim_fill VALUES ('tiktok',?,?,NULL)", (r["id"], day))
            if tt_reread.BLOCK_RE.search(msg) and not tt_reread.SKIP_RE.search(msg):
                fails += 1
                if fails >= 2:
                    blockflag.stop("tiktok", "추천 피드 숫자 " + msg[:100], log)
                    break
            continue
        conn.execute("INSERT OR REPLACE INTO sim_fill VALUES ('tiktok',?,?,?)", (r["id"], day, got.get("views")))
        n += 1 if got.get("views") is not None else 0
    conn.commit()
    if need:
        log(f"  · 추천 피드 TikTok 숫자 채움 {n}/{len(need)}")
    return n


YT_FILL_DAY = 30      # 추천 피드 YouTube 줄 videos.list 채우기 하루 상한(50개 1단위 → 하루 1단위)
STOP_TOTAL = 9000


def fill_feed_yt(conn, log=print):
    """YouTube 칸(08:45)에서만: 추천 피드 YouTube 줄 중 조회수 · 올린 날 · 채널이 없는 것 → videos.list(하루 30개 · 1단위 · 공용 합계 9,000 넘으면 안 함) → 표 sim_fill"""
    from yt import YT, pt_date
    ensure(conn)
    feed = _feed_rows(conn, log)
    day = now().strftime("%Y-%m-%d")
    used = conn.execute("SELECT COUNT(*) FROM sim_fill WHERE platform='youtube' AND day=?", (day,)).fetchone()[0]
    tried = {r[0] for r in conn.execute("SELECT video_id FROM sim_fill WHERE platform='youtube'")}
    need = [v for v, r in feed["youtube"].items() if v not in tried and (r["gain"] is None or not r["channel_id"] or not r["published"])]
    need = need[:max(0, YT_FILL_DAY - used)]
    if not need:
        return 0
    total = conn.execute("SELECT COALESCE(SUM(units),0) FROM quota WHERE pt_date=?", (pt_date(),)).fetchone()[0]
    if total >= STOP_TOTAL:
        log(f"  · 추천 피드 YouTube 채우기 쉼(공용 합계 {total}/{STOP_TOTAL})")
        return 0
    yt = YT(conn, bucket="simfeed")
    try:
        items = yt.get("videos", {"part": "snippet,statistics,contentDetails", "id": ",".join(need)}).get("items", [])
    except Exception as e:  # noqa: BLE001
        log(f"  · 추천 피드 YouTube 채우기 실패({type(e).__name__} · 기존 자료 그대로)")
        return 0
    got = set()
    for it in items:
        sn, st, cd = it.get("snippet", {}), it.get("statistics", {}), it.get("contentDetails", {})
        m = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", cd.get("duration") or "")
        dur = (int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 + int(m.group(3) or 0)) if m else None
        th = sn.get("thumbnails", {})
        conn.execute("INSERT OR REPLACE INTO sim_fill (platform, video_id, day, views, published, channel_id, channel, tags, duration, thumb) VALUES ('youtube',?,?,?,?,?,?,?,?,?)",
                     (it["id"], day, int(st["viewCount"]) if st.get("viewCount") else None, sn.get("publishedAt"), sn.get("channelId"),
                      (sn.get("channelTitle") or "")[:100], json.dumps((sn.get("tags") or [])[:20], ensure_ascii=False), dur,
                      (th.get("medium") or th.get("high") or th.get("default") or {}).get("url")))
        got.add(it["id"])
    for v in need:
        if v not in got:
            conn.execute("INSERT OR REPLACE INTO sim_fill (platform, video_id, day, views) VALUES ('youtube',?,?,NULL)", (v, day))  # 지워짐 · 비공개 → 다시 안 물음
    conn.commit()
    yt.write_log("(추천 피드 YouTube 채우기)")
    log(f"  · 추천 피드 YouTube 채움 {len(got)}/{len(need)}개(1단위)")
    return len(got)


EFFECT_CSV = ROOT / "인스타_알고리즘이식" / "효과.csv"   # 12/16 총괄 · 사용자 승인(알고리즘 이식 효과 · 맥에만 · git 밖)


def ig_effect(sc, log=print):
    """추천 피드 파일(7일)의 instagram 줄 취향 비율 → 효과.csv 한 줄(날짜,계정,읽은 수,★1 이상,★2 이상) · 같은 날 · 같은 계정은 갱신"""
    import csv
    rows = {}
    if EFFECT_CSV.exists():
        with EFFECT_CSV.open(encoding="utf-8") as fh:
            for r in csv.reader(fh):
                if len(r) >= 5 and re.fullmatch(r"\d{4}-\d{2}-\d{2}", r[0]):
                    rows[(r[0], r[1])] = r[:5]
    cut = (now() - timedelta(days=FEED_DAYS)).strftime("%Y-%m-%d")
    n_new = 0
    for f in sorted(MARKET.glob("feed_recs_*.json")):
        m = re.fullmatch(r"feed_recs_(\d{4}-\d{2}-\d{2})\.json", f.name)
        if not m or m.group(1) < cut:
            continue
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        ig = [x for x in (d.get("items") or []) if isinstance(x, dict) and x.get("platform") == "instagram"]
        if not ig:
            continue
        base = str(((d.get("account_used") or {}).get("instagram")) or "?")
        by = {}  # 줄에 account 가 있으면 그 계정 · 없으면 account_used.instagram(12/16 비서 2 · 이식 전 기준값이 덮이지 않게)
        for x in ig:
            a = str(x.get("account") or base).strip().lstrip("@").replace(",", " ")[:60] or "?"
            by.setdefault(a, []).append(x)
        for acct, xs in by.items():
            s1 = s2 = 0
            for x in xs:
                tags = [str(t) for t in (x.get("tags") or []) if isinstance(t, str)][:20]
                try:
                    _s, st, _h = sc.score("instagram", str(x.get("title") or ""), tags, str(x.get("author") or "").lstrip("@").lower() or None, None)
                except Exception:
                    st = 0
                s1 += 1 if (st or 0) >= 1 else 0
                s2 += 1 if (st or 0) >= 2 else 0
            rows[(m.group(1), acct)] = [m.group(1), acct, str(len(xs)), str(s1), str(s2)]
            n_new += 1
    if not n_new:
        return 0
    EFFECT_CSV.parent.mkdir(exist_ok=True)
    tmp = EFFECT_CSV.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["날짜", "계정", "읽은 수", "★1 이상", "★2 이상"])
        for k in sorted(rows):
            w.writerow(rows[k])
    tmp.replace(EFFECT_CSV)
    return n_new


# ───────────────────────── 만들기 ─────────────────────────
def build(conn, sc, lu, own_ids, wide=None, log=print):
    """→ {"rule", "data": {p: {"pool": [...]}}, "n": {...}} — recs 풀(숫자 있는 줄) · 2) 세기 · 추천 후보 출처 tracker_similar"""
    ensure(conn)
    t0 = now() - timedelta(days=DAYS)
    tracked = _tracked(conn)
    src_rows = {"youtube": _yt_rows(conn, t0), "tiktok": {}, "instagram": {}}
    for p in PLATS:
        _at_rows(conn, p, t0, src_rows[p])
    _tt_dash(src_rows["tiktok"])
    feed = _feed_rows(conn, log)
    for p in PLATS:
        for vid, r in feed[p].items():
            src_rows[p].setdefault(vid, r)
    res = {"rule": f"맥에 이미 있는 인기 영상 + 추천 피드 → 취향 ★{MIN_STAR}↑ 또는 🎯{MIN_LV}↑ 만 · 30일 안 · 추적 계정 · 우리 팀 빼고 · 새 호출 0(TikTok 피드 숫자만 yt-dlp)",
           "data": {}, "n": {}}
    day = now().strftime("%Y-%m-%d")
    try:  # 광고 추정 영상은 처음부터 빼기(12/16 · adflag.py) — 풀 · 시험 후보 세기(sim_seen) 둘 다
        import adflag
        ads = adflag.applied(conn)
        for p, vid in ads:
            conn.execute("DELETE FROM sim_seen WHERE platform=? AND video_id=?", (p, vid))
    except Exception:
        adflag, ads = None, set()
    for p in PLATS:
        pool, nonum, seen_n = [], [], 0
        for vid, r in src_rows[p].items():
            if adflag and adflag.flagged(p, {**r, "id": vid}, ads):
                adflag.note("similar", 1)
                continue
            d = _pub(r.get("published"))
            if d and d < t0:
                continue
            if not d and r["from"] != "추천 피드":
                continue
            key = r.get("channel_id")
            if (key and (key in tracked or str(key).lower() in own_ids)) or (r.get("author") and ("tt:@" + r["author"] in own_ids or "ig:" + r["author"] in own_ids)):
                continue
            au = r.get("author") if p != "youtube" else None
            try:
                r["taste"], r["stars"], r["taste_hit"] = sc.score(p, r["title"], r.get("tags"), ("@" + au) if p == "tiktok" and au else au, r.get("duration"))
            except Exception:
                continue
            lu(r, p, r["title"], False, r.get("tags"))
            if (r.get("stars") or 0) < MIN_STAR and (r.get("like_us_lv") or 0) < MIN_LV:
                continue
            r["similar"] = True
            r["similar_why"] = why_ko(list(r.get("like_us_why") or []) + list(r.get("taste_hit") or []))
            acct = key or (("tt:@" if p == "tiktok" else "ig:") + au if au else "") or ("name:" + (r.get("channel") or ""))
            conn.execute("""INSERT INTO sim_seen VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(platform, video_id) DO UPDATE SET
                            account=CASE WHEN excluded.account NOT LIKE 'name:%' THEN excluded.account ELSE sim_seen.account END,
                            stars=excluded.stars, lv=excluded.lv, views=COALESCE(excluded.views, sim_seen.views)""",
                         (p, acct, vid, day, r.get("stars") or 0, r.get("like_us_lv") or 0, r.get("gain"), r["from"], r["title"][:200], r.get("url")))
            seen_n += 1
            if r.get("gain"):
                pool.append(r)
            else:
                nonum.append({"id": vid, "channel_id": r.get("channel_id"), "author": r.get("author"), "stars": r.get("stars"), "like_us_lv": r.get("like_us_lv")})
        pool.sort(key=lambda r: -((r.get("stars") or 0) + (r.get("like_us_lv") or 0)) * 1e12 - (r.get("gain") or 0))
        res["data"][p] = {"pool": [{k: v for k, v in r.items() if k != "tags"} for r in pool[:POOL_MAX]], "nonum": nonum}  # nonum = 숫자 없는 피드 줄(순위 X · 후보 세기 ★ 재료만)
        res["n"][p] = {"pool": min(len(pool), POOL_MAX), "seen_today": seen_n, "feed": len(feed[p])}
    conn.commit()
    try:  # 인스타 알고리즘 이식 효과(12/16 · 인스타_알고리즘이식/효과.csv)
        ig_effect(sc, log)
    except Exception as e:  # noqa: BLE001
        log(f"  · 인스타 효과 기록 실패({type(e).__name__})")
    try:
        res["n"]["trial_items"] = write_trial_source(conn, tracked)
    except Exception as e:  # noqa: BLE001
        log(f"  · 비슷한 추천 → 시험 후보 파일 실패({type(e).__name__})")
    return res


def write_trial_source(conn, tracked):
    """30일 안 같은 계정에서 문턱 넘은 서로 다른 영상 2개↑ → market_ext/candidates/tracker_similar_날짜.json(기존 7일 시험이 고름)"""
    import suggest
    cut = (now() - timedelta(days=DAYS)).strftime("%Y-%m-%d")
    conn.execute("DELETE FROM sim_seen WHERE day < ?", ((now() - timedelta(days=DAYS * 2)).strftime("%Y-%m-%d"),))
    rows = conn.execute("""SELECT platform, account, COUNT(DISTINCT video_id), MAX(views), AVG(stars), SUM(lv>=2), GROUP_CONCAT(url, ' ')
                           FROM sim_seen WHERE day>=? AND account NOT LIKE 'name:%' AND account<>'' GROUP BY platform, account""", (cut,)).fetchall()
    items = []
    for p, acct, n, mx, st, lv2, urls in sorted(rows, key=lambda r: (-r[2], -(r[3] or 0))):
        if n < TRIAL_MIN or acct in tracked:
            continue
        key = acct if p == "youtube" else acct.split(":", 1)[-1].lstrip("@")
        if not suggest.valid_key(p, key):
            continue
        u = next((x for x in (urls or "").split() if suggest.OK_HOST.fullmatch(x)), None)
        items.append({"platform": p, "id": key, "handle": None if p == "youtube" else "@" + key, "name": key if p == "youtube" else "@" + key,
                      "url": suggest.canon_url(p, key),
                      "reason": f"우리 취향 비슷한 영상 {n}개(30일) · ★ 평균 {st or 0:.1f}" + (f" · 🎯2 {lv2}개" if lv2 else ""),
                      "evidence": [{"type": "similar", "from": "비슷한 추천", "count": n, "video_url": u, "views": mx or None}],
                      "field": True, "kids": False})
        if len(items) >= 120:
            break
    suggest.write_source("tracker_similar", items)
    return len(items)
