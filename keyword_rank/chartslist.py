#!/usr/bin/env python3
"""ChartsList 나라별 YouTube 쇼츠 순위 읽기(총괄 지시 2026-12-08 · 사용자 레퍼런스 12/7) · 맥 전용 · 비용 0 · API 0

- 읽는 쪽은 6쪽뿐: https://chartslist.com/youtube/shorts/{kr,us,jp,br,gb}/ + 전 세계 /youtube/shorts/ .
  다른 쪽(영상 상세 · 검색 · /serve.php)은 읽지 않는다. robots.txt: * = Crawl-delay 5 · /search/ · /serve.php 금지 → 요청 사이 GAP(10초).
- User-Agent 는 바깥 순위 읽기(collect_market.py · Vosscore)와 같은 값.
- 하루 1번: 맥 올리기 작업(market_upload.py)이 부르고, 그날 6개 파일이 다 있으면 바로 끝(0.1초).
- 페이지의 카드(a.sc)에서 순위 · 영상 id · 제목 · 채널 · 조회수('72.3M views') · 길이 · NEW/▲/▼ 를 읽어 위 TOP 개를
  `data/market/chartslist_youtube_shorts_<cc>_YYYY-MM-DD.json` 으로 쓴다(read_at = 우리가 읽은 시각 · data_through = 사이트 'Updated').
- 실패하면 지난 파일을 그대로 두고 `history/chartslist_status.json` 에 적는다(sources_status.json 의 fetch_errors 로 감).
형식: 루트 `자료형식_data_market.md`.
"""
import html
import json
import re
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = Path.home() / "trend-explain-repo"
STATUS = HERE / "history" / "chartslist_status.json"
KST = timezone(timedelta(hours=9))
BASE = "https://chartslist.com/youtube/shorts/"
PAGES = {"kr": "kr/", "us": "us/", "jp": "jp/", "br": "br/", "gb": "gb/", "global": ""}
GAP = 10  # 요청 사이(초) · robots Crawl-delay 5 의 두 배
TOP = 40
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")  # collect_market.py 와 같은 값
TEAM_RE = re.compile(r"^@?ghs", re.I)
FIELD_RE = re.compile(r"roblox|robux|anime|animation|animated|cartoon|minecraft|brookhaven|blox|애니|만화|로블록스|"
                      r"마인크래프트|アニメ|ロブロックス|マイクラ", re.I)


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,application/xhtml+xml",
                                               "Accept-Language": "en-US,en;q=0.9"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return r.read().decode("utf-8", "replace")


def num(text):
    """'72.3M views' · '950 views' · '1.2K' · '1B' → 정수(못 읽으면 None)."""
    m = re.search(r"([\d.,]+)\s*([KMB])?", str(text or ""), re.I)
    if not m:
        return None
    try:
        v = float(m[1].replace(",", ""))
    except ValueError:
        return None
    return int(round(v * {"K": 1e3, "M": 1e6, "B": 1e9, None: 1}[(m[2] or "").upper() or None]))


def text(s):
    return html.unescape(re.sub(r"<[^>]+>", "", s or "")).strip()


