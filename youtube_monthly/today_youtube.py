#!/usr/bin/env python3
"""YouTube '오늘'(최근 24시간 업로드) 모으기 · 2026-12-15 · 총괄 지시(사용자 승인).

한 회차:
 ① 후보 모으기(무료): 최근 석 달 월별 목록에 나온 채널(약 1,000곳)의 공개 RSS 에서 24시간 안 영상 · 바깥 순위(data/market)
    중 24시간 안 영상 · 직전 회차 '오늘' 영상
 ② 검색 몇 번(1번 100단위): 최근 24시간 · 쇼츠 길이(4분 미만) · 조회수순 · 나라
 ③ videos.list 로 모두 조회수 읽기(50개당 1단위)
 ④ 시간당 = 조회수 ÷ 올린 뒤 시간 · 직전 읽기 대비 시간당 증가 → 루트 market_ext/today_youtube_날짜_시각.json
    (키워드 업로더가 data/market 으로 올림 · 형식은 루트 자료형식_data_market.md)
사용량: 월별 전용 키 · 하루(태평양시 날짜) ≤ DAY_MAX · 한 회차 ≤ RUN_MAX. 넘으면 검색부터 줄이고 멈춤.
기록: history/today.log · history/today_state.json(영상별 읽은 값) · history/today_quota.json
쓰기: python3 today_youtube.py [--test]  (--test = 검색 갈래를 모두 돌려 갈래별로 몇 개를 새로 잡는지 출력)
"""
import glob
import json
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import server as S  # noqa: E402

ROOT = HERE.parent
EXT = ROOT / "market_ext"
MARKET = ROOT / "data" / "market"
HIST = HERE / "history"
STATE = HIST / "today_state.json"
QUOTA = HIST / "today_quota.json"
LOG = HIST / "today.log"
KST = timezone(timedelta(hours=9))
DAY_MAX = 2400     # 하루 몫(빌드 7,000 + 이것 + 맥 설명 · 합계 10,000 안)
RUN_MAX = 650      # 한 회차 몫
WINDOW_H = 24
OUT_N = 300
KEEP_DAYS = 3
# 12/16 총괄 일감(사용자 승인): '최근 24시간 동안 가장 많이 오른 영상' · 올린 지 7일 안 · 속도가 죽을 때까지 다시 읽기
LIVE_D = 7          # 올린 지 이 날수 안이면 후보
LIVE_VPH = 50000    # 최근 시간당 이 이상이면 다음 회차에도 다시 읽음(24시간 지나도)
LIVE_MAX = 1500     # 다시 읽는 영상 상한(조회수 읽기 50개당 1단위 · 회당 30단위 안쪽)
TRACKER_DB = ROOT / "account_tracker" / "data" / "tracker.db"
# 검색 갈래(이름, 나라 · ALL = 지정 없음, 추가 조건). 첫 시험(--test) 결과로 고름.
# 12/15 첫 시험(위 100 중 '이 갈래만 찾은 수'): 검색어 17 · 인도 7 · 미국 3 · 전체 3 · 브라질 3 · 날짜순 0 → 아래 넷(회차당 약 430단위)
SEARCHES = [
    ("전체·쇼츠·검색어", "ALL", {"q": "shorts|funny|animation|story|motivation|prank|satisfying"}),
    ("전체·쇼츠·검색어2", "ALL", {"q": "cat|dog|baby|kids|roblox|minecraft|anime|game|challenge"}),
    # 12/15 총괄 승인 시험: 인도·쇼츠·조회수("IN", {}) 대신 한국·일본 검색어(같은 100단위). 효과 없으면 되돌림
    ("한국·일본·쇼츠·검색어", "ALL", {"q": "쇼츠|웃긴|애니|게임|로블록스|ショート|面白い|アニメ|ゲーム|猫"}),
    ("미국·쇼츠·조회수", "US", {}),
]
TEST_SEARCHES = SEARCHES + [
    ("전체·쇼츠·조회수", "ALL", {}),
    ("브라질·쇼츠·조회수", "BR", {}),
]


