"""시간당 조회수(뜨는 속도 v2) — 계정 추적 몫 (2026-12-08 밤 · 사용자 지시 · 총괄 승인)

규칙(design_공통기준.md '뜨는 속도 · 시간당 조회수가 으뜸 지표 (v2)'):
- 지금 시간당 vph = (가장 최근 조회수 − 그 전 기록) ÷ 두 기록 사이 시간 · 3시간 이상 · 72시간 이하일 때만 · 줄어든 값은 버림
- 평균 시간당 vph_avg = 누적 ÷ 올린 뒤 시간(최소 1시간) · 올린 시각이 없으면 None
- 같은 나이 대비 age_x = 그 영상 시간당(지금 → 없으면 평균) ÷ 같은 플랫폼 · 같은 나이 칸 가운데값 · 조회수 1,000 미만은 빼요
- TikTok 올린 시각 = 영상 번호 >> 32 · IG 는 재생수가 없으면 좋아요+댓글(metric 'lc')

기록: tracker.db `vph_obs`(읽을 때마다 한 줄 · 분까지 시각). TikTok · IG · YouTube 추적 채널은 기존 하루 표(tt_video_daily ·
ig_media_daily · video_daily)에 트리거를 걸어 같은 날 두 번 읽어도 따로 남겨요(수집 코드는 그대로).
YouTube '시간당 레이더': 7일 안 후보 영상(대시보드 순위 · 쇼츠 후보 · 추적 채널 새 영상 · 월별 이번 달 · 차트 · 음악 vids ·
키워드 vph.json 의 youtube 키 · 최대 5,000)을 하루 3번(08:40 · 14:40 · 20:40 KST · 놓치면 다음 30분 사본 회차에) videos.list 로 다시 읽어요.
≤300단위/일 · quota 표 오늘 합계 9,000 넘으면 멈춤 · search.list 0 · 전체 기간 되짚기보다 먼저(같은 수집 작업 안에서 앞에).
"""
import json
import re
import sqlite3
import statistics
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DB = HERE / "data" / "tracker.db"
OUT = HERE / "data" / "vph_export.json"
LOG = HERE / "logs" / "vph.log"
KST = timezone(timedelta(hours=9))

MIN_GAP_H, MAX_GAP_H = 3, 72
MIN_VIEWS = 1000
MIN_LC = 100                 # IG 좋아요+댓글로 셀 때 소음 기준
SLOTS = ("08:40", "14:40", "20:40")
RADAR_DAYS = 7
RADAR_MAX = 5000
RADAR_DAILY_UNITS = 300
FAST_KEEP = 50_000           # 7일 넘어도 마지막 두 번 사이 시간당 이만큼 넘으면 계속 읽기(12/16 총괄 · 사용자 '속도가 죽을 때까지')
STOP_TOTAL = 9000
AGE_BINS = ((24, "0-24h"), (72, "1-3d"), (168, "3-7d"), (720, "7-30d"), (10 ** 9, "30d+"))


