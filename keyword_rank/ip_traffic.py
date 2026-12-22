"""IP 트래픽 점수(12/21 총괄 일감 · 비용 0 · 키 없음): 위키백과 조회수 공식 API + (되는 게임만) Steam 동시 접속자.
- IP 사전 이름 → 위키백과 문서: `ip_wiki.json`(처음 한 번 영어 제목 → 한국어 · 일본어는 langlinks 로 찾음 · 안 찾아지면 검색 첫 결과 + resolved_by="search" · 사람 눈으로 확인 가능)
- 조회수: 문서 · 언어별 일 조회수(user) 36일 → 언어를 합쳐 일별 합계. ratio = 이번 7일 합 ÷ 직전 28일 평균의 7일치 · score = 이번 7일 합의 IP 안 순위 백분위(0~100) · series7 = 최근 7일 일별
- 안 되는 IP 는 칸을 비우고 이유(missing_reason)를 남김(지어내지 않음). 요청 헤더는 일반 이름만.
- 결과 data/market/ip_traffic.json. python3 ip_traffic.py [--push]"""
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
REPO = Path.home() / "trend-explain-repo"
M = REPO / "data" / "market"
WIKI = HERE / "ip_wiki.json"
UA = "trend-research-bot/1.0"
EN = {
    "GTA 6 / GTA": "Grand Theft Auto VI", "Marvel Rivals": "Marvel Rivals", "Fortnite": "Fortnite", "Roblox": "Roblox",
    "Minecraft": "Minecraft", "Brawl Stars": "Brawl Stars", "VALORANT": "Valorant",
    "League of Legends: Wild Rift": "League of Legends: Wild Rift", "Honor of Kings": "Honor of Kings", "Azur Lane": "Azur Lane",
    "Blue Archive": "Blue Archive", "NIKKE": "Goddess of Victory: Nikke", "Arknights": "Arknights", "Delta Force": "Delta Force (2025 video game)",
    "PUBG": "PUBG: Battlegrounds", "Phantom Blade Zero": "Phantom Blade Zero", "Arena of Valor (RoV)": "Arena of Valor",
    "eFootball": "EFootball", "Sky: Children of the Light": "Sky: Children of the Light", "Dragon Quest": "Dragon Quest",
    "Monster Hunter": "Monster Hunter", "The Legend of Zelda": "The Legend of Zelda", "Aikatsu!": "Aikatsu!", "Pokémon": "Pokémon",
    "SPY×FAMILY": "Spy × Family", "약사의 혼잣말": "The Apothecary Diaries", "주술회전": "Jujutsu Kaisen",
    "귀멸의 칼날": "Demon Slayer: Kimetsu no Yaiba", "나루토": "Naruto", "원피스": "One Piece", "하이큐!!": "Haikyu!!",
    "블루 록": "Blue Lock", "나 혼자만 레벨업": "Solo Leveling", "헌터×헌터": "Hunter × Hunter", "도쿄 리벤저스": "Tokyo Revengers",
    "Spider-Man": "Spider-Man", "Godzilla": "Godzilla", "The Hunger Games": "The Hunger Games", "Wicked": "Wicked (musical)",
    "Zootopia": "Zootopia", "Stranger Things": "Stranger Things", "KPop Demon Hunters": "KPop Demon Hunters", "Harry Potter": "Harry Potter",
    "Star Wars": "Star Wars", "Toy Story": "Toy Story", "Chiikawa": "Chiikawa", "Sanrio": "Sanrio", "Labubu": "Labubu",
    "Jellycat": "Jellycat", "LEGO": "Lego", "Elf on the Shelf": "The Elf on the Shelf", "aespa": "Aespa", "BIGBANG": "BigBang (South Korean band)",
    "MAMA": "Mnet Asian Music Awards", "WWE": "WWE", "紅白歌合戦": "Kōhaku Uta Gassen", "Garena Free Fire": "Free Fire",
    "Mobile Legends: Bang Bang": "Mobile Legends: Bang Bang", "Genshin Impact": "Genshin Impact", "League of Legends": "League of Legends",
    "Honkai: Star Rail": "Honkai: Star Rail", "Overwatch 2": "Overwatch 2", "Wuthering Waves": "Wuthering Waves",
    "Zenless Zone Zero": "Zenless Zone Zero", "Red Dead Redemption 2": "Red Dead Redemption 2", "Undertale": "Undertale",
    "BeamNG.drive": "BeamNG.drive", "Team Fortress 2": "Team Fortress 2", "Dying Light": "Dying Light",
    "The Elder Scrolls Online": "The Elder Scrolls Online", "Five Nights at Freddy's": "Five Nights at Freddy's",
    "Fallout": "Fallout (franchise)", "Garfield": "Garfield", "Petit Planet": "",
}
# Steam 동시 접속자: IP 이름 → (appid, 게임 이름). 이름과 appid 가 깔끔하게 맞는 것만(Roblox · Minecraft 등 Steam 에 없는 것은 비움)
STEAM = {"Marvel Rivals": (2767030, "Marvel Rivals"), "PUBG": (578080, "PUBG: BATTLEGROUNDS"), "Delta Force": (2507950, "Delta Force"),
         "Overwatch 2": (2357570, "Overwatch 2"), "Team Fortress 2": (440, "Team Fortress 2"), "BeamNG.drive": (284160, "BeamNG.drive"),
         "Undertale": (391540, "Undertale"), "Red Dead Redemption 2": (1174180, "Red Dead Redemption 2"),
         "The Elder Scrolls Online": (306130, "The Elder Scrolls Online"), "Monster Hunter": (2246340, "Monster Hunter Wilds")}