def parse(h, cc):
    """페이지 → (items, data_through). 카드가 없으면 ValueError(사이트 모양이 바뀜)."""
    cards = re.findall(r'<a class="sc" href="/youtube/video/([\w-]{11})/[^"]*">(.*?)</a>', h, re.S)
    if not cards:
        raise ValueError("카드 0개(사이트 모양이 바뀌었을 수 있음)")
    out = []
    for vid, body in cards:
        sp = {k: text(v) for k, v in re.findall(r'<span class="(sr|sd|new|up|down)"[^>]*>([^<]*)<', body)}
        mv = re.search(r'<span class="sv"[^>]*>\s*([\d.,]+\s*[KMB]?)\s*views?', body, re.I)
        title = text((re.search(r"<b>(.*?)</b>", body, re.S) or [None, ""])[1])
        ch = text((re.search(r"<small>(.*?)</small>", body, re.S) or [None, ""])[1])
        rank = num(sp.get("sr"))
        move = sp.get("new") or sp.get("up") or sp.get("down") or None
        change = None
        if sp.get("up"):
            change = num(sp["up"])
        elif sp.get("down"):
            change = -(num(sp["down"]) or 0)
        vt = mv[1].replace(" ", "") if mv else None
        out.append({"rank": rank, "id": vid, "url": f"https://www.youtube.com/shorts/{vid}", "title": title[:200],
                    "channel": ch or None, "views": num(vt) if vt else None, "views_text": vt,
                    "duration": sp.get("sd") or None, "move": move, "is_new": bool(sp.get("new")), "change": change,
                    "own": bool(ch and TEAM_RE.search(ch)), "field": bool(FIELD_RE.search(f"{title} {ch}"))})
    out.sort(key=lambda x: x["rank"] or 999)
    m = re.search(r"Updated (\d{4}-\d\d-\d\d \d\d:\d\d) UTC", h)
    dt = (datetime.strptime(m[1], "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc).astimezone(KST)
          .isoformat(timespec="minutes")) if m else None
    return out[:TOP], dt


def path_for(cc, day, repo=REPO):
    return repo / "data" / "market" / f"chartslist_youtube_shorts_{cc}_{day}.json"


SITE_UPDATE = (18, 20)  # 사이트는 09:15 UTC(18:15 KST) 갱신 → 18:20 뒤 그날 파일이 그 전 기준이면 한 번 더(총괄 승인 12/8)


def stale(path):
    """오늘 파일이 있는데 지금이 18:20 뒤이고 파일의 사이트 기준 시각이 오늘 18:15 전이면 True(하루 두 번째 읽기)."""
    now = datetime.now(KST)
    if (now.hour, now.minute) < SITE_UPDATE:
        return False
    try:
        d = json.loads(path.read_text())
        thr = datetime.fromisoformat(d.get("data_through") or "")
        last = datetime.fromisoformat(d.get("read_at") or "")
    except (OSError, ValueError, TypeError):
        return False
    today_update = now.replace(hour=18, minute=15, second=0, microsecond=0)
    # 사이트가 아직 안 바뀌었으면 1시간에 한 번만 다시 봄(30분 예비 실행마다 6쪽 읽지 않게)
    return thr < today_update and (now - last).total_seconds() >= 3600 and (last.hour, last.minute) < SITE_UPDATE or \
        (thr < today_update and (now - last).total_seconds() >= 3 * 3600)


def run(repo=REPO, log=print, force=False):
    """→ 새로 쓴 상대 경로 목록. 그날 파일이 다 있으면 아무것도 안 읽음."""
    day = datetime.now(KST).date().isoformat()
    todo = [cc for cc in PAGES if force or not path_for(cc, day, repo).exists() or stale(path_for(cc, day, repo))]
    if not todo:
        return []
    try:
        status = json.loads(STATUS.read_text())
    except (OSError, ValueError):
        status = {}
    wrote, first = [], True
    for cc in todo:
        if not first:
            time.sleep(GAP)
        first = False
        url = BASE + PAGES[cc]
        name = f"chartslist_youtube_shorts_{cc}"
        try:
            h = fetch(url)
            items, through = parse(h, cc)
            doc = {"source": "chartslist", "platform": "youtube", "kind": "shorts",
                   "country": "GLOBAL" if cc == "global" else cc.upper(), "page": url,
                   "read_at": datetime.now(KST).isoformat(timespec="minutes"), "data_through": through,
                   "window": "최근 7일 올라온 쇼츠 · 조회수 순(사이트 · YouTube API 값)", "count": len(items), "items": items}
            out = path_for(cc, day, repo)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n")
            wrote.append(f"data/market/{out.name}")
            status[name] = {"ok_at": doc["read_at"], "count": len(items), "error": None,
                            "error_at": (status.get(name) or {}).get("error_at")}
            log(f"  chartslist {cc}: {len(items)}개 · 사이트 기준 {through}")
        except Exception as e:  # noqa: BLE001 — 지난 파일은 그대로 둠
            err = f"{type(e).__name__}: {str(e)[:120]}"
            status[name] = {**(status.get(name) or {}), "error": err,
                            "error_at": datetime.now(KST).isoformat(timespec="minutes")}
            log(f"  chartslist {cc} 실패: {err}")
    STATUS.parent.mkdir(exist_ok=True)
    STATUS.write_text(json.dumps(status, ensure_ascii=False, indent=1) + "\n")
    return wrote


if __name__ == "__main__":
    if "--parse" in sys.argv:  # 시험: 저장한 html 을 읽어 보여 주기만(요청 안 함)
        items, through = parse(Path(sys.argv[-1]).read_text(), "kr")
        print(through, len(items))
        for x in items[:5]:
            print(x)
    else:
        print(run(force="--force" in sys.argv))
