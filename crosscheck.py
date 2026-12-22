#!/usr/bin/env python3
"""교차 검증 수집기: 공식 · 무료 · 키 없는 출처의 인기 목록을 하루 한 번 받아 data/crosscheck/<출처>.json 에 둔다.

    python3 crosscheck.py            # 오늘 아직 안 받은 출처만
    python3 crosscheck.py --force    # 오늘 받았어도 다시
    python3 crosscheck.py --only steam,anilist

출처(모두 공식 · 키 없음 · Apify 0 · 개인정보 없음):
  google_trends  Google Trends 공식 RSS 인기 검색어 (KR · US · JP · BR · GB)  trends.google.com/trending/rss
  steam          Steam 공식 Web API 최다 플레이 (ISteamChartsService) + 이름 (IStoreBrowseService)
  anilist        AniList 공식 GraphQL: 이번 주 트렌딩 · 방영 중 애니
                 → anilist_ip_candidates.json: IP 사전 후보(제목 여러 표기 · 별칭)
  netflix        Netflix 공식 Top 10 공개 파일(tudum/top10) 5개국 최신 주 · 영화/시리즈
  kym            Know Your Meme 공식 RSS 새 등재(Confirmed) 목록
SteamDB · FlixPatrol · IMDb 는 봇 확인으로 막혀 있어 쓰지 않는다(우회하지 않음).

파일 모양(모든 출처 같음):
  {"source", "label", "url", "fetched_at", "kind": ip|meme|search, "origin", …,
   "items": [{"rank", "name", "url", "region"?, "aliases"?, "extra"?}]}
한 출처가 실패해도 나머지는 저장하고, 실패한 출처의 기존 파일은 그대로 둔다. 종료 코드는 늘 0(경고만 출력).
"""
import argparse
import csv
import io
import json
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9))
OUT = Path(__file__).resolve().parent / "data" / "crosscheck"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
REGIONS = ["KR", "US", "JP", "BR", "GB"]
TIMEOUT = 60


def get(url, data=None, headers=None):
    h = {"User-Agent": UA, "Accept-Language": "en-US,en;q=0.8"}
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=h)
    return urllib.request.urlopen(req, timeout=TIMEOUT)


def now():
    return datetime.now(KST).isoformat(timespec="seconds")


META = {  # 화면용: 이름 · 공식 출처 페이지 · 종류(ip | meme | search)
    "google_trends": ("Google 인기 검색어", "https://trends.google.com/trending", "search"),
    "steam": ("Steam 최다 플레이", "https://store.steampowered.com/charts/mostplayed", "ip"),
    "anilist": ("AniList 방영 중 트렌딩", "https://anilist.co/search/anime/trending", "ip"),
    "anilist_ip_candidates": ("AniList IP 사전 후보", "https://anilist.co/search/anime/trending", "ip"),
    "netflix": ("Netflix 주간 Top 10", "https://www.netflix.com/tudum/top10", "ip"),
    "kym": ("Know Your Meme 새 등재", "https://knowyourmeme.com/memes", "meme"),
}


def save(name, items, origin=None, **meta):
    OUT.mkdir(parents=True, exist_ok=True)
    label, url, kind = META[name]
    doc = {"source": name, "label": label, "url": url, "fetched_at": now(), "kind": kind,
           "origin": origin, **meta, "items": items}
    p = OUT / f"{name}.json"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)
    return len(items)


def fetched_today(name):
    p = OUT / f"{name}.json"
    try:
        at = json.loads(p.read_text(encoding="utf-8"))["fetched_at"]
        return datetime.fromisoformat(at).astimezone(KST).date() == datetime.now(KST).date()
    except (OSError, ValueError, KeyError):
        return False


# 1) Google Trends 공식 RSS -------------------------------------------------
HT = "{https://trends.google.com/trending/rss}"


