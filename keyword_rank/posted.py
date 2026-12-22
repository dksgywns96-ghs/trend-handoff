#!/usr/bin/env python3
"""올린 날(posted · YYYY-MM-DD) 채우기 (총괄 지시 · 사용자 12/8 '업로드 날짜 등록되지 않는 것들 찾아서 등록' · 비용 0 · API 0)

- TikTok · 도우인 영상 번호: 앞 32비트가 올린 시각(유닉스 초) → 정확(posted_src '영상 번호').
- Instagram 게시물 코드(/reel/ · /p/): 코드 → 미디어 번호 → 앞 41비트가 2011-08-24 부터의 ms → 정확.
- 빌리빌리: 비서 상세 줄의 published(같은 영상 · 지난 파일 포함) → 없으면 표지 그림 CDN 의 Last-Modified(표지를 올린 시각 · 예약 공개면 며칠 이를 수 있어 '추정').
  빌리 API 는 부르지 않음 · 표지 주소에 HEAD 한 번(이미 받는 그림과 같은 곳) · 결과는 history/posted_cache.json 에 둠.
- 도우인 热榜 · 热点榜 화제(영상 아님): 처음 본 날 first_seen(data/market 도우인 파일 중 그 제목이 처음 나온 날).
원래 칸은 건드리지 않고 posted · posted_src(· first_seen)만 더함. 날짜는 한국 시각.
"""
import json
import re
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = Path.home() / "trend-explain-repo"
CACHE = HERE / "history" / "posted_cache.json"
KST = timezone(timedelta(hours=9))
B64 = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
IG_EPOCH_MS = 1314220021721
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"


def _day(ts):
    return datetime.fromtimestamp(ts, KST).strftime("%Y-%m-%d")


def id_date(url):
    """영상 주소 → (날짜, 근거) 또는 (None, None)."""
    u = str(url or "")
    m = re.search(r"(?:tiktok\.com/@[^/]+/video/|douyin\.com/video/)(\d{15,20})", u)
    if m:
        ts = int(m[1]) >> 32
        if 1_400_000_000 < ts < time.time() + 86400:
            return _day(ts), "영상 번호"
    m = re.search(r"instagram\.com/(?:[\w.]+/)?(?:reel|reels|p)/([\w-]{8,12})", u)
    if m:
        n = 0
        for ch in m[1][:11]:
            n = n * 64 + B64.index(ch)
        ms = (n >> 23) + IG_EPOCH_MS
        if 1_400_000_000_000 < ms < (time.time() + 86400) * 1000:
            return _day(ms / 1000), "게시물 코드"
    return None, None


def _norm_date(v, base=None):
    """'2026-12-07' · '2026/12/7' · '12-07' · '11月23日' · '3天前' · '5小时前' · '昨天' → 'YYYY-MM-DD'(base = 읽은 날)."""
    v = str(v or "").strip()
    m = re.match(r"(\d{4})[-./年](\d{1,2})[-./月](\d{1,2})", v)
    if m:
        return f"{m[1]}-{int(m[2]):02d}-{int(m[3]):02d}"
    try:
        b = datetime.strptime(str(base)[:10], "%Y-%m-%d") if base else datetime.now(KST).replace(tzinfo=None)
    except ValueError:
        b = datetime.now(KST).replace(tzinfo=None)
    m = re.match(r"(\d{1,2})[-./月](\d{1,2})日?$", v)
    if m:
        y = b.year - (1 if (int(m[1]), int(m[2])) > (b.month, b.day) else 0)
        return f"{y}-{int(m[1]):02d}-{int(m[2]):02d}"
    m = re.match(r"(\d+)\s*(天|小时|分钟|days?|hours?|일|시간)", v)
    if m:
        k = int(m[1]) if m[2] in ("天", "days", "day", "일") else 0
        return (b - timedelta(days=k)).strftime("%Y-%m-%d")
    if v in ("昨天", "어제", "yesterday"):
        return (b - timedelta(days=1)).strftime("%Y-%m-%d")
    if v in ("今天", "刚刚", "오늘", "today"):
        return b.strftime("%Y-%m-%d")
    return None


