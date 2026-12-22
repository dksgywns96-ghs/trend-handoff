#!/usr/bin/env python3
"""유행 IP 보조 자료 (무료 · 키 없음 · 통합 4단계) — 실패해도 기존 파일을 그대로 두고 0으로 끝난다.

    python3 wiki_ip.py

1) 별칭 캐시 rules/ip_aliases.json: IP 사전(rules/ip_dict.json)에 새 IP 가 생겼을 때만 위키데이터에서
   영어 · 일본어 · 한국어 이름과 별칭, 위키백과 문서 제목을 찾아 저장한다. 이미 있는 IP 는 다시 부르지 않는다.
   잘못 찾았으면 그 IP 의 "qid" 를 null 로 바꾸면 별칭을 쓰지 않고 다시 찾지도 않는다.
   별칭 몇 개만 빼려면 그 IP 에 "skip": ["빼고 싶은 이름", ...] 을 넣는다(다시 조회해도 남는다).
2) 조회수 data/wiki_pageviews.json: 하루 한 번, IP 마다 위키백과 문서 하나의 최근 14일 조회수(Wikimedia Pageviews API).
   이미 오늘 받았으면 다시 부르지 않는다. 호출 수 = 사전의 IP 수(수십 회).
User-Agent 는 일반 이름만 쓴다(개인정보 없음).
"""
import json
import re
import urllib.error
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
DICT = HERE / "rules" / "ip_dict.json"
ALIASES = HERE / "rules" / "ip_aliases.json"
VIEWS = HERE / "data" / "wiki_pageviews.json"
UA = "TrendDashboardBot/1.0 (internal trend dashboard; python-urllib)"
LANGS = ["en", "ja", "ko"]
KST = timezone(timedelta(hours=9))


GAP_SEC = 1.5  # 요청 사이 간격 (Wikimedia 요청 한도 지키기)
MAX_NEW_PER_RUN = 20  # 한 번에 새로 찾는 IP 수 (나머지는 다음 실행에)


class RateLimited(Exception):
    pass


def get(url):
    """천천히 부르고, 429(요청 많음)면 한 번만 기다렸다 다시. 또 429면 이번 실행은 멈춘다."""
    for attempt in range(2):
        time.sleep(GAP_SEC)
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code != 429:
                raise
            if attempt == 0:
                time.sleep(int(e.headers.get("Retry-After") or 0) or 30)
    raise RateLimited("Wikimedia 요청 한도(429) - 다음 실행에 이어서")


def lang_of(text):
    if re.search(r"[가-힣]", text):
        return "ko"
    if re.search(r"[぀-ヿ一-鿿]", text):
        return "ja"
    return "en"


def find_entity(name):
    term = name.split(" / ")[0].split(" (")[0].strip()
    lang = lang_of(term)
    q = urllib.parse.urlencode({"action": "wbsearchentities", "search": term, "language": lang, "uselang": lang,
                                "type": "item", "limit": 1, "format": "json"})
    hits = get("https://www.wikidata.org/w/api.php?" + q).get("search") or []
    if not hits:
        return {"qid": None, "search": term}
    qid = hits[0]["id"]
    q = urllib.parse.urlencode({"action": "wbgetentities", "ids": qid, "props": "labels|aliases|sitelinks|descriptions",
                                "languages": "|".join(LANGS), "sitefilter": "|".join(l + "wiki" for l in LANGS), "format": "json"})
    e = get("https://www.wikidata.org/w/api.php?" + q)["entities"][qid]
    names = []
    for l in LANGS:
        if l in e.get("labels", {}):
            names.append(e["labels"][l]["value"])
        names += [a["value"] for a in e.get("aliases", {}).get(l, [])]
    return {"qid": qid, "search": term, "desc": (e.get("descriptions", {}).get("en") or {}).get("value"),
            "names": list(dict.fromkeys(names)),
            "wiki": {l: e["sitelinks"][l + "wiki"]["title"] for l in LANGS if l + "wiki" in e.get("sitelinks", {})}}


def update_aliases(dictionary):
    cache = json.loads(ALIASES.read_text(encoding="utf-8")) if ALIASES.exists() else {}
    new = [d["name"] for d in dictionary if d["name"] not in cache][:MAX_NEW_PER_RUN]
    done = 0
    for name in new:
        try:
            cache[name] = find_entity(name)
            done += 1
            print(f"  별칭 찾음 {name}: {cache[name].get('qid')} {cache[name].get('desc') or ''}")
        except RateLimited as e:
            print(f"  {e}")
            break
        except Exception as e:  # 다음 실행에 다시 시도
            print(f"  별칭 실패 {name}: {type(e).__name__}")
    if done:
        ALIASES.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"별칭 캐시: IP {len(cache)}개 (이번에 새로 찾음 {done}개)")
    return cache


def update_views(cache):
    today = datetime.now(KST).date().isoformat()
    old = json.loads(VIEWS.read_text(encoding="utf-8")) if VIEWS.exists() else {}
    if old.get("at") == today:
        print("위키 조회수: 오늘 이미 받음")
        return
    end = datetime.now(timezone.utc).date() - timedelta(days=1)
    start = end - timedelta(days=13)
    out, calls = {}, 0
    for name, e in cache.items():
        wiki = (e or {}).get("wiki") or {}
        if not e or not e.get("qid") or not wiki:
            continue
        lang = "en" if "en" in wiki else next(iter(wiki))
        art = urllib.parse.quote(wiki[lang].replace(" ", "_"), safe="")
        url = (f"https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/{lang}.wikipedia/all-access/user/"
               f"{art}/daily/{start:%Y%m%d}00/{end:%Y%m%d}00")
        calls += 1
        try:
            daily = [i["views"] for i in get(url).get("items", [])]
        except RateLimited as x:
            print(f"  {x}")
            break
        except Exception as x:
            print(f"  조회수 실패 {name}: {type(x).__name__}")
            continue
        if len(daily) < 14:
            continue
        prev7, last7 = sum(daily[:7]), sum(daily[7:])
        out[name] = {"lang": lang, "title": wiki[lang], "last7": last7, "prev7": prev7, "daily": daily}
    if out and len(out) >= len(old.get("ip", {})) // 2:  # 대부분 실패한 날은 어제 것을 둔다
        VIEWS.write_text(json.dumps({"at": today, "end": end.isoformat(), "ip": out}, ensure_ascii=False), encoding="utf-8")
    print(f"위키 조회수: {len(out)}개 저장 (호출 {calls}회 · {start}~{end})")


def main():
    try:
        dictionary = json.loads(DICT.read_text(encoding="utf-8"))
        cache = update_aliases(dictionary)
        update_views({d["name"]: cache.get(d["name"]) for d in dictionary})
    except Exception as e:  # 보조 자료라 실패해도 수집 · 배포를 막지 않는다
        print(f"위키 자료 갱신 실패(기존 파일 유지): {type(e).__name__}: {e}"[:300])
    return 0


if __name__ == "__main__":
    sys.exit(main())