def google_trends():
    items, bad = [], []
    for geo in REGIONS:
        try:
            with get(f"https://trends.google.com/trending/rss?geo={geo}") as r:
                root = ET.fromstring(r.read())
        except Exception as e:  # noqa: BLE001 — 한 나라 실패는 건너뛴다
            bad.append(f"{geo}:{type(e).__name__}")
            continue
        for i, it in enumerate(root.iter("item"), 1):
            name = (it.findtext("title") or "").strip()
            if not name:
                continue
            news = [{"title": (n.findtext(f"{HT}news_item_title") or "").strip(),
                     "url": (n.findtext(f"{HT}news_item_url") or "").strip(),
                     "source": (n.findtext(f"{HT}news_item_source") or "").strip()}
                    for n in it.findall(f"{HT}news_item")][:2]
            items.append({"rank": i, "name": name, "region": geo,
                          "url": "https://trends.google.com/trending?geo=" + geo,
                          "extra": {"traffic": it.findtext(f"{HT}approx_traffic"),
                                    "started": it.findtext("pubDate"),
                                    "news": [n for n in news if n["url"].startswith("https://")]}})
    if not items:
        raise RuntimeError("모든 나라 실패 " + ",".join(bad))
    return save("google_trends", items, "Google Trends RSS", failed_regions=bad)


# 2) Steam 공식 Web API -----------------------------------------------------
def steam(top=100):
    with get("https://api.steampowered.com/ISteamChartsService/GetMostPlayedGames/v1/") as r:
        res = json.load(r)["response"]
    ranks = res["ranks"][:top]
    names = {}
    for i in range(0, len(ranks), 50):  # 이름은 50개씩 한 번에
        q = {"ids": [{"appid": x["appid"]} for x in ranks[i:i + 50]],
             "context": {"language": "english", "country_code": "US"}}
        url = ("https://api.steampowered.com/IStoreBrowseService/GetItems/v1/?input_json="
               + urllib.parse.quote(json.dumps(q, separators=(",", ":"))))
        try:
            with get(url) as r:
                for s in json.load(r)["response"].get("store_items", []):
                    if s.get("name"):
                        names[s["appid"]] = s["name"]
        except Exception as e:  # noqa: BLE001 — 이름이 없어도 순위는 남긴다
            print("  경고: Steam 이름 받기 실패", type(e).__name__)
    items = [{"rank": x["rank"], "name": names.get(x["appid"], f"app {x['appid']}"),
              "url": f"https://store.steampowered.com/app/{x['appid']}/",
              "extra": {"appid": x["appid"], "peak_in_game": x.get("peak_in_game"),
                        "last_week_rank": x.get("last_week_rank")}} for x in ranks]
    rollup = res.get("rollup_date")
    return save("steam", items, "Steam Most Played (official API)",
                rollup_date=datetime.fromtimestamp(rollup, timezone.utc).date().isoformat() if rollup else None)


# 3) AniList 공식 GraphQL ---------------------------------------------------
ANI_Q = """query($page:Int){Page(page:$page,perPage:50){media(type:ANIME,sort:TRENDING_DESC,status:RELEASING,isAdult:false){
 id siteUrl trending popularity averageScore format episodes season seasonYear
 title{romaji english native} synonyms genres startDate{year month day}
 nextAiringEpisode{episode airingAt} }}}"""


def anilist():
    body = json.dumps({"query": ANI_Q, "variables": {"page": 1}}).encode()
    with get("https://graphql.anilist.co", data=body,
             headers={"Content-Type": "application/json", "Accept": "application/json"}) as r:
        media = json.load(r)["data"]["Page"]["media"]
    items, cands = [], []
    for i, m in enumerate(media, 1):
        t = m["title"]
        name = t.get("english") or t.get("romaji") or t.get("native")
        sd = m.get("startDate") or {}
        aliases = [x for x in [t.get("english"), t.get("romaji"), t.get("native"), *(m.get("synonyms") or [])] if x]
        aliases = [x for x in dict.fromkeys(aliases) if x != name][:8]
        items.append({"rank": i, "name": name, "url": m["siteUrl"], "aliases": aliases,
                      "extra": {"id": m["id"], "romaji": t.get("romaji"), "native": t.get("native"),
                                "trending": m.get("trending"), "popularity": m.get("popularity"),
                                "score": m.get("averageScore"), "format": m.get("format"),
                                "genres": m.get("genres"), "airing": True,
                                "next_episode": (m.get("nextAiringEpisode") or {}).get("episode"),
                                "season": f"{m.get('season') or ''} {m.get('seasonYear') or ''}".strip()}})
        cands.append({"rank": i, "name": name, "url": m["siteUrl"], "aliases": aliases,
                      "extra": {"started": "-".join(str(sd[k]) for k in ("year", "month", "day") if sd.get(k)),
                                "popularity": m.get("popularity")}})
    save("anilist_ip_candidates", cands, "AniList GraphQL (IP 사전 후보 · 방영 중 트렌딩)")
    return save("anilist", items, "AniList GraphQL (trending · releasing)")


