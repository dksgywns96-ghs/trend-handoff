"""유튜브 차트 '소식' 줄의 곡 · 가수 표지 → data/market/news_covers.json  {글자: "covers/….jpg"}  (12/15 · 비용 0 · iTunes Search)
글자 = 소식 글에 나오는 곡 이름(따옴표 안) 또는 가수 이름 그대로. 한 번에 새로 최대 40개 · 못 찾으면 7일 뒤 다시."""
import hashlib, json, re, sys, time, urllib.parse, urllib.request
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = Path.home() / "trend-explain-repo"
MARKET = REPO / "data" / "market"
CACHE = HERE / "history" / "news_covers_cache.json"
STORE = {"US": "us", "KR": "kr", "JP": "jp", "GB": "gb", "BR": "br", "IN": "in", "ID": "id"}
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/131.0"
sys.path.insert(0, str(HERE))
import music_mood  # noqa: E402


def jl(p, d):
    try:
        return json.loads(Path(p).read_text())
    except Exception:  # noqa: BLE001
        return d


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=20) as r:
        return r.read()


def targets():
    out = {}
    files = sorted(MARKET.glob("ytcharts_2*.json"))[-2:]
    for f in files:
        for n in jl(f, {}).get("news") or []:
            t, cc = n.get("text") or "", n.get("country") or "US"
            m = re.match(r'^(.+?)의 "(.+?)"', t)
            if m:
                out[m.group(2)] = (m.group(1), cc)
                continue
            m = re.match(r"^(.+?), (?:\d+위|\d+계단)", t)
            if m:
                out[m.group(1)] = ("", cc)
    return out


def find(name, artist, cc):
    base = re.sub(r"\s*\(feat\..*$", "", name).strip()
    first = re.split(r"\s*(?:&|,|·|–)\s*", re.sub(r"\(.*?\)", "", artist or ""))[0].strip()
    qs = [f"{base} {artist}".strip(), f"{base} {first}".strip(), base, first]
    for st in dict.fromkeys([STORE.get(cc, "us"), "us"]):
        for term in dict.fromkeys(q[:120] for q in qs if q):
            q = urllib.parse.urlencode({"term": term, "media": "music", "entity": "song", "limit": 8, "country": st})
            res = json.loads(get("https://itunes.apple.com/search?" + q)).get("results") or []
            time.sleep(3.2)
            wt, wa = music_mood.norm(base), music_mood.norm(first or name)
            for x in res:
                ta, tt = music_mood.norm(x.get("artistName") or ""), music_mood.norm(x.get("trackName") or "")
                if (wa and wa in ta) or (artist and wt and wt in tt):
                    return (x.get("artworkUrl100") or "").replace("100x100bb", "300x300bb")
    return None


def run(budget=40):
    cache, tried = jl(CACHE, {}), 0
    now = datetime.now()
    for name, (artist, cc) in targets().items():
        e = cache.get(name)
        if e and (e.get("img") or e.get("at", "") > (now - timedelta(days=7)).isoformat()):
            continue
        if tried >= budget:
            break
        tried += 1
        img = None
        try:
            u = find(name, artist, cc)
            if u:
                stem = f"nc_{hashlib.sha1(name.encode()).hexdigest()[:13]}"
                body = get(u)
                import market_upload as mu
                if mu.WEBP_ON.exists():
                    out = mu.save_cover(body, MARKET / "covers", stem, 300)
                else:  # 스위치 꺼짐: 지금처럼 받은 그대로
                    out = MARKET / "covers" / f"{stem}.jpg"
                    out.write_bytes(body)
                img = f"covers/{out.name}" if out else None
        except Exception as ex:  # noqa: BLE001
            print("멈춤", type(ex).__name__)
            break
        cache[name] = {"img": img, "at": now.isoformat(timespec="seconds")}
        time.sleep(3.2)
    CACHE.write_text(json.dumps(cache, ensure_ascii=False))
    got = {k: v["img"] for k, v in cache.items() if v.get("img") and (MARKET / v["img"]).exists()}
    p = MARKET / "news_covers.json"
    if jl(p, {}).get("items") != got:
        p.write_text(json.dumps({"updated": now.strftime("%Y-%m-%d %H:%M"), "items": got}, ensure_ascii=False, indent=1))
    return len(got), tried


if __name__ == "__main__":
    print(run())
