"""하루 1회 실행하는 수집 스크립트.

사용법:
    python3 collect.py                 # youtube + tiktok
    python3 collect.py --platform youtube
    python3 collect.py --platform tiktok

- YouTube: Data API v3 (5개국). 키워드=인기 영상 태그, 음원=음악 카테고리(10) 인기 영상.
- TikTok: Apify Actor (3개국). 직접 스크래핑은 하지 않는다.
- 작업(종류×국가)마다 따로 성공/실패를 기록한다. 실패해도 기존 데이터는 지우지 않는다.
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timedelta, timezone
from functools import lru_cache

import db

TOP_N = 20
YOUTUBE_REGIONS = ["US", "GB", "JP", "KR", "BR"]
# 사용자 결정(2026-12-07 갱신): TikTok 은 한국 기준 + 미국 · 일본 · 브라질 · 영국, 나라마다 10개.
# 해시태그는 키워드 랭킹(collect_kr.py · 이틀에 한 번 · 5개국 10개)이 모으므로 대시보드는 더 모으지 않는다
# (같은 Apify 수집을 두 번 사지 않기). 화면은 build.py 가 키워드 랭킹 해시태그를 가져다 쓴다.
TIKTOK_TOP = 10
TIKTOK_VIDEO_REGIONS = ["KR", "US", "JP", "BR", "GB"]

# TikTok Actor (시험으로 선정). 바꿀 때는 이 세 줄만 수정.
ACTOR_HASHTAG = "khadinakbar~tiktok-trending-hashtags-scraper"
# 음원 Actor 지원 국가: US, DE, BR, JP, KR, CA, FR, MX, TR → 영국(GB)은 지원하지 않아 4개국
TIKTOK_SOUND_REGIONS = ["KR", "US", "JP", "BR"]
ACTOR_SOUND = "trendingtiktoksongs~tiktok-trending-sounds-history"
ACTOR_VIDEO = "khadinakbar~tiktok-trending-videos-scraper"


def scrub(text: str) -> str:
    """오류 메시지에 키·토큰이 섞이지 않게 지운다."""
    for name in ("YOUTUBE_API_KEY", "APIFY_TOKEN"):
        v = os.environ.get(name)
        if v:
            text = text.replace(v, "***")
    return text


# ---------------------------------------------------------------- YouTube
# 하루 할당량 10,000 을 여러 곳(대시보드 · 키워드 설명 explain.py · 계정 추적 · 댓글 분석)이 나눠 쓴다.
# 이 파일이 쓴 단위를 data/youtube_usage.json 에 날짜별로 남긴다(search.list = 100, 나머지 = 1).
USAGE_FILE = db.ROOT / "data" / "youtube_usage.json"
USAGE = Counter()
QUOTA_COST = {"search": 100}


def save_usage():
    if not USAGE:
        return
    log = json.loads(USAGE_FILE.read_text(encoding="utf-8")) if USAGE_FILE.exists() else {}
    day = log.setdefault(db.today_kst(), {"units": 0, "calls": {}})
    for path, units in USAGE.items():
        day["calls"][path] = day["calls"].get(path, 0) + units
        day["units"] += units
    USAGE_FILE.write_text(json.dumps(dict(sorted(log.items())), ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"YouTube API 사용: 이번 실행 {sum(USAGE.values())}단위 · 오늘 합계 {day['units']}단위")


def _yt(path, params):
    USAGE[path] += QUOTA_COST.get(path, 1)
    key = os.environ.get("YOUTUBE_API_KEY")
    if not key:
        raise RuntimeError("YOUTUBE_API_KEY가 .env에 없음")
    url = "https://www.googleapis.com/youtube/v3/" + path + "?" + urllib.parse.urlencode({**params, "key": key})
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:200]
        raise RuntimeError(f"YouTube HTTP {e.code}: {body}") from None


# 광고 추정 영상은 순위에 넣지 않고 다음 영상으로 채워요(2026-12-16 사용자 지시). 기준은 youtube_monthly/server.py `ad_suspect()` 와 같아야 해요
# (그 폴더는 이 저장소에 없어 Actions 에서 불러올 수 없어서 같은 식을 둠 · 기준이 바뀌면 여기도 같이).
AD_MIN_VIEWS, AD_RATIO = 1_000_000, 0.001
_AD_KID = re.compile(r"kid|nursery|rhyme|baby|toddler|children|cocomelon|키즈|동요|어린이|anak|子ども|こども|童谣|أطفال|niños|infantil", re.I)
_AD_LIVE = re.compile(r"live|en vivo|24/7|البث", re.I)


def ad_suspect(v):
    """videos.list 응답 한 줄(snippet · statistics · contentDetails)이 '광고 추정'인지."""
    sn, st = v.get("snippet", {}), v.get("statistics", {})
    views = int(st.get("viewCount") or 0)
    if views < AD_MIN_VIEWS or not int(st.get("likeCount") or 0) or int(st["likeCount"]) / views >= AD_RATIO:  # 좋아요 없음 · 0 = 숨김(모름)
        return False
    title = sn.get("title") or ""
    if str(sn.get("categoryId")) == "25" and (not _iso_sec(v.get("contentDetails", {}).get("duration")) or _AD_LIVE.search(title)):
        return False
    if not int(st.get("commentCount") or 0):
        text = " ".join([title, sn.get("channelTitle") or "", sn.get("description") or "", " ".join(sn.get("tags") or [])])
        if _AD_KID.search(text) or int(st["likeCount"]) / views >= 0.0002:
            return False
    return True


@lru_cache(maxsize=None)
def _popular(region, category=None):
    # player + maxWidth: 세로 영상(Shorts) 판별용 embedHeight/embedWidth(월별 인기 영상과 같은 방법 · 사용량은 그대로 1단위)
    params = {"part": "snippet,statistics,contentDetails,player", "maxWidth": 720, "chart": "mostPopular", "regionCode": region, "maxResults": 50}
    if category:
        params["videoCategoryId"] = category
    return [v for v in _yt("videos", params).get("items", []) if not ad_suspect(v)]


def _yt_video_row(rank, v):
    sn, st = v["snippet"], v.get("statistics", {})
    return {
        "rank": rank,
        "external_id": v["id"],
        "title": sn.get("title"),
        "url": f"https://www.youtube.com/watch?v={v['id']}",
        "extra": {
            "channel": sn.get("channelTitle"),
            "views": int(st["viewCount"]) if "viewCount" in st else None,
            "likes": int(st["likeCount"]) if "likeCount" in st else None,
            "published": sn.get("publishedAt"),
            "fetched": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),  # 시간당 조회수 계산용 실제 수집 시각
            "thumb": f"https://i.ytimg.com/vi/{v['id']}/mqdefault.jpg",
        },
    }


def yt_videos(region):
    return [_yt_video_row(i, v) for i, v in enumerate(_popular(region)[:TOP_N], 1)]


def yt_sounds(region):
    # 음악 카테고리(10) 인기 영상을 음원 순위로 사용
    return [_yt_video_row(i, v) for i, v in enumerate(_popular(region, "10")[:TOP_N], 1)]


def yt_keywords(region):
    """인기 영상 50개의 태그를 영상 수 기준으로 집계(동률은 조회수 합)."""
    count, views, display, top, vids = Counter(), Counter(), {}, {}, {}
    for v in _popular(region):
        seen = set()
        vv = int(v.get("statistics", {}).get("viewCount", 0))
        for tag in v["snippet"].get("tags", []):
            k = tag.strip().lower()
            if not k or k in seen:
                continue
            seen.add(k)
            display.setdefault(k, tag.strip())
            count[k] += 1
            views[k] += vv
            if vv > top.get(k, (-1, ""))[0]:
                top[k] = (vv, v.get("id", ""))  # 화면 대표 이미지: 이 태그가 붙은 영상 중 조회수 1위(이미 받은 목록 · API 추가 0)
            vids.setdefault(k, []).append((vv, v))
    ranked = sorted(count, key=lambda k: (-count[k], -views[k], k))[:TOP_N]
    return [
        {
            "rank": i,
            "external_id": k,
            "title": display[k],
            "url": "https://www.youtube.com/results?search_query=" + urllib.parse.quote(display[k]),
            "extra": {"videos": count[k], "views": views[k], "top_video": top.get(k, (0, ""))[1],
                      # 키워드를 누르면 펼쳐 보이는 '조회수 높은 영상' 최대 3개(2026-12-07 사용자 지시 · 이미 받은 목록 · API 추가 0)
                      # 팝업용 좋아요 · 댓글 · 올린 날 · 길이 · 채널 id(같은 videos.list 응답 · contentDetails 를 더해도 1단위 그대로)
                      "top_videos": [{"id": v.get("id", ""), "title": v["snippet"].get("title"), "channel": v["snippet"].get("channelTitle"),
                                      "channel_id": v["snippet"].get("channelId"), "views": vv, "regions": [region],
                                      "likes": int(v["statistics"]["likeCount"]) if "likeCount" in v.get("statistics", {}) else None,
                                      "comments": int(v["statistics"]["commentCount"]) if "commentCount" in v.get("statistics", {}) else None,
                                      "published": v["snippet"].get("publishedAt"), "duration": v.get("contentDetails", {}).get("duration"),
                                      "vertical": int(v.get("player", {}).get("embedHeight") or 0) > int(v.get("player", {}).get("embedWidth") or 0)}
                                     for vv, v in sorted(vids[k], key=lambda x: -x[0])[:3]]},
        }
        for i, k in enumerate(ranked, 1)
    ]


# 쇼츠 순위(통합 4단계 · 총괄 승인 2026-12-07): 나라별 최근 7일에 올라온 쇼츠 중 조회수 상위 20.
# search.list(100단위)는 나라당 하루 1회만 = 하루 500단위 상한. 상세는 videos.list(1단위).
# 후보 모으기 + 다시 읽기(2026-12-08 · 총괄 승인 · 조회수 신뢰도 ①):
#   후보 = 지난 7일 쇼츠 검색 결과(data/shorts_pool.json + DB 의 지난 7일 쇼츠) + 바깥 순위(vosscore · buzzlytics · 월별 묶음 · 이미 repo 에 있음)
#   → 수집 때마다 videos.list(50개에 1단위)로 지금 조회수를 다시 읽어 '올린 지 7일 · 3분 이하'로 다시 줄 세워요.
#   바깥 후보는 그 나라 말(SHORTS_LANG)로 된 세로 영상만 넣어요. 바깥 파일이 없거나 형식이 바뀌면 검색 후보만으로 그대로 돌아요.
#   같은 실행에서 놓침률(data/miss_rate.json · 건강 검진 ⑧)도 같이 적어요(API 추가 0).
SHORTS_LANG = {"KR": "ko", "JP": "ja", "BR": "pt", "US": "en", "GB": "en"}
SHORTS_DAILY_SEARCH_MAX = 5
SHORTS_DAYS = 7
SHORTS_MAX_SEC = 180   # 바깥 후보: 쇼츠 최대 길이(3분) + 세로 영상만
SEARCH_MAX_SEC = 180   # 검색 · chartslist 후보도 3분 이하만(search 의 videoDuration=short 는 4분 미만이라 3분 넘는 예고편이 쇼츠로 들어왔음 · 12/16)
POOL_FILE = db.ROOT / "data" / "shorts_pool.json"
MISS_FILE = db.ROOT / "data" / "miss_rate.json"
MISS_KEEP_DAYS = 60
NO_SEARCH = False  # --reread 일 때 True: search.list 0(다시 읽기만)
_SH = {}  # 한 실행 안에서 다섯 나라가 같이 씀(다시 읽기는 한 번만)


def shorts_done_today():
    log = json.loads(USAGE_FILE.read_text(encoding="utf-8")) if USAGE_FILE.exists() else {}
    return log.get(db.today_kst(), {}).get("calls", {}).get("search", 0) // 100


def _iso_sec(d):
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", d or "")
    if not m:
        return None
    dd, h, mi, se = (int(x or 0) for x in m.groups())
    return dd * 86400 + h * 3600 + mi * 60 + se


def _ytid(x):
    i = str(x.get("id") or "")
    if re.fullmatch(r"[\w-]{11}", i):
        return i
    m = re.search(r"(?:v=|shorts/|youtu\.be/)([\w-]{11})", str(x.get("url") or ""))
    return m.group(1) if m else None


def _outside_ids():
    """바깥 순위의 YouTube id → {출처 이름: 그 사이트가 보여 준 조회수}. Vosscore '오늘'(daily)은 '주간'과 같은 목록이라 안 씀(12/8 총괄).
    파일이 없거나 형식이 바뀌면 빈 사전(지금 방식은 그대로)."""
    out = {}
    try:
        mk = db.ROOT / "data" / "market"
        latest = {}
        for f in sorted(mk.glob("vosscore_youtube_*.json")) + sorted(mk.glob("buzzlytics_youtube_*.json")):
            if "_daily_" not in f.name:
                latest[f.stem.rsplit("_", 1)[0]] = f  # 출처 · 기간마다 가장 최근 파일
        files = list(latest.values()) + sorted(mk.glob("month_youtube_*.json"))[-1:]
        for f in files:
            name = f.stem.rsplit("_", 1)[0].replace("_youtube", "")  # vosscore_weekly · buzzlytics_weekly · month
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
                items = d.get("items") if isinstance(d.get("items"), list) else list((d.get("videos") or {}).values())
                for x in items:
                    if isinstance(x, dict) and (i := _ytid(x)):
                        out.setdefault(i, {})[name] = x.get("views") if isinstance(x.get("views"), (int, float)) else None
            except Exception as e:
                print(f"  바깥 후보 건너뜀 {f.name}: {scrub(str(e))[:80]}")
    except Exception as e:
        print(f"  바깥 후보 없음: {scrub(str(e))[:80]}")
    return out


CL_GLOBAL = {"ALL", "GLOBAL", "WW", "WORLD", "WORLDWIDE", "XX"}


def _chartslist():
    """chartslist 나라별 쇼츠 순위(12/8 총괄 · 키워드 세션이 data/market/chartslist_youtube_shorts_<cc>_날짜.json 으로 올림 ·
    최근 7일 쇼츠 위 40) → {나라 또는 'GLOBAL': {id: 사이트 조회수}}. 바깥 출처 가운데 유일하게 나라별.
    파일이 없거나 형식이 바뀌면 빈 사전(지금 방식은 그대로)."""
    out = {}
    try:
        latest = {}
        for f in sorted((db.ROOT / "data" / "market").glob("chartslist_youtube_shorts_*_*.json")):
            latest[f.stem.rsplit("_", 1)[0]] = f
        for stem, f in latest.items():
            cc = stem.rsplit("_", 1)[-1].upper()
            cc = "GLOBAL" if cc in CL_GLOBAL else cc
            if cc != "GLOBAL" and cc not in YOUTUBE_REGIONS:
                continue
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
                items = d if isinstance(d, list) else (d.get("items") or d.get("videos") or [])
                if isinstance(items, dict):
                    items = list(items.values())
                for x in items:
                    if isinstance(x, dict) and (i := _ytid(x)):
                        v = x.get("views")
                        out.setdefault(cc, {})[i] = v if isinstance(v, (int, float)) else None
            except Exception as e:
                print(f"  chartslist 건너뜀 {f.name}: {scrub(str(e))[:80]}")
    except Exception as e:
        print(f"  chartslist 없음: {scrub(str(e))[:80]}")
    return out


def _shorts_search(region, after):
    found = _yt("search", {"part": "id", "type": "video", "videoDuration": "short", "order": "viewCount",
                           "publishedAfter": after, "regionCode": region, "relevanceLanguage": SHORTS_LANG.get(region, "en"),
                           "maxResults": 50})
    return [i["id"]["videoId"] for i in found.get("items", []) if i.get("id", {}).get("videoId")]


def _shorts_pool():
    if _SH:
        return _SH
    now = datetime.now(timezone.utc)
    cut = now - timedelta(days=SHORTS_DAYS)
    after = cut.strftime("%Y-%m-%dT%H:%M:%SZ")
    today = db.today_kst()
    since = (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=SHORTS_DAYS - 1)).strftime("%Y-%m-%d")
    try:
        pool = json.loads(POOL_FILE.read_text(encoding="utf-8")) if POOL_FILE.exists() else {}
    except Exception:
        pool = {}
    pool = {d: v for d, v in pool.items() if d >= since and isinstance(v, dict)}
    # 오늘 검색(하루 5회 상한 안에서 아직 안 한 나라만)
    left = 0 if NO_SEARCH else max(0, SHORTS_DAILY_SEARCH_MAX - shorts_done_today())
    for reg in YOUTUBE_REGIONS:
        if reg in pool.get(today, {}) or left <= 0:
            continue
        try:
            pool.setdefault(today, {})[reg] = {i: None for i in _shorts_search(reg, after)}
        except Exception as e:
            print(f"  쇼츠 검색 실패 {reg}: {scrub(str(e))[:120]}")
        left -= 1
    # 검색 후보 = 지난 7일 검색 결과 + DB 의 지난 7일 쇼츠(처음 붙일 때의 되짚기 · 검색 기록이 없을 때의 대안)
    S = {r: {} for r in YOUTUBE_REGIONS}
    for d, regs in pool.items():
        for r, ids in regs.items():
            if r in S and isinstance(ids, dict):
                S[r].update(ids)
    conn = db.connect(readonly=True)
    try:
        for r, eid, ex in conn.execute("SELECT region, external_id, extra FROM items WHERE platform='youtube' AND kind='shorts' AND date>=?", (since,)):
            if r in S:
                S[r].setdefault(eid, (json.loads(ex or "{}") or {}).get("published"))
    finally:
        conn.close()
    O = _outside_ids()
    CL = _chartslist()
    for i, v in (CL.get("GLOBAL") or {}).items():  # 전 세계 목록은 다른 바깥 후보처럼(세로 · 그 나라 말만)
        O.setdefault(i, {})["chartslist_global"] = v
    known = {}
    for ids in S.values():
        for i, p in ids.items():
            if p:
                known[i] = p
    old = lambda i: bool(known.get(i)) and known[i] < after  # 올린 날을 이미 알고 7일이 지난 것은 다시 읽지 않음
    want = [i for i in dict.fromkeys([*[i for ids in S.values() for i in ids], *O, *[i for r in YOUTUBE_REGIONS for i in CL.get(r, {})]]) if not old(i)]
    vids = {}
    for k in range(0, len(want), 50):
        try:
            for v in _yt("videos", {"part": "snippet,statistics,contentDetails,player", "maxWidth": 720,
                                    "id": ",".join(want[k:k + 50]), "maxResults": 50}).get("items", []):
                vids[v["id"]] = v
        except Exception as e:
            print(f"  쇼츠 다시 읽기 실패({k}~): {scrub(str(e))[:120]}")
    for d, regs in pool.items():  # 올린 날을 적어 다음엔 7일 지난 것을 건너뜀
        for r, ids in regs.items():
            for i in ids:
                if i in vids:
                    ids[i] = vids[i]["snippet"].get("publishedAt")
    try:
        POOL_FILE.write_text(json.dumps(dict(sorted(pool.items())), ensure_ascii=False, indent=0), encoding="utf-8")
    except Exception as e:
        print(f"  shorts_pool 저장 실패: {e}")

    def info(v):
        sn, cd, pl = v["snippet"], v.get("contentDetails", {}), v.get("player", {})
        return {"views": int(v.get("statistics", {}).get("viewCount", 0)), "pub": sn.get("publishedAt") or "",
                "sec": _iso_sec(cd.get("duration")), "lang": (sn.get("defaultAudioLanguage") or sn.get("defaultLanguage") or "").split("-")[0].lower(),
                "vert": int(pl.get("embedHeight") or 0) > int(pl.get("embedWidth") or 0)}
    I = {i: info(v) for i, v in vids.items()}
    fresh = lambda i, mx=SHORTS_MAX_SEC: i in I and I[i]["pub"] >= after and I[i]["sec"] is not None and I[i]["sec"] <= mx
    rows = {}
    for r in YOUTUBE_REGIONS:
        lang = SHORTS_LANG.get(r, "en")
        cand = [i for i in S[r] if fresh(i, SEARCH_MAX_SEC)]
        cand += [i for i in CL.get(r, {}) if i not in S[r] and fresh(i, SEARCH_MAX_SEC)]  # chartslist 그 나라 목록: 나라별 순위라 말 · 세로 조건 없이
        cand += [i for i in O if i not in S[r] and fresh(i) and I[i]["vert"] and I[i]["lang"] == lang]
        cand = [i for i in cand if not ad_suspect(vids[i])]  # 광고 추정은 빼고 다음 것으로 채움
        cand.sort(key=lambda i: -I[i]["views"])
        out = []
        for n, i in enumerate(cand[:TOP_N], 1):
            row = _yt_video_row(n, vids[i])
            row["url"] = f"https://www.youtube.com/shorts/{i}"
            if i in CL.get(r, {}) and i not in S[r]:
                row["extra"]["via"] = "chartslist"
            elif i not in S[r]:
                row["extra"]["via"] = next(iter(O[i])).split("_")[0]  # 바깥 순위에서 찾은 후보(화면에 작게 표시 · vosscore · buzzlytics · month)
            out.append(row)
        rows[r] = out
    _SH.update(rows=rows, S=S, O=O, I=I, CL=CL)
    RO = {i: dict(v) for i, v in O.items()}
    for r in YOUTUBE_REGIONS:
        for i, v in CL.get(r, {}).items():
            RO.setdefault(i, {})[f"chartslist_{r.lower()}"] = v
    try:
        _write_reread(RO, I)
    except Exception as e:
        print(f"  yt_reread 저장 실패: {scrub(str(e))[:120]}")
    try:
        _write_miss(today, rows, S, O, I, fresh, CL)
    except Exception as e:
        print(f"  miss_rate 저장 실패: {scrub(str(e))[:120]}")
    return _SH


MISS_SOURCES = ("vosscore_weekly", "buzzlytics_weekly")  # 놓침률 바깥 위 20 = 이 출처들의 합집합(Spytrend 는 Instagram 만이라 YouTube 엔 없음)
REREAD_FILE = db.ROOT / "data" / "yt_reread.json"


def _write_reread(O, I):
    """YouTube 바깥 순위 같은 시각 다시 재기(12/8 총괄 · 키워드 제안을 대시보드가 맡음): 바깥 목록의 영상을
    우리가 같은 시각에 다시 읽은 조회수와, 그 사이트가 보여 준 값(listed)을 나란히 남겨요. 출처별 '사이트 값이 몇 % 낮은지' 중앙값도."""
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    items, gap = {}, {}
    for i, srcs in O.items():
        if i not in I:
            continue
        v = I[i]["views"]
        items[i] = {"views": v, "published": I[i]["pub"], "sec": I[i]["sec"], "lang": I[i]["lang"], "listed": srcs}
        for name, lv in srcs.items():
            if lv and v:
                gap.setdefault(name, []).append(round((v - lv) / v * 100, 1))
    med = lambda L: sorted(L)[len(L) // 2] if L else None
    REREAD_FILE.write_text(json.dumps({"at": now, "rule": "바깥 YouTube 순위(vosscore 주간 · 월간 · buzzlytics · 월별 묶음 · vosscore 오늘은 주간과 같아 뺌)를 같은 시각 videos.list 로 다시 읽음 · gap_pct = (지금 − 사이트 값) ÷ 지금 × 100",
                                       "summary": {k: {"n": len(L), "gap_pct_median": med(L)} for k, L in sorted(gap.items())},
                                       "items": items}, ensure_ascii=False, indent=0), encoding="utf-8")


def _tt_miss(today):
    """TikTok 놓침(tt_reread 가 있으면 다시 읽은 값 기준 reread:true · 없으면 사이트 값 그대로): vosscore 주간 + buzzlytics 주간 합집합 위 20 중 우리 TikTok 영상 목록(마지막 수집 · 나라 상관없이)에 없는 수."""
    mk = db.ROOT / "data" / "market"
    U = {}
    for src in ("vosscore", "buzzlytics"):
        fs = sorted(mk.glob(f"{src}_tiktok_weekly_*.json"))
        if not fs:
            continue
        try:
            for x in json.loads(fs[-1].read_text(encoding="utf-8")).get("items") or []:
                i = str(x.get("id") or "")
                if i and isinstance(x.get("views"), (int, float)):
                    u = U.setdefault(i, {"views": 0, "src": []})
                    u["views"] = max(u["views"], x["views"])
                    u["src"].append(src)
        except Exception as e:
            print(f"  TikTok 바깥 건너뜀 {fs[-1].name}: {scrub(str(e))[:80]}")
    if not U:
        return []
    RAW = {i: u["views"] for i, u in U.items()}   # 사이트 값 그대로(다시 읽기 걸러내기 전) · 화면 합치기(build._tt_outside)와 같은 합집합
    rr, rr_at = {}, None   # 계정 추적이 yt-dlp 로 지금 값을 다시 읽은 것(data/market/tt_reread_날짜.json · 12/8 총괄) · 있으면 그 값 기준 · 없으면 사이트 값 그대로
    fs = sorted(mk.glob("tt_reread_*.json"))
    if fs:
        try:
            j = json.loads(fs[-1].read_text(encoding="utf-8"))
            rr_at = j.get("read_at")
            for k, v in (j.get("items") or {}).items():
                i = str(k or "")
                m = re.search(r"/video/(\d+)", str((v or {}).get("url") or ""))
                if m and not i.isdigit():
                    i = m.group(1)
                if i and isinstance((v or {}).get("views"), (int, float)):
                    rr[i] = v["views"]
        except Exception as e:
            print(f"  TikTok 다시 읽기 건너뜀 {fs[-1].name}: {scrub(str(e))[:80]}")
    if rr:
        for i in U:
            if i in rr:
                U[i]["listed"], U[i]["views"] = U[i]["views"], rr[i]
        U = {i: U[i] for i in U if i in rr} or U
    conn = db.connect(readonly=True)
    try:
        d = conn.execute("SELECT MAX(date) FROM items WHERE platform='tiktok' AND kind='video'").fetchone()[0]
        ours = {r[0] for r in conn.execute("SELECT external_id FROM items WHERE platform='tiktok' AND kind='video' AND date=?", (d,))}
    finally:
        conn.close()
    top = sorted(U, key=lambda i: -U[i]["views"])[:TOP_N]
    miss = [i for i in top if i not in ours]
    # 화면이 담은 몫(12/14 총괄 승인): build.py 가 DB 에 없는 바깥 영상을 사이트 값 큰 순 TT_OUT_MAX(30)개까지 화면에만 합쳐 보여 줘요.
    # in_db = DB 안 우리 목록(우리가 직접 읽은 몫) · in_view = 화면에 합쳐 보이는 것까지 — 두 숫자를 같이 적어 섞지 않아요.
    view_ids = set(sorted((i for i in RAW if i not in ours), key=lambda i: -RAW[i])[:30])
    miss_view = [i for i in miss if i not in view_ids]
    by = {s: {"in_top": sum(s in U[i]["src"] for i in top), "missing": sum(s in U[i]["src"] for i in miss)} for s in ("vosscore", "buzzlytics")}
    row = {"date": today, "platform": "tiktok", "country": "ALL", "reread": bool(rr), "our_list_date": d, "outside_top": len(top),
           "missing": len(miss), "by_source": by, "examples": miss[:5],
           "in_db": len(top) - len(miss), "in_view": len(top) - len(miss_view), "missing_in_view": len(miss_view)}
    if rr:
        row["reread_at"] = rr_at
    return [row]


def _write_miss(today, rows, S, O, I, fresh, CL=None):
    """놓침률(조회수 신뢰도 ② · 건강 검진 ⑧): 바깥 순위 위 20(지금 조회수 · 7일 · 3분 이하)이
    우리 나라별 20위 바닥보다 큰데 우리 목록에 없는 수.
    missing = 그 나라 말인데 없음(진짜 놓침) · missing_other_lang = 다른 말이라 일부러 안 넣음(나라 범위 밖)
    missing_search = 검색만 썼다면 없었을 그 나라 말 영상 수(예전 방식의 빈틈 · 후보 모으기가 메운 몫)."""
    CL = CL or {}
    base = [i for i in O if any(k in MISS_SOURCES for k in O[i])]
    try:
        log = json.loads(MISS_FILE.read_text(encoding="utf-8")) if MISS_FILE.exists() else {}
    except Exception:
        log = {}
    keep = (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=MISS_KEEP_DAYS)).strftime("%Y-%m-%d")
    old = [dict(x, platform=x.get("platform", "youtube")) for x in log.get("rows", []) if isinstance(x, dict) and x.get("date") != today and str(x.get("date")) >= keep]
    new = []
    for r in YOUTUBE_REGIONS:
        L = rows.get(r) or []
        cl = CL.get(r, {})
        # 바깥 위 20 = vosscore 주간 + buzzlytics 주간 + chartslist 그 나라(있으면) 합집합 · 지금 조회수 순
        top = sorted({i for i in [*base, *cl] if fresh(i, SEARCH_MAX_SEC if i in cl else SHORTS_MAX_SEC)}, key=lambda i: -I[i]["views"])[:TOP_N]
        if not L or not top:
            continue
        ours = {x["external_id"] for x in L}
        floor = min(x["extra"]["views"] or 0 for x in L) if len(L) >= TOP_N else 0
        over = [i for i in top if I[i]["views"] > floor]
        same = lambda i: i in cl or I[i]["lang"] == SHORTS_LANG.get(r)  # chartslist 그 나라 목록에 있으면 그 나라 영상으로 봄
        miss = [i for i in over if i not in ours and same(i)]
        miss_s = [i for i in over if i not in S[r] and same(i)]
        by = {k.split("_")[0]: {"in_top": sum(k in O.get(i, {}) for i in top), "missing": sum(k in O.get(i, {}) for i in miss)} for k in MISS_SOURCES}
        by["chartslist"] = {"in_top": sum(i in cl for i in top), "missing": sum(i in cl for i in miss), "listed": len(cl)}
        new.append({"date": today, "platform": "youtube", "country": r, "reread": True, "by_source": by, "outside_top": len(top), "floor": floor, "over_floor": len(over),
                    "missing": len(miss), "missing_other_lang": sum(i not in ours and not same(i) for i in over),
                    "missing_search": len(miss_s), "examples": miss[:5], "examples_search": miss_s[:5]})
    try:
        new += _tt_miss(today)
    except Exception as e:
        print(f"  TikTok 놓침 건너뜀: {scrub(str(e))[:80]}")
    log = {"updated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "rule": "YouTube: vosscore 주간 + buzzlytics 주간 + chartslist 그 나라(있을 때) 합집합 위 20(같은 시각 다시 읽은 조회수 · 올린 지 7일 · 3분 이하)을 나라별 쇼츠 20위 바닥과 견줌 · "
                   "TikTok: 같은 두 출처 합집합 위 20(사이트 값 그대로)이 우리 TikTok 영상 목록에 있는지 · vosscore 오늘은 주간과 같아 안 씀 · Spytrend 는 Instagram 만이라 여기 없음",
           "rows": sorted(old + new, key=lambda x: (x["date"], x["platform"], x["country"]))}
    MISS_FILE.write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")
    print("  놓침률: " + " · ".join(f"{x['platform'][:2]}:{x['country']} {x['missing']}/{x.get('over_floor', x['outside_top'])}" for x in new))


def yt_shorts(region):
    return _shorts_pool()["rows"].get(region) or []


# 최근 7일 누적 TOP(2026-12-07 · 사용자 지시 · 총괄 확인): 인기 차트(mostPopular)는 지금 뜨는 영상 순서라
# 며칠 지나 차트에서 내려간 롱폼은 사라진다. 그래서 나라별로 지난 7일(KST · 오늘 포함) youtube/video 에 한 번이라도 오른
# 영상 id 를 DB 에서 모아 videos.list(50개에 1단위 · search.list 안 씀)로 지금 조회수를 다시 받고, 누적 조회수 순 상위 20 을 kind=week 로 저장.
WEEK_DAYS = 7


def yt_week(region):
    since = (datetime.strptime(db.today_kst(), "%Y-%m-%d") - timedelta(days=WEEK_DAYS - 1)).strftime("%Y-%m-%d")
    conn = db.connect(readonly=True)
    try:
        rows = conn.execute("SELECT external_id, date FROM items WHERE platform='youtube' AND kind='video' AND region=? AND date>=?",
                            (region, since)).fetchall()
    finally:
        conn.close()
    ids = list(dict.fromkeys(r["external_id"] for r in rows))
    days = len({r["date"] for r in rows})
    vids = []
    for i in range(0, len(ids), 50):
        vids += [v for v in _yt("videos", {"part": "snippet,statistics,contentDetails", "id": ",".join(ids[i:i + 50]), "maxResults": 50}).get("items", []) if not ad_suspect(v)]
    vids.sort(key=lambda v: -int(v.get("statistics", {}).get("viewCount", 0)))
    out = [_yt_video_row(i, v) for i, v in enumerate(vids[:TOP_N], 1)]
    for r in out:
        r["extra"]["days"] = days  # 화면의 '최근 n일치' 표시용(기록이 쌓이는 동안은 7보다 작음)
    return out


def youtube_jobs():
    jobs = []
    for r in YOUTUBE_REGIONS:
        jobs += [("keyword", r, yt_keywords), ("sound", r, yt_sounds), ("video", r, yt_videos)]
    # 쇼츠는 매번 돌아요: search 는 하루 5회 상한 안에서만(_shorts_pool) · 나머지는 후보 다시 읽기(videos.list)
    jobs += [("shorts", r, yt_shorts) for r in YOUTUBE_REGIONS]
    jobs += [("week", r, yt_week) for r in YOUTUBE_REGIONS]  # 오늘 video 를 저장한 뒤에 돌도록 맨 뒤
    return jobs


# ----------------------------------------------------------------- TikTok
APIFY_RETRY_WAIT_SEC = 20
FREE_CREDIT_USD = 5.0
TIKTOK_RUN_RESERVE_USD = 1.0  # TikTok 1회 수집 실측 약 $0.78 + 여유


class _Retryable(Exception):
    pass


def _apify_once(actor, payload, token):
    url = f"https://api.apify.com/v2/acts/{actor}/run-sync-get-dataset-items?timeout=150"
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(), method="POST",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        msg = f"Apify HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:200]}"
        if e.code == 429 or e.code >= 500:
            raise _Retryable(msg) from None
        raise RuntimeError(msg) from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:  # 타임아웃·연결 오류
        raise _Retryable(f"Apify 연결 오류: {e}") from None


def _apify(actor, payload):
    token = os.environ.get("APIFY_TOKEN")
    if not token:
        raise RuntimeError("APIFY_TOKEN이 .env에 없음")
    try:
        data = _apify_once(actor, payload, token)
    except _Retryable as e:
        print(f"  재시도 대기 {APIFY_RETRY_WAIT_SEC}초: {scrub(str(e))[:120]}")
        time.sleep(APIFY_RETRY_WAIT_SEC)
        try:
            data = _apify_once(actor, payload, token)
        except _Retryable as e2:
            raise RuntimeError(f"재시도 후에도 실패: {e2}") from None
    if not isinstance(data, list):
        raise RuntimeError(f"예상치 못한 응답: {str(data)[:200]}")
    return data


def _apify_get(path):
    req = urllib.request.Request(
        f"https://api.apify.com/v2/{path}", headers={"Authorization": f"Bearer {os.environ.get('APIFY_TOKEN', '')}"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r).get("data") or {}


def check_apify_credit(get=_apify_get):
    """추가 비용 없이 TikTok을 수집할 수 있을 때만 통과. 확인할 수 없으면 예외(=수집 건너뜀)."""
    if not os.environ.get("APIFY_TOKEN"):
        raise RuntimeError("APIFY_TOKEN이 없음")
    plan = get("users/me").get("plan") or {}
    if "FREE" not in (str(plan.get("id")).upper(), str(plan.get("tier")).upper()):
        raise RuntimeError(f"무료 플랜이 아니거나 확인할 수 없음(plan={plan.get('id')}). 비용 방지를 위해 건너뜀")
    d = get("users/me/limits")
    try:
        used = float(d["current"]["monthlyUsageUsd"])
        limit = min(float(d["limits"]["maxMonthlyUsageUsd"]), FREE_CREDIT_USD)
    except (KeyError, TypeError, ValueError):
        raise RuntimeError("남은 크레딧을 확인할 수 없어 건너뜀") from None
    if limit - used < TIKTOK_RUN_RESERVE_USD:
        raise RuntimeError(f"이번 주기 크레딧 부족(사용 ${used:.2f} / ${limit:.2f}), 다음 주기까지 건너뜀")
    print(f"Apify 크레딧 확인: 이번 주기 ${used:.2f} / ${limit:.2f} 사용")


def tt_hashtags(region):
    # fullRankings=true: 비로그인 기본값(목록당 3건)이 아니라 전체 순위를 받는다.
    data = _apify(ACTOR_HASHTAG, {"timePeriod": "7", "country": region, "maxResults": TOP_N, "fullRankings": True})
    rows = []
    for d in data:
        name = (d.get("hashtag_name") or "").lstrip("#")
        if not name or not d.get("rank"):
            continue
        rows.append({
            "rank": int(d["rank"]),
            # hashtag_id는 빠지는 경우가 있어 항상 소문자 이름으로 고정(날짜 간 비교가 끊기지 않게)
            "external_id": name.lower(),
            "title": "#" + name,
            "url": "https://www.tiktok.com/tag/" + urllib.parse.quote(name),
            "extra": {"posts": d.get("post_count"), "views": d.get("video_views")},
        })
    return sorted(rows, key=lambda r: r["rank"])[:TOP_N]


def tt_sounds(region):
    data = _apify(ACTOR_SOUND, {"mode": "latest", "countries": [region], "chartTypes": ["popular"], "maxRows": TIKTOK_TOP})
    rows = []
    for d in data:
        if not d.get("sound_id") or not d.get("rank"):
            continue
        rows.append({
            "rank": int(d["rank"]),
            "external_id": d["sound_id"],
            "title": d.get("title"),
            "url": d.get("tiktok_url"),
            "extra": {"artist": d.get("artist"), "usage": d.get("usage_count"), "cover": d.get("cover_url")},
        })
    return sorted(rows, key=lambda r: r["rank"])[:TIKTOK_TOP]


def tt_videos(region):
    data = _apify(ACTOR_VIDEO, {"feed": "explore", "categories": ["All"], "region": region, "maxResults": TIKTOK_TOP})
    rows = []
    for i, d in enumerate(data, 1):
        if not d.get("videoId"):
            continue
        rows.append({
            "rank": int(d.get("rank") or i),
            "external_id": d["videoId"],
            "title": (d.get("description") or "").strip()[:200] or f"@{d.get('authorHandle')}",
            "url": d.get("videoUrl"),
            "extra": {
                "author": d.get("authorHandle"),
                "views": d.get("playCount"),
                "likes": d.get("likeCount"),
                "cover": d.get("coverUrl"),
                "music": d.get("musicTitle"),
                "published": d.get("createTimeISO") or d.get("createTime") or d.get("createdAt") or d.get("postedAt"),  # 올린 시각(받은 결과 그대로 · 없으면 화면이 영상 번호에서 읽음)
            },
        })
    return sorted(rows, key=lambda r: r["rank"])[:TIKTOK_TOP]


def tiktok_jobs():
    # 해시태그(tt_hashtags)는 2026-12-08부터 키워드 랭킹 수집으로 대신한다. 함수는 남겨 둔다(수동 확인용).
    jobs = [("video", r, tt_videos) for r in TIKTOK_VIDEO_REGIONS]
    jobs += [("sound", r, tt_sounds) for r in TIKTOK_SOUND_REGIONS]
    return jobs


# ------------------------------------------------------------------ 실행
MIN_ROWS = TOP_N // 2


def normalize(rows):
    """정렬 → external_id 중복 제거 → 상위 TOP_N → 1부터 빈틈없이 다시 번호."""
    seen, out = set(), []
    for r in sorted(rows, key=lambda r: r["rank"]):
        key = str(r["external_id"])
        if key in seen:
            continue
        seen.add(key)
        out.append(r)
    return [{**r, "rank": i} for i, r in enumerate(out[:TOP_N], 1)]


def record_skip(conn, platform, reason):
    date = db.today_kst()
    conn.execute(
        "INSERT INTO runs (date, started_at, finished_at, platform, status, error) VALUES (?,?,?,?,?,?)",
        (date, db.now_iso(), db.now_iso(), platform, "skipped", scrub(reason)),
    )
    conn.commit()
    print(f"[{platform}] skipped: {scrub(reason)}")
    return "skipped"


def run_platform(conn, platform, jobs):
    date = db.today_kst()
    cur = conn.execute(
        "INSERT INTO runs (date, started_at, platform, status) VALUES (?,?,?,?)",
        (date, db.now_iso(), platform, "running"),
    )
    conn.commit()
    run_id = cur.lastrowid
    ok, errors = 0, []
    for kind, region, fn in jobs:
        try:
            rows = normalize(fn(region))
            least = TIKTOK_TOP // 2 if platform == "tiktok" else MIN_ROWS
            if len(rows) < least:  # 너무 적으면 이상 결과로 보고 덮어쓰지 않음
                raise RuntimeError(f"결과 부족 {len(rows)}건(최소 {least}건, 기존 데이터 유지)")
            db.save_items(conn, run_id, date, platform, kind, region, rows)
            ok += 1
            print(f"  ok   {platform}/{kind}/{region}: {len(rows)}건")
        except Exception as e:  # 한 작업이 실패해도 나머지는 계속
            msg = scrub(f"{kind}/{region}: {e}")
            errors.append(msg)
            print(f"  FAIL {platform}/{msg}")
    status = "success" if not errors else ("partial" if ok else "failed")
    conn.execute(
        "UPDATE runs SET status=?, finished_at=?, error=? WHERE id=?",
        (status, db.now_iso(), "\n".join(errors) or None, run_id),
    )
    conn.commit()
    print(f"[{platform}] {status} ({ok}/{len(jobs)})")
    return status


def reread_shorts():
    """'배포만' 회차 앞 단계: 수집(09:15)보다 chartslist(10:02)가 늦어 하루 늦게 반영되던 것을 그날 안에 반영.
    실패 · 건너뜀은 모두 0 으로 끝(배포를 막지 않음) · 기존 목록은 새 결과가 충분할 때만 교체(run_platform 규칙)."""
    global NO_SEARCH
    today = db.today_kst()
    log = json.loads(USAGE_FILE.read_text(encoding="utf-8")) if USAGE_FILE.exists() else {}
    day = log.get(today, {})
    if day.get("shorts_reread"):
        print("쇼츠 다시 읽기: 오늘 이미 함 - 건너뜀"); return 0
    if int(day.get("units", 0)) >= 9000:
        print("쇼츠 다시 읽기: 오늘 YouTube 사용 9,000단위 넘음 - 건너뜀"); return 0
    if not os.environ.get("YOUTUBE_API_KEY"):
        print("쇼츠 다시 읽기: 키 없음 - 건너뜀"); return 0
    fresh_cc = 0
    for f in (db.ROOT / "data" / "market").glob("chartslist_youtube_shorts_*_*.json"):
        if f.stem.rsplit("_", 1)[-1] == today and f.stem.rsplit("_", 2)[-2].upper() in YOUTUBE_REGIONS:
            fresh_cc += 1
    if fresh_cc < len(YOUTUBE_REGIONS):
        print(f"쇼츠 다시 읽기: 오늘 chartslist 가 {fresh_cc}/{len(YOUTUBE_REGIONS)}개 나라뿐 - 다음 회차로"); return 0
    NO_SEARCH = True
    conn = db.connect()
    try:
        jobs = [j for j in youtube_jobs() if j[0] == "shorts"]
        status = run_platform(conn, "youtube", jobs)
    except Exception as e:
        print(f"쇼츠 다시 읽기 실패(기존 목록 유지): {scrub(str(e))[:150]}"); return 0
    finally:
        conn.close()
    save_usage()
    if status == "success":
        log = json.loads(USAGE_FILE.read_text(encoding="utf-8")) if USAGE_FILE.exists() else {}
        log.setdefault(today, {})["shorts_reread"] = True
        USAGE_FILE.write_text(json.dumps(dict(sorted(log.items())), ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--platform", choices=["youtube", "tiktok", "all"], default="all")
    ap.add_argument("--kind", nargs="+", choices=["keyword", "sound", "video", "shorts", "week"],
                    help="특정 종류만 수집(여러 개 가능, 예: --kind sound video). TikTok 해시태그는 collect_kr.py 가 모은다")
    ap.add_argument("--reread", action="store_true",
                    help="쇼츠 다시 읽기만(12/14 총괄): chartslist 나라별 id 를 videos.list 로 직접 읽어 오늘 쇼츠 목록을 다시 만듦 · search.list 0 · 하루 한 번(이미 했으면 건너뜀) · 오늘 합계 9,000단위 넘으면 건너뜀")
    args = ap.parse_args()
    if args.reread:
        sys.exit(reread_shorts())
    conn = db.connect()
    results = []
    for name, make in (("youtube", youtube_jobs), ("tiktok", tiktok_jobs)):
        if args.platform in (name, "all"):
            jobs = [j for j in make() if not args.kind or j[0] in args.kind]
            if not jobs:
                print(f"[{name}] 할 일 없음(고른 종류: {' '.join(args.kind or [])})")
                continue
            if name == "tiktok":
                try:
                    check_apify_credit()
                except Exception as e:
                    results.append(record_skip(conn, name, str(e)))
                    continue
            results.append(run_platform(conn, name, jobs))
    conn.close()
    save_usage()
    # 기존 데이터는 유지하되, 하나라도 완전 성공이 아니면 실패 코드(알림은 health.py가 담당)
    sys.exit(0 if all(s == "success" for s in results) else 1)


if __name__ == "__main__":
    main()