def _rows(x):
    if isinstance(x, dict):
        if x.get("url") and (x.get("title") or x.get("text_ko")):
            yield x
        for v in x.values():
            yield from _rows(v)
    elif isinstance(x, list):
        for v in x:
            yield from _rows(v)


def _load():
    try:
        return json.loads(CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _cover_date(cover):
    """빌리 표지 CDN 의 Last-Modified → 날짜(추정)."""
    try:
        req = urllib.request.Request(str(cover).split("@")[0], method="HEAD",
                                     headers={"User-Agent": UA, "Referer": "https://www.bilibili.com/"})
        with urllib.request.urlopen(req, timeout=15) as r:
            lm = r.headers.get("Last-Modified")
        if lm:
            from email.utils import parsedate_to_datetime
            return parsedate_to_datetime(lm).astimezone(KST).strftime("%Y-%m-%d")
    except Exception:  # noqa: BLE001
        return None
    return None


def known(repo=REPO):
    """지난 빌리 · 도우인 파일의 상세 줄 날짜 → {주소: 날짜} · 도우인 화제 제목 → 처음 본 날."""
    pub, first = {}, {}
    for f in sorted((repo / "data" / "market").glob("bilibili_2*.json")) + sorted((repo / "data" / "market").glob("douyin_2*.json")):
        day = re.search(r"(\d{4}-\d\d-\d\d)", f.name)
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for r in _rows(d):
            u = str(r["url"]).split("?")[0]
            p = _norm_date(r.get("published") or r.get("posted"))
            if p and r.get("posted_src") not in ("표지 올린 시각(추정)",):
                pub.setdefault(u, p)
            if re.search(r"douyin\.com/(hot|search)/", u) and day:
                t = str(r.get("title") or "")
                if t and (t not in first or day[1] < first[t]):
                    first[t] = day[1]
    return pub, first


def fill(obj, repo=REPO, log=print, max_head=500):
    cache = _load()
    pub, first = known(repo)
    n = {"영상 번호": 0, "게시물 코드": 0, "상세 줄": 0, "표지(추정)": 0, "화제 처음 본 날": 0}
    heads = 0
    for r in _rows(obj):
        u = str(r["url"]).split("?")[0]
        if re.search(r"douyin\.com/(hot|search)/", u):
            t = str(r.get("title") or "")
            if t and not r.get("first_seen"):
                r["first_seen"] = first.get(t) or (obj.get("date") or datetime.now(KST).strftime("%Y-%m-%d"))
                n["화제 처음 본 날"] += 1
            continue
        if r.get("posted") and r.get("posted_src"):
            continue
        p = _norm_date(r.get("posted") or r.get("published"), obj.get("date"))
        if p:
            r["posted"], r["posted_src"] = p, "화면 날짜"
            n["상세 줄"] += 1
            continue
        p, why = id_date(u)
        if p:
            r["posted"], r["posted_src"] = p, why
            n[why] += 1
            continue
        if u in pub:
            r["posted"], r["posted_src"] = pub[u], "화면 날짜(다른 날 읽음)"
            n["상세 줄"] += 1
            continue
        if "bilibili.com" in u and str(r.get("cover") or "").startswith("http"):  # data: 1칸 그림은 지연 읽기 자리표시(12/18) → 건너뜀
            if not cache.get(u) and heads < max_head:  # 못 얻은 것은 표지가 바뀌면 다시 시도
                cache[u] = _cover_date(r["cover"])
                heads += 1
                time.sleep(0.3)
            if cache.get(u):
                r["posted"], r["posted_src"] = cache[u], "표지 올린 시각(추정)"
                n["표지(추정)"] += 1
    CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    log(f"  올린 날: {', '.join(f'{k} {v}' for k, v in n.items() if v)}")
    return obj


if __name__ == "__main__":
    import sys
    for a in sys.argv[1:]:
        d = json.loads(Path(a).read_text(encoding="utf-8"))
        fill(d)