def log(msg):
    line = f"{datetime.now(KST):%F %T} {msg}"
    print(line)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def jl(p, d):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return d


def quota():
    q = jl(QUOTA, {})
    return q.get("used", 0) if q.get("day") == S.quota_day() else 0


def spend(n):
    QUOTA.write_text(json.dumps({"day": S.quota_day(), "used": quota() + n}), encoding="utf-8")


def channels():
    """최근 석 달 월별 목록(맥 평문 사본)에 나온 채널 + 기준 채널."""
    now = datetime.now(KST)
    months = {(now.replace(day=1) - timedelta(days=31 * i)).strftime("%Y-%m") for i in range(3)}
    out = {}
    for f in glob.glob(str(HERE / "plain" / "archive" / "*.json")):
        if os.path.basename(f)[:7] not in months:
            continue
        for it in jl(f, {}).get("items", []):
            c = it.get("channelId")
            if c:
                out[c] = out.get(c, 0) + 1
    for c in S.ref_channels():
        out.setdefault(c["id"], 1)
    return sorted(out, key=lambda c: -out[c])


RSS_WORKERS = 3     # 동시 연결 ≤3(12/15 총괄 · 짧은 연결을 많이 만들면 인터넷이 끊긴 일이 있었음)
RSS_PAUSE = 0.4     # 요청 사이 쉼(초) · 한 연결을 재사용(keep-alive)
RSS_STOP = 3        # 연달아 실패 이만큼이면 이 회차 RSS 는 멈추고 검색 · 조회수 읽기만