# 4) Netflix 공식 Top 10 ----------------------------------------------------
NF = "https://www.netflix.com/tudum/top10/data/"


def netflix():
    with get(NF + "all-weeks-global.tsv") as r:  # 약 1MB: 최신 주만 먼저 확인
        rows = list(csv.DictReader(io.TextIOWrapper(r, encoding="utf-8"), delimiter="\t"))
    week = max(x["week"] for x in rows)
    old = OUT / "netflix.json"
    try:
        prev = json.loads(old.read_text(encoding="utf-8"))
        if prev.get("week") == week and prev.get("items"):
            print("  Netflix: 새 주 없음(", week, ") · 큰 파일 받지 않고 확인 시각만 갱신")
            return save("netflix", prev["items"], "Netflix Top 10 (official tudum files)", week=week)
    except (OSError, ValueError):
        pass
    items = [{"rank": int(x["weekly_rank"]), "name": x["show_title"], "region": "GLOBAL",
              "url": "https://www.netflix.com/tudum/top10",
              "extra": {"category": x["category"], "season": None if x["season_title"] in ("", "N/A") else x["season_title"],
                        "weeks": int(x["cumulative_weeks_in_top_10"] or 0), "views": x.get("weekly_views")}}
             for x in rows if x["week"] == week]
    want = set(REGIONS)
    with get(NF + "all-weeks-countries.tsv") as r:  # 약 33MB: 새 주가 나온 날(주 1회)만
        for x in csv.DictReader(io.TextIOWrapper(r, encoding="utf-8"), delimiter="\t"):
            if x["week"] == week and x["country_iso2"] in want:
                items.append({"rank": int(x["weekly_rank"]), "name": x["show_title"], "region": x["country_iso2"],
                              "url": "https://www.netflix.com/tudum/top10/" + x["country_name"].lower().replace(" ", "-"),
                              "extra": {"category": x["category"],
                                        "season": None if x["season_title"] in ("", "N/A") else x["season_title"],
                                        "weeks": int(x["cumulative_weeks_in_top_10"] or 0)}})
    return save("netflix", items, "Netflix Top 10 (official tudum files)", week=week)


# 5) Know Your Meme 공식 RSS ------------------------------------------------
def kym():
    with get("https://knowyourmeme.com/memes.rss") as r:
        root = ET.fromstring(r.read())
    items = []
    for i, it in enumerate(root.iter("item"), 1):
        link = (it.findtext("link") or "").strip()
        if not link.startswith("https://knowyourmeme.com/"):
            continue
        items.append({"rank": i, "name": (it.findtext("title") or "").strip(), "url": link,
                      "extra": {"added": it.findtext("pubDate"), "list": "new_confirmed"}})
    return save("kym", items, "Know Your Meme RSS (new confirmed entries)")


SOURCES = {"google_trends": google_trends, "steam": steam, "anilist": anilist, "netflix": netflix, "kym": kym}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    names = [n for n in (a.only.split(",") if a.only else SOURCES) if n in SOURCES]
    for n in names:
        if not a.force and fetched_today(n):
            print(f"{n}: 오늘 이미 받음 · 건너뜀")
            continue
        try:
            got = SOURCES[n]()
            print(f"{n}: {got if got is not None else '변화 없음'}")
        except Exception as e:  # noqa: BLE001 — 실패해도 다른 출처 · 기존 파일은 그대로
            print(f"경고: {n} 실패 ({type(e).__name__}: {str(e)[:150]}) · 기존 파일 유지")
    return 0


if __name__ == "__main__":
    sys.exit(main())