def get(url, tries=4):
    for k in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=20) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if e.code == 429:
                time.sleep(5 * (k + 1))
            else:
                time.sleep(2 * (k + 1))
        except (urllib.error.URLError, TimeoutError, ValueError, OSError):
            time.sleep(2 * (k + 1))
    return None


def resolve(en):
    """영어 제목 → {en, ko, ja, resolved_by}. 못 찾으면 {}"""
    q = urllib.parse.urlencode({"action": "query", "format": "json", "titles": en, "redirects": 1, "prop": "langlinks", "lllimit": 500})
    d = get(f"https://en.wikipedia.org/w/api.php?{q}")
    page = next(iter(((d or {}).get("query") or {}).get("pages", {}).values()), None)
    by = "title"
    if not page or "missing" in page:
        s = get("https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode({"action": "query", "format": "json", "list": "search", "srsearch": en, "srlimit": 1}))
        hit = (((s or {}).get("query") or {}).get("search") or [None])[0]
        if not hit:
            return {}
        q = urllib.parse.urlencode({"action": "query", "format": "json", "titles": hit["title"], "redirects": 1, "prop": "langlinks", "lllimit": 500})
        d = get(f"https://en.wikipedia.org/w/api.php?{q}")
        page = next(iter(((d or {}).get("query") or {}).get("pages", {}).values()), None)
        by = "search"
        if not page or "missing" in page:
            return {}
    out = {"en": page["title"], "resolved_by": by}
    for l in page.get("langlinks") or []:
        if l.get("lang") in ("ko", "ja"):
            out[l["lang"]] = l.get("*") or l.get("title")
    return out


def daily(lang, title, start, end):
    t = urllib.parse.quote(title.replace(" ", "_"), safe="")
    d = get(f"https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/{lang}.wikipedia/all-access/user/{t}/daily/{start:%Y%m%d}/{end:%Y%m%d}")
    return {x["timestamp"][:8]: x["views"] for x in (d or {}).get("items", [])}


def steam_now(appid):
    d = get(f"https://api.steampowered.com/ISteamUserStats/GetNumberOfCurrentPlayersForGame/v1/?appid={appid}")
    r = (d or {}).get("response") or {}
    return r.get("player_count") if r.get("result") == 1 else None


def run(push=False):
    import weekly_brief as w
    _f, cat = w.ip_finder()
    names = sorted(cat)
    try:
        wiki = json.loads(WIKI.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        wiki = {}
    for n in names:
        if n not in wiki or (not wiki[n].get("en") and EN.get(n)):  # 못 찾은 것(일시 실패일 수 있음)은 다음 회차에 다시
            en = EN.get(n)
            wiki[n] = ({"missing_reason": "위키백과에 맞는 문서 없음(게임이 아직 나오기 전이거나 작은 모바일 게임)"} if en == "" else resolve(en) if en else {"missing_reason": "문서 이름을 정하지 않음"})
            if en and not wiki[n]:
                wiki[n] = {"missing_reason": f"위키백과에서 '{en}' 문서를 못 찾음"}
            time.sleep(0.3)
    WIKI.write_text(json.dumps(wiki, ensure_ascii=False, indent=1), encoding="utf-8")
    end = date.today() - timedelta(days=1)  # 어제까지(오늘은 아직 집계 중)
    start = end - timedelta(days=34)
    days = [(start + timedelta(days=i)).strftime("%Y%m%d") for i in range(35)]
    res = {}
    for n in names:
        wk = wiki.get(n) or {}
        tot, got = {d: 0 for d in days}, []
        for lang in ("en", "ko", "ja"):
            if wk.get(lang):
                series = daily(lang, wk[lang], start, end)
                time.sleep(0.15)
                if series:
                    got.append(lang)
                    for d, v in series.items():
                        if d in tot:
                            tot[d] += v
        if not got:
            res[n] = {"missing_reason": wk.get("missing_reason") or "위키백과 조회수를 못 읽음"}
            continue
        last7 = [tot[d] for d in days[-7:]]
        prev28 = [tot[d] for d in days[-35:-7]]
        base = sum(prev28) / 4 if prev28 else 0
        res[n] = {"sum7": sum(last7), "ratio": round(sum(last7) / base, 2) if base else None, "series7": last7, "langs": got}
    sums = sorted(v["sum7"] for v in res.values() if "sum7" in v)
    for v in res.values():
        if "sum7" in v:
            v["score"] = round(100 * sum(1 for x in sums if x <= v["sum7"]) / len(sums)) if sums else None
    for n, (appid, gname) in STEAM.items():
        c = steam_now(appid)
        if c is not None and n in res:
            res[n].update(players_now=c, players_game=gname)
        time.sleep(0.2)
    out = {"version": 1, "updated": datetime.now().isoformat(timespec="minutes"), "through": str(end),
           "basis": "위키백과 문서 조회수(영어 · 한국어 · 일본어 합) · ratio = 이번 7일 ÷ 직전 4주 평균의 7일치 · score = 이번 7일 조회수의 IP 안 순위 백분위(0~100) · series7 = 최근 7일 일별 · players_now = Steam 동시 접속자(되는 게임만)",
           "ips": {n: {k: v for k, v in r.items() if k != "sum7"} | ({"views_7d": r["sum7"]} if "sum7" in r else {}) for n, r in res.items()}}
    p = M / "ip_traffic.json"
    old = {}
    try:
        old = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    if {k: v for k, v in old.items() if k != "updated"} != {k: v for k, v in out.items() if k != "updated"}:
        p.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        return ["data/market/ip_traffic.json"], out
    return [], out


if __name__ == "__main__":
    ch, out = run()
    ok = [n for n, v in out["ips"].items() if "score" in v]
    print(ch, f"위키 조회 {len(ok)}/{len(out['ips'])}", {n: v["missing_reason"] for n, v in out["ips"].items() if "missing_reason" in v})