def from_rss(chs, since):
    import http.client
    import threading
    import time
    import xml.etree.ElementTree as ET
    ns = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}
    found, lock = {}, threading.Lock()
    st = {"fail": 0, "stop": False, "ok": 0, "bad": 0}
    todo = list(chs)

    def worker():
        conn = None
        while True:
            with lock:
                if st["stop"] or not todo:
                    break
                c = todo.pop(0)
            try:
                if conn is None:
                    conn = http.client.HTTPSConnection("www.youtube.com", timeout=15)
                conn.request("GET", "/feeds/videos.xml?channel_id=" + c,
                             headers={"User-Agent": "Mozilla/5.0 (youtube-monthly)", "Connection": "keep-alive"})
                r = conn.getresponse()
                body = r.read()
                if r.status == 404:  # 채널 없음 · 실패로 세지 않음
                    with lock:
                        st["fail"] = 0
                    continue
                if r.status != 200:
                    raise OSError(r.status)
                root = ET.fromstring(body)
                vs = [e.findtext("yt:videoId", namespaces=ns) for e in root.findall("a:entry", ns)
                      if (S._dt(e.findtext("a:published", namespaces=ns)) or since) > since]
                with lock:
                    st["fail"], st["ok"] = 0, st["ok"] + 1
                    for v in vs:
                        if v:
                            found.setdefault(v, "rss")
            except Exception:
                try:
                    conn and conn.close()
                except Exception:
                    pass
                conn = None
                with lock:
                    st["fail"] += 1
                    st["bad"] += 1
                    if st["fail"] >= RSS_STOP:
                        st["stop"] = True
            time.sleep(RSS_PAUSE)
        try:
            conn and conn.close()
        except Exception:
            pass
    ts = [threading.Thread(target=worker) for _ in range(RSS_WORKERS)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    if st["stop"]:
        log(f"RSS 연달아 {RSS_STOP}번 실패 → 이 회차 RSS 멈춤(읽은 채널 {st['ok']}곳)")
    RSS_INFO.update(st)
    return found


RSS_INFO = {}


def from_outside(since):
    """바깥 순위(data/market) 중 24시간 안(또는 날짜만 있어 어제 · 오늘) 영상."""
    out = {}
    day0 = (since - timedelta(days=1)).astimezone(KST).strftime("%Y-%m-%d")
    for f in sorted(MARKET.glob("*.json"), key=lambda p: p.stat().st_mtime)[-200:]:
        if not re.match(r"(vosscore_youtube|buzzlytics_youtube|chartslist_youtube|month_youtube|today_youtube)", f.name):
            continue
        d = jl(f, {})
        its = d.get("items") or []
        if isinstance(d.get("videos"), dict):
            its = [dict(v, id=k) for k, v in d["videos"].items() if isinstance(v, dict)]
        for it in its if isinstance(its, list) else []:
            vid = it.get("id")
            p = it.get("published") or it.get("posted") or ""
            if vid and re.fullmatch(r"[\w-]{11}", vid) and p[:10] >= day0:
                out.setdefault(vid, "outside")
    return out


def from_prev_file(old):
    """앞 회차 파일(market_ext)의 영상 중 7일 안 · 아직 빠른 것."""
    out = {}
    fs = sorted(EXT.glob("today_youtube_*.json"))
    for f in fs[-2:]:
        for it in jl(f, {}).get("items", []):
            p = S._dt(it.get("published"))
            sp = max(it.get("vph_recent") or 0, (it.get("gain_24h") or 0) / max(1, it.get("gain_h") or 24))
            if p and p >= old and sp >= LIVE_VPH:
                out.setdefault(it["id"], "prev")
    return out


def from_tracker(old, now):
    """계정 추적 DB(읽기 전용) vph_obs: 7일 안 영상의 관측값 → 빠른 것은 후보, 관측은 조회수 기록으로 씀."""
    import sqlite3
    obs, fast = {}, {}
    if not TRACKER_DB.exists():
        return fast, obs
    try:
        con = sqlite3.connect(f"file:{TRACKER_DB}?mode=ro", uri=True, timeout=5)
        rows = con.execute(
            "SELECT o.video_id, o.at, o.views FROM vph_obs o JOIN videos v ON v.video_id = o.video_id "
            "WHERE o.platform = 'youtube' AND o.at >= ? AND v.published >= ? ORDER BY o.at",
            ((now - timedelta(hours=30)).astimezone(KST).isoformat(timespec="seconds"),
             old.strftime("%Y-%m-%dT%H:%M:%SZ"))).fetchall()
        con.close()
    except Exception as e:
        log(f"계정 추적 DB 읽기 건너뜀({type(e).__name__})")
        return fast, obs
    for vid, at, views in rows:
        t = S._dt(at)
        if t and views is not None:
            obs.setdefault(vid, []).append([t.astimezone(KST).isoformat(timespec="seconds"), int(views)])
    for vid, rs in obs.items():
        r = recent_rate(rs)
        if r is not None and r >= LIVE_VPH:
            fast[vid] = "tracker"
    return fast, obs


def recent_rate(reads):
    """최근 두 번 읽은 차이 ÷ 시간(간격 1시간 이상)."""
    if len(reads) < 2:
        return None
    t1, v1 = reads[-1]
    t1 = datetime.fromisoformat(t1)
    for t0, v0 in reversed(reads[:-1]):
        dh = (t1 - datetime.fromisoformat(t0)).total_seconds() / 3600
        if dh >= 1:
            return round(max(0, v1 - v0) / dh)
    return None


def gain24(reads, views, age, at):
    """최근 24시간 늘어난 조회수 · 그 시간(올린 지 24시간 안이면 views · 기록이 짧으면 있는 구간)."""
    if age <= 24:
        return views, round(age, 1)
    cut = at - timedelta(hours=24)
    base = None
    for t, v in reads:
        tt = datetime.fromisoformat(t)
        if tt <= cut:
            base = (tt, v)
        elif base is None:
            base = (tt, v)
            break
        else:
            break
    if base is None:
        return None, None
    h = (at - base[0]).total_seconds() / 3600
    if h < 1:
        return None, None
    return max(0, views - base[1]), round(min(h, 999), 1)


def merge_reads(a, b):
    m = {}
    for t, v in (a or []) + (b or []):
        m[t] = v
    return [[t, m[t]] for t in sorted(m, key=lambda x: datetime.fromisoformat(x))]


def search(name, region, extra, since, now):
    p = {"part": "id", "type": "video", "order": "viewCount", "maxResults": 50, "videoDuration": "short",
         "publishedAfter": S._fmt(since), "publishedBefore": S._fmt(now)}
    if region != "ALL":
        p["regionCode"] = region
    p.update(extra)
    s = S.yt_get("search", p)
    spend(100)
    return [i["id"]["videoId"] for i in s.get("items", []) if i.get("id", {}).get("videoId")]


def read_videos(ids):
    rows = {}
    for k in range(0, len(ids), 50):
        if quota() + 1 > DAY_MAX:
            log("하루 몫을 다 써서 조회수 읽기 멈춤")
            break
        v = S.yt_get("videos", {"part": "snippet,statistics,contentDetails,player", "id": ",".join(ids[k:k + 50]), "maxWidth": "720"})
        spend(1)
        for x in v.get("items", []):
            rows[x["id"]] = x
    return rows


def main(test=False):
    HIST.mkdir(exist_ok=True)
    now = datetime.now(timezone.utc)
    since = now - timedelta(hours=WINDOW_H)
    q0 = quota()
    if q0 >= DAY_MAX:
        log(f"오늘 몫({DAY_MAX})을 이미 다 써서 건너뜀")
        return
    state = jl(STATE, {})
    cand = {}  # 번호 → 처음 찾은 길
    country = {}
    # ① 무료 갈래
    for v in state:
        cand.setdefault(v, "carry")
    n_carry = len(cand)
    old = now - timedelta(days=LIVE_D)
    prev = from_prev_file(old)
    for v, s_ in prev.items():
        cand.setdefault(v, s_)
    trk_fast, trk_obs = from_tracker(old, now)
    for v, s_ in trk_fast.items():
        cand.setdefault(v, s_)
    chs = channels()
    t0 = datetime.now()
    rss = from_rss(chs, since)
    rss_sec = round((datetime.now() - t0).total_seconds())
    for v, s in rss.items():
        cand.setdefault(v, s)
    outs = from_outside(since)
    for v, s in outs.items():
        cand.setdefault(v, s)
    # ② 검색(한 회차 몫 안에서 · 조회수 읽기 몫 남김)
    by_search = {}
    # 12/16 총괄 일감: 놓친 영상에서 배운 검색어 · 나라(키워드 세션 yt_search_learn · API 0 · 실패하면 원래 검색)
    searches, L = (TEST_SEARCHES if test else SEARCHES), None
    if not test:
        try:
            sys.path.insert(0, str(ROOT / "keyword_rank"))
            import yt_search_learn as L
            searches = L.apply(SEARCHES)
        except Exception as e:
            log(f"검색어 배우기 건너뜀({type(e).__name__}) · 원래 검색 그대로")
            searches, L = SEARCHES, None
    if os.environ.get("TODAY_NOSEARCH"):  # 확인용 회차(검색 0 · 사용량 아낌)
        searches = []
    for name, region, extra in searches:
        budget = min(RUN_MAX - (quota() - q0), DAY_MAX - quota()) - (len(cand) // 50 + 12)
        if budget < 100 and not test:
            log(f"검색 몫 모자라 '{name}' 부터 건너뜀")
            break
        try:
            got = search(name, region, extra, since, now)
        except S.ApiError as e:
            log(f"검색 멈춤 {e.code}")
            break
        by_search[name] = got
        for v in got:
            cand.setdefault(v, "search")
            if region != "ALL":
                country.setdefault(v, region)
    # ③ 조회수 읽기
    ids = list(cand)
    try:
        rows = read_videos(ids)
    except S.ApiError as e:
        log(f"조회수 읽기 멈춤 {e.code} · 이번 회차는 저장 안 함(지난 파일 그대로)")
        return
    # ④ 계산 · 저장
    at = datetime.now(KST)
    items = []
    for vid, x in rows.items():
        sn, st, cd = x.get("snippet", {}), x.get("statistics", {}), x.get("contentDetails", {})
        pub = S._dt(sn.get("publishedAt"))
        if not pub or pub < old or "viewCount" not in st:
            continue
        views = int(st["viewCount"])
        age = max(0.25, (now - pub).total_seconds() / 3600)
        dur = S.parse_duration(cd.get("duration"))
        pl = x.get("player", {})
        vertical = int(pl.get("embedHeight") or 0) > int(pl.get("embedWidth") or 1)
        reads = merge_reads(state.get(vid, {}).get("reads", []), trk_obs.get(vid))
        reads = merge_reads(reads, [[at.isoformat(timespec="seconds"), views]])
        # 30시간 안 기록 + 그 앞 하나만 남김(24시간 증가 계산용)
        keep_from = at - timedelta(hours=30)
        i0 = next((i for i, (t, _) in enumerate(reads) if datetime.fromisoformat(t) >= keep_from), len(reads) - 1)
        reads = reads[max(0, i0 - 1):][-12:]
        vr = recent_rate(reads)
        g24, gh = gain24(reads, views, age, at)
        first = state.get(vid, {}).get("src") or cand.get(vid, "")
        ctry = state.get(vid, {}).get("country") or country.get(vid, "")
        state[vid] = {"reads": reads, "src": first, "country": ctry, "published": sn.get("publishedAt")}
        th = sn.get("thumbnails", {})
        items.append({
            "id": vid, "title": sn.get("title", ""), "channel": sn.get("channelTitle", ""), "channelId": sn.get("channelId", ""),
            "published": sn.get("publishedAt", ""), "views": views, "views_at": at.isoformat(timespec="seconds"),
            "vph": round(views / age), "vph_recent": vr, "age_h": round(age, 1),
            "is_short": bool(0 < dur <= 180 and vertical), "duration": dur, "country": ctry,
            "read_count": len(reads), "src": first, "gain_24h": g24, "gain_h": gh,
            "likes": int(st["likeCount"]) if "likeCount" in st else None,
            "comments": int(st["commentCount"]) if "commentCount" in st else None,
            "ad_suspect": S.ad_suspect({"views": views, "likes": int(st["likeCount"]) if "likeCount" in st else None,
                                        "comments": int(st["commentCount"]) if "commentCount" in st else None,
                                        "title": sn.get("title", ""), "channel": sn.get("channelTitle", ""),
                                        "desc": sn.get("description", ""), "tags": sn.get("tags") or [],
                                        "cat": sn.get("categoryId"), "duration": dur}),
            "thumb": (th.get("medium") or th.get("high") or th.get("default") or {}).get("url", ""),
            "url": f"https://www.youtube.com/{'shorts/' if 0 < dur <= 180 and vertical else 'watch?v='}{vid}",
        })
    # 12/16 사용자 지시: 광고 추정은 처음부터 뺌(우리 팀 영상은 빼지 않음 · 뺀 번호는 adOut 에 기록)
    team = S.TEAM_IDS()
    ads_out = [z["id"] for z in items if z["ad_suspect"] and z["channelId"] not in team]
    items = [z for z in items if not (z["ad_suspect"] and z["channelId"] not in team)]

    def score(z):  # 최근 24시간 증가(기록이 짧으면 최근 속도로 채움)
        g, h = z["gain_24h"], z["gain_h"]
        r = z["vph_recent"] if z["vph_recent"] is not None else (g / h if g is not None and h else z["vph"])
        if g is None:  # 처음 읽은 7일 안 영상: 평균 속도는 오래될수록 부풀어서 24/나이 만큼 줄여 추정
            return r * min(24, z["age_h"]) * (min(1, 24 / z["age_h"]) if z["vph_recent"] is None else 1)
        return g + (r * (24 - h) if h < 24 and z["age_h"] > 24 else 0)
    for z in items:
        z["score_24h"] = round(score(z))
        z["gain_est"] = z["gain_24h"] is None or (z["gain_h"] < 24 and z["age_h"] > 24)
    items.sort(key=lambda z: -z["score_24h"])
    if L is not None:
        try:
            L.record(searches, by_search, items)
        except Exception as e:
            log(f"검색어 배우기 기록 실패({type(e).__name__})")
    # 다음 회차에 다시 읽을 것: 24시간 증가 위 OUT_N + 아직 빠른 것(LIVE_MAX 까지)
    keep = {z["id"] for z in items[:OUT_N]}
    for z in items:  # 아직 빠른 것(최근 시간당 LIVE_VPH 이상)은 7일까지 계속 다시 읽음
        if len(keep) >= LIVE_MAX:
            break
        if (z["vph_recent"] if z["vph_recent"] is not None else z["vph"]) >= LIVE_VPH:
            keep.add(z["id"])
    state = {k: v for k, v in state.items() if k in keep}
    STATE.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    used = quota() - q0
    src_n = {"rss": len(rss), "search": sum(len(v) for v in by_search.values()), "outside": len(outs), "carry": n_carry,
             "prev": len(prev), "tracker": len(trk_fast)}
    out = {"at": at.isoformat(timespec="seconds"), "window_h": WINDOW_H, "live_days": LIVE_D, "sort": "score_24h", "adOut": ads_out[:100], "units": used, "sources": src_n, "items": items[:OUT_N]}
    if not test:
        EXT.mkdir(exist_ok=True)
        fn = EXT / f"today_youtube_{at:%Y-%m-%d_%H%M}.json"
        tmp = fn.with_suffix(".tmp")
        tmp.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
        tmp.rename(fn)
        cut = (at - timedelta(days=KEEP_DAYS)).strftime("%Y-%m-%d")
        for f in EXT.glob("today_youtube_*.json"):
            if f.name[14:24] < cut:
                f.unlink()
    shorts = sum(1 for z in items[:OUT_N] if z["is_short"])
    log(f"오늘 {len(items)}개(7일 안) · 저장 {min(len(items), OUT_N)}(쇼츠 {shorts}) · 후보 {len(cand)}"
        f"(RSS 채널 {len(chs)}곳 · {rss_sec}초 · 실패 {RSS_INFO.get('bad', 0)}{' · 멈춤' if RSS_INFO.get('stop') else ''}→{len(rss)} · 검색 {src_n['search']} · 바깥 {len(outs)} · 이어 읽기 {n_carry}) · 이번 {used}단위 · 오늘 합계 {quota()}")
    # 갈래별 '그 검색으로만 잡힌 수'(위 100 기준) · 정기 회차도 기록
    top = [z["id"] for z in items[:100]]
    rss_set = set(rss)
    only_n = {}
    for name, got in by_search.items():
        g = set(got)
        only_n[name] = (sum(1 for v in top if v in g),
                        sum(1 for v in top if v in g and v not in rss_set and v not in outs
                            and not any(v in set(o) for n2, o in by_search.items() if n2 != name)))
    log("위100 갈래별(위100 · 이 검색만): RSS " + str(sum(1 for v in top if v in rss_set)) + " · "
        + " · ".join(f"{n} {a}/{b}" for n, (a, b) in only_n.items()))
    if test:
        print("위 100 중 갈래별(겹침 포함):")
        rss_set = set(rss)
        print("  RSS", sum(1 for v in top if v in rss_set), "· 바깥", sum(1 for v in top if v in outs))
        for name, got in by_search.items():
            g = set(got)
            only = sum(1 for v in top if v in g and v not in rss_set and v not in outs
                       and not any(v in set(o) for n2, o in by_search.items() if n2 != name))
            print(f"  {name}: 찾은 {len(got)} · 위100 {sum(1 for v in top if v in g)} · 이 갈래만 {only}")
        print("vS8BYQWDlJM:", next((f"{i + 1}위 · {z['src']}" for i, z in enumerate(items) if z["id"] == "vS8BYQWDlJM"), "없음(24시간 밖일 수 있음)"))


if __name__ == "__main__":
    main("--test" in sys.argv)