def log(msg):
    LOG.parent.mkdir(exist_ok=True)
    line = f"{datetime.now(KST).strftime('%Y-%m-%d %H:%M')} · {msg}"
    print(line)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def ensure(conn):
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS vph_obs (platform TEXT, video_id TEXT, at TEXT, views INTEGER, likes INTEGER, comments INTEGER,
        PRIMARY KEY (platform, video_id, at));
    CREATE TABLE IF NOT EXISTS vph_vid (platform TEXT, video_id TEXT, published TEXT, title TEXT, channel TEXT, src TEXT, last_read TEXT,
        PRIMARY KEY (platform, video_id));
    CREATE TABLE IF NOT EXISTS vph_meta (k TEXT PRIMARY KEY, v TEXT);
    CREATE TRIGGER IF NOT EXISTS vph_tt AFTER INSERT ON tt_video_daily WHEN NEW.at IS NOT NULL BEGIN
        INSERT OR IGNORE INTO vph_obs VALUES ('tiktok', NEW.video_id, NEW.at, NEW.views, NEW.likes, NEW.comments); END;
    CREATE TRIGGER IF NOT EXISTS vph_ig AFTER INSERT ON ig_media_daily WHEN NEW.at IS NOT NULL BEGIN
        INSERT OR IGNORE INTO vph_obs VALUES ('instagram', NEW.media_id, NEW.at, NEW.views, NEW.likes, NEW.comments); END;
    CREATE TRIGGER IF NOT EXISTS vph_yt AFTER INSERT ON video_daily WHEN NEW.at IS NOT NULL BEGIN
        INSERT OR IGNORE INTO vph_obs VALUES ('youtube', NEW.video_id, NEW.at, NEW.views, NEW.likes, NEW.comments); END;
    """)
    if not _meta(conn, "backfill"):  # 처음 한 번: 이미 있는 하루 기록(하루 한 점)을 넘겨받음
        conn.execute("INSERT OR IGNORE INTO vph_obs SELECT 'tiktok', video_id, at, views, likes, comments FROM tt_video_daily WHERE at IS NOT NULL")
        conn.execute("INSERT OR IGNORE INTO vph_obs SELECT 'instagram', media_id, at, views, likes, comments FROM ig_media_daily WHERE at IS NOT NULL")
        conn.execute("INSERT OR IGNORE INTO vph_obs SELECT 'youtube', video_id, at, views, likes, comments FROM video_daily WHERE at IS NOT NULL")
        _meta(conn, "backfill", datetime.now(KST).isoformat(timespec="seconds"))
    conn.commit()


def _meta(conn, k, v=None):
    if v is None:
        r = conn.execute("SELECT v FROM vph_meta WHERE k=?", (k,)).fetchone()
        return r[0] if r else None
    conn.execute("INSERT OR REPLACE INTO vph_meta VALUES (?,?)", (k, str(v)))
    conn.commit()


def _dt(s):
    if not s:
        return None
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=KST)
    except ValueError:
        return None


def tt_published(video_id):
    try:
        ts = int(video_id) >> 32
    except (TypeError, ValueError):
        return None
    return datetime.fromtimestamp(ts, timezone.utc) if 1.4e9 < ts < 4.1e9 else None


# ------------------------------------------------------------------ YouTube 시간당 레이더
def _due_slot(conn, now=None):
    """지금 돌 차례인 칸(가장 최근에 지난 칸 · 아직 안 돈 것) → 'YYYY-MM-DD HH:MM' 또는 None"""
    now = now or datetime.now(KST)
    past = []
    for d in (now - timedelta(days=1), now):
        for s in SLOTS:
            h, m = map(int, s.split(":"))
            t = d.replace(hour=h, minute=m, second=0, microsecond=0)
            if t <= now:
                past.append(t)
    if not past:
        return None
    last = max(past).strftime("%Y-%m-%d %H:%M")
    return None if _meta(conn, "radar_slot") == last else last


def _ids_in(text):
    return set(re.findall(r"(?:watch\?v=|youtu\.be/|/shorts/|\"id\":\s*\")([\w-]{11})(?=[\"&?/#\s]|$)", text))


PIN_MAX = 1500  # 나이와 상관없이 늘 따라가는 화면 목록 영상(12/14 총괄 · 숫자 신뢰 · 50개에 1단위 → 한 칸 ≤30단위)


def pinned():
    """화면 TOP · 추천 영상(나이 상관없이 '지금 시간당'을 보여야 하는 것) → [YouTube id] · 앞일수록 먼저
    ① 계정 추적 추천(recs.youtube) ② 이번 달 TOP(monthly · YouTube) ③ 채널별 추천 영상(channels[].recs) ④ 키워드 이번 달 목록(month_youtube_YYYY-MM.json)
    ⑤ 전체 기간 TOP YouTube 위 300(alltime_export.json)"""
    out = []
    try:
        r = json.loads((HERE / "web" / "report.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        r = {}
    month = datetime.now(KST).strftime("%Y-%m")
    out += [str(v.get("id") or "") for v in ((r.get("recs") or {}).get("youtube") or []) if isinstance(v, dict)]
    out += [str(v.get("id") or "") for v in ((((r.get("monthly") or {}).get("data") or {}).get("youtube") or {}).get(month) or []) if isinstance(v, dict)]
    for c in r.get("channels") or []:
        if (c.get("platform") or "youtube") == "youtube":
            out += [str(v.get("id") or "") for v in (c.get("recs") or []) if isinstance(v, dict)]
    try:
        m = json.loads((ROOT / "data" / "market" / f"month_youtube_{month}.json").read_text(encoding="utf-8"))
        out += list((m.get("videos") or {}).keys())
    except (OSError, ValueError, AttributeError):
        pass
    try:  # ⑤ 전체 기간 TOP YouTube 위 300(12/14 · 발전 순환 · 누적 순위에도 '지금 시간당'을 · 한 칸 +6단위)
        a = json.loads((HERE / "data" / "alltime_export.json").read_text(encoding="utf-8"))
        its = sorted((((a.get("platforms") or {}).get("youtube") or {}).get("items") or []), key=lambda x: -(x.get("views") or 0))
        out += [str(x.get("id") or "") for x in its[:300] if isinstance(x, dict)]
    except (OSError, ValueError, AttributeError):
        pass
    seen, res = set(), []
    for i in out:
        if re.fullmatch(r"[\w-]{11}", i) and i not in seen:
            seen.add(i)
            res.append(i)
    return res[:PIN_MAX]


def candidates(conn):
    """7일 안 후보 영상 id + 화면 TOP · 추천(나이 상관없이 · pinned) → {id: 출처} (겹치면 하나 · 최대 RADAR_MAX · 앞 출처일수록 먼저)"""
    cut = (datetime.now(timezone.utc) - timedelta(days=RADAR_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = {}

    def add(ids, src):
        for i in ids:
            if len(out) >= RADAR_MAX:
                return
            if i and re.fullmatch(r"[\w-]{11}", i) and i not in out:
                out[i] = src
    # 1) 이미 레이더로 본 것 중 아직 7일 안(계속 따라감)
    add([r[0] for r in conn.execute("SELECT video_id FROM vph_vid WHERE platform='youtube' AND published>=?", (cut,))], "radar")
    fast = still_fast(conn, cut)
    add(sorted(fast), "fast")  # 7일 넘었어도 아직 빠른 것(속도가 떨어지면 저절로 빠짐)
    pins = pinned()
    add(pins, "top")
    # 2) 추적 채널 새 영상
    add([r[0] for r in conn.execute("SELECT video_id FROM videos WHERE published>=? AND COALESCE(live,0)=0", (cut,))], "tracked")
    # 3) 대시보드 순위(trends.db · 최근 7일 기록 · 쇼츠 · 인기 · 주간 · 쇼츠 후보)
    tdb = ROOT / "data" / "trends.db"
    if tdb.exists():
        try:
            t = sqlite3.connect(f"file:{tdb}?mode=ro", uri=True, timeout=10)
            day = (datetime.now(KST) - timedelta(days=RADAR_DAYS)).strftime("%Y-%m-%d")
            add([r[0] for r in t.execute("SELECT DISTINCT external_id FROM items WHERE platform='youtube' AND date>=? "
                                         "AND kind IN ('shorts','video','week','candidate','shorts_cand')", (day,))], "dashboard")
            t.close()
        except sqlite3.Error:
            pass
    # 4) 월별 이번 달 · 5) data/market(차트 인기 급상승 · 바깥 순위 · 키워드 vph.json) · 6) 음악 vids — 7일 안에 바뀐 파일만
    fresh = datetime.now().timestamp() - RADAR_DAYS * 86400
    month = datetime.now(KST).strftime("%Y-%m")
    files = [(f, "monthly") for f in (ROOT / "youtube_monthly" / "plain" / "data").glob(f"{month}_*.json")]
    files += [(f, "market") for f in (ROOT / "data" / "market").glob("*.json") if re.search(r"youtube|yt|chart|vph|vosscore|buzz", f.name, re.I)]
    files += [(ROOT / "music_taste" / "out" / "recs.json", "music")]
    for f, src in files:
        try:
            if not f.is_file() or f.stat().st_mtime < fresh or f.stat().st_size > 30 * 1024 * 1024:
                continue
            txt = f.read_text(encoding="utf-8")
        except OSError:
            continue
        ids = _ids_in(txt)
        if f.name == "vph.json":  # 키워드 쪽: {"youtube:<id>": …} 키
            ids |= set(re.findall(r"\"youtube:([\w-]{11})\"", txt))
        add(sorted(ids), src)
    # 이미 7일 넘은 걸 아는 것은 빼기
    old = {r[0] for r in conn.execute("SELECT video_id FROM vph_vid WHERE platform='youtube' AND published<?", (cut,))}
    pin = set(pins) | fast
    try:  # 광고 추정 영상은 레이더 다시 읽기에서 빼고 그 몫을 다른 영상에(12/16 · adflag.py)
        import adflag
        ads = {i for p, i in adflag.applied(conn) if p == "youtube"}
    except Exception:  # noqa: BLE001
        ads = set()
    return {k: v for k, v in out.items() if (k not in old or k in pin) and k not in ads}


def still_fast(conn, cut):
    """7일 넘은 YouTube 영상 중 마지막 두 번 읽은 사이 시간당 조회수 ≥ FAST_KEEP → {id} (최근 2일 안에 읽은 것만 · 호출 0)"""
    since = (datetime.now(KST) - timedelta(days=2)).isoformat(timespec="seconds")
    rows = conn.execute("""SELECT o.video_id, o.at, o.views FROM vph_obs o JOIN vph_vid v ON v.platform='youtube' AND v.video_id=o.video_id
        WHERE o.platform='youtube' AND v.published<? AND v.last_read>=? AND o.views IS NOT NULL ORDER BY o.video_id, o.at DESC""", (cut, since)).fetchall()
    newest, done, out = {}, set(), set()
    for vid, at, v in rows:  # 가장 최근 읽기와, 그보다 1시간 넘게 앞선 가장 가까운 읽기 사이
        t = _dt(at)
        if not t or vid in done:
            continue
        if vid not in newest:
            newest[vid] = (t, v)
            continue
        t1, v1 = newest[vid]
        h = (t1 - t).total_seconds() / 3600
        if h >= 1:
            done.add(vid)
            if (v1 - v) / h >= FAST_KEEP:
                out.add(vid)
    return out


def _units_today(conn):
    from yt import pt_date
    day = pt_date()
    total = conn.execute("SELECT COALESCE(SUM(units),0) FROM quota WHERE pt_date=?", (day,)).fetchone()[0]
    mine = conn.execute("SELECT COALESCE(SUM(units),0) FROM quota WHERE pt_date=? AND method LIKE 'vph:%'", (day,)).fetchone()[0]
    return total, mine


def radar(conn=None, force=False):
    """돌 차례면 후보를 videos.list 로 다시 읽어 vph_obs 에 한 줄씩 → 읽은 수"""
    from yt import YT, scrub
    own = conn is None
    conn = conn or sqlite3.connect(DB, timeout=60)
    try:
        ensure(conn)
        slot = _due_slot(conn)
        if not slot and not force:
            return 0
        cands = candidates(conn)
        yt = YT(conn, bucket="vph")
        ids = list(cands)
        n = 0
        now = datetime.now(KST).isoformat(timespec="seconds")
        stopped = None
        for i in range(0, len(ids), 50):
            total, mine = _units_today(conn)
            if total >= STOP_TOTAL or mine >= RADAR_DAILY_UNITS:
                stopped = f"몫 다 씀(레이더 {mine}/{RADAR_DAILY_UNITS} · 전체 {total}/{STOP_TOTAL})"
                break
            try:
                data = yt.get("videos", {"part": "snippet,statistics", "id": ",".join(ids[i:i + 50]), "maxResults": "50"})
            except Exception as e:  # noqa: BLE001
                stopped = scrub(e)[:120]
                break
            for it in data.get("items", []):
                sn, st = it.get("snippet", {}), it.get("statistics", {})
                v = st.get("viewCount")
                conn.execute("INSERT OR IGNORE INTO vph_obs VALUES ('youtube',?,?,?,?,?)",
                             (it["id"], now, int(v) if v else None, int(st["likeCount"]) if st.get("likeCount") else None,
                              int(st["commentCount"]) if st.get("commentCount") else None))
                conn.execute("""INSERT INTO vph_vid VALUES ('youtube',?,?,?,?,?,?) ON CONFLICT(platform, video_id) DO UPDATE SET
                                title=excluded.title, last_read=excluded.last_read, published=excluded.published""",
                             (it["id"], sn.get("publishedAt"), (sn.get("title") or "")[:200], (sn.get("channelTitle") or "")[:100],
                              cands.get(it["id"]), now))
                n += 1
            conn.commit()
        if slot:
            _meta(conn, "radar_slot", slot)
        yt.write_log("(시간당 레이더)")
        log(f"YouTube 레이더({slot or '손으로'}): 후보 {len(ids)} · 읽음 {n}" + (f" · 멈춤: {stopped}" if stopped else ""))
        return n
    finally:
        if own:
            conn.close()


# ------------------------------------------------------------------ 계산
def _published_map(conn, plat):
    out = {}
    if plat == "youtube":
        for vid, pub in conn.execute("SELECT video_id, published FROM videos"):
            out[vid] = pub
        for vid, pub in conn.execute("SELECT video_id, published FROM vph_vid WHERE platform='youtube'"):
            out.setdefault(vid, pub)
    elif plat == "instagram":
        for vid, pub in conn.execute("SELECT media_id, published FROM ig_media"):
            out[vid] = pub
    try:
        for vid, pub in conn.execute("SELECT video_id, published FROM at_videos WHERE platform=?", (plat,)):
            out.setdefault(vid, pub)
    except sqlite3.Error:
        pass
    return out


def compute(conn):
    """플랫폼마다 {영상 id: {vph, vph_avg, age_x, vph_at, metric, views, published}} (기록이 있는 영상만)"""
    ensure(conn)
    now = datetime.now(timezone.utc)
    res = {}
    for plat in ("youtube", "tiktok", "instagram"):
        pubs = _published_map(conn, plat)
        obs = {}
        for vid, at, v, lk, cm in conn.execute("SELECT video_id, at, views, likes, comments FROM vph_obs WHERE platform=? ORDER BY video_id, at", (plat,)):
            obs.setdefault(vid, []).append((at, v, lk, cm))
        rows = {}
        for vid, pts in obs.items():
            use_lc = plat == "instagram" and all(p[1] is None for p in pts)  # IG 재생수가 없으면 좋아요+댓글
            series = []
            for at, v, lk, cm in pts:
                val = ((lk or 0) + (cm or 0)) if use_lc else v
                t = _dt(at)
                if val is not None and t:
                    series.append((t, val))
            if not series:
                continue
            t1, v1 = series[-1]
            vph = vph_h = None
            for t0, v0 in reversed(series[:-1]):
                gap = (t1 - t0).total_seconds() / 3600
                if gap < MIN_GAP_H:
                    continue
                if gap <= MAX_GAP_H and v1 >= v0:
                    vph, vph_h = round((v1 - v0) / gap), round(gap, 1)  # vph_h = 최근 몇 시간 사이 값인지(평균 vph_avg 와 구분)
                break
            pub = tt_published(vid) if plat == "tiktok" else _dt(pubs.get(vid))
            vph_avg = round(v1 / max(1.0, (t1 - pub).total_seconds() / 3600)) if pub else None
            age_h = (now - pub).total_seconds() / 3600 if pub else None
            rows[vid] = {"vph": vph, "vph_h": vph_h, "vph_avg": vph_avg, "vph_at": t1.astimezone(KST).isoformat(timespec="minutes"),
                         "metric": "lc" if use_lc else "views", "views": v1, "age_h": age_h,
                         "published": pub.strftime("%Y-%m-%dT%H:%M:%SZ") if pub else None}
        # 같은 나이 칸 가운데값(소음 빼고 · 지금 시간당 → 없으면 평균)
        bins = {}
        for r in rows.values():
            base = r["vph"] if r["vph"] is not None else r["vph_avg"]
            floor = MIN_LC if r["metric"] == "lc" else MIN_VIEWS
            if base is None or r["age_h"] is None or (r["views"] or 0) < floor:
                continue
            b = next(name for lim, name in AGE_BINS if r["age_h"] < lim)
            bins.setdefault((b, r["metric"]), []).append(base)
        med = {k: statistics.median(v) for k, v in bins.items() if len(v) >= 5}
        for r in rows.values():
            base = r["vph"] if r["vph"] is not None else r["vph_avg"]
            floor = MIN_LC if r["metric"] == "lc" else MIN_VIEWS
            r["age_x"] = None
            if base is not None and r["age_h"] is not None and (r["views"] or 0) >= floor:
                b = next(name for lim, name in AGE_BINS if r["age_h"] < lim)
                m = med.get((b, r["metric"]))
                if m and m > 0:
                    r["age_x"] = round(base / m, 1)
            r.pop("age_h", None)
        res[plat] = rows
    return res


FIELDS = ("vph", "vph_h", "vph_avg", "age_x", "vph_at")


def attach(report, conn):
    """화면 자료(report.json)의 영상 줄마다 vph · vph_avg · age_x · vph_at (+ vph_metric 'lc' 일 때) → 붙은 몫 통계"""
    allv = compute(conn)
    seen = {"rows": 0, "vph": 0, "avg_only": 0}

    def put(row, plat):
        if not isinstance(row, dict):
            return
        vid = str(row.get("id") or row.get("video_id") or "")
        r = allv.get(plat, {}).get(vid)
        seen["rows"] += 1
        if not r:
            return
        for k in FIELDS:
            row[k] = r[k]
        if r["metric"] == "lc":
            row["vph_metric"] = "lc"
        if r["vph"] is not None:
            seen["vph"] += 1
        elif r["vph_avg"] is not None:
            seen["avg_only"] += 1
    for c in report.get("channels") or []:
        p = c.get("platform") or "youtube"
        for k in ("videos", "hits", "recent", "recs"):
            for v in c.get(k) or []:
                put(v, p)
    for key in ("monthly", "wide"):
        for p, months in (((report.get(key) or {}).get("data")) or {}).items():
            for items in (months or {}).values():
                for v in items or []:
                    put(v, p)
    for p, items in (report.get("recs") or {}).items():
        for v in items or []:
            put(v, p)
    return seen


def export(conn):
    """보기 사본용 묶음(키워드 vph.py 가 읽음): {at, rule, youtube|tiktok|instagram: {id: {published, vph, vph_avg, age_x, vph_at, views}}}
    — 너무 크지 않게: 7일 안 영상 + 지금 시간당이 있는 영상만"""
    allv = compute(conn)
    cut = (datetime.now(timezone.utc) - timedelta(days=RADAR_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = {"at": datetime.now(KST).isoformat(timespec="seconds"),
           "rule": "design_공통기준.md 뜨는 속도 v2 · vph = 두 기록 차이 ÷ 시간(3~72시간) · vph_avg = 누적 ÷ 올린 뒤 시간 · age_x = 같은 나이 칸 가운데값 대비 · IG metric lc = 좋아요+댓글"}
    try:  # 광고 추정 영상은 레이더 · 순위 자료에서 빼기(12/16 · adflag.py · 원자료 vph_obs 는 그대로)
        import adflag
        ads = adflag.applied(conn)
    except Exception:  # noqa: BLE001
        adflag, ads = None, set()
    n_ad = 0
    for plat, rows in allv.items():
        out[plat] = {vid: {k: r[k] for k in ("published", "vph", "vph_h", "vph_avg", "age_x", "vph_at", "views", "metric")}
                     for vid, r in rows.items() if (r["vph"] is not None or (r["published"] or "") >= cut) and (plat, vid) not in ads}
        n_ad += sum(1 for vid, r in rows.items() if (r["vph"] is not None or (r["published"] or "") >= cut) and (plat, vid) in ads)
    out["ad_dropped"] = n_ad
    if adflag:
        adflag.note("vph", n_ad)
    tmp = OUT.with_suffix(".tmp")
    tmp.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    tmp.replace(OUT)
    return {p: len(out[p]) for p in allv}


if __name__ == "__main__":
    import sys
    c = sqlite3.connect(DB, timeout=60)
    ensure(c)
    if "--radar" in sys.argv:
        radar(c, force="--force" in sys.argv)
    print(export(c))
