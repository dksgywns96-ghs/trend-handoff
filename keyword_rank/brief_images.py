#!/usr/bin/env python3
"""주간 브리프 대표 그림(총괄 지시 · 사용자 지시 2026-12-08 '웹에 이미 관련 이미지가 많은 요소는 대표 이미지로').

IP · 태그 · 밈 · 음원 이름 하나로 대표 그림을 찾는다. 비용 0 · 키 · 가입 없는 곳만 · 구글 이미지 · 나무위키 긁기 안 함.
찾는 순서
 1) keyword_rank/brief_image_override.json  {"이름": "그림 주소"}  (사람이 정해 두는 칸 · 틀린 그림 바꿀 때)
 2) 위키백과 REST page/summary (ko → en → ja · 제목이 정확하지 않으면 그 위키의 검색으로 가장 맞는 제목 하나)
 3) 위키데이터 그 항목의 P18(그림) · P154(로고) → Commons
 4) 게임이면 Steam 상점 검색(키 없음)의 header 그림
 5) 음원 · 앨범이면 iTunes Search(키 없음) artwork 600x600(영화 검색은 결과가 0이라 안 씀 · 12/8 시험)
받은 그림은 대시보드 저장소 data/market/brief_thumbs/ip/<이름 해시>.jpg(긴 변 320)에 주를 넘어 다시 쓰고(한 번 받은 이름은 다시 안 받음),
brief_thumbs/ip/출처.json 에 {이름: {src, from, url, date}} 를 적는다. 못 찾은 이름은 3일 동안 다시 묻지 않는다.
"""
import hashlib
import json
import re
import sys
import urllib.parse
import urllib.request
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = Path.home() / "trend-explain-repo"
DIR = REPO / "data" / "market" / "brief_thumbs" / "ip"
SRC = DIR / "출처.json"
OVERRIDE = HERE / "brief_image_override.json"
UA = "ghs-trend-brief/1.0 (weekly brief image lookup; contact via repo)"
ALIASES = {"gta 6": "Grand Theft Auto VI", "gta": "Grand Theft Auto VI", "gta vi": "Grand Theft Auto VI"}
LABEL = {"override": "직접 지정", "wikipedia": "위키백과", "wikidata": "위키데이터 · Commons", "steam": "Steam",
         "itunes": "Apple iTunes"}


def _get(url, timeout=15):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read(2_000_000))
    except Exception:  # noqa: BLE001
        return None


def fetch(url, timeout=20):
    """그림 받기 · 위키미디어는 도구 이름 User-Agent 를 바람(브라우저 흉내 UA 는 막힐 때가 있음)."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "image/*"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(5_000_000)
        return body if len(body) > 800 else None
    except Exception:  # noqa: BLE001
        return None


def clean_name(name):
    """'GTA 6 / GTA' → 'GTA 6' · '100 days (100일 생존 시리즈)' → '100 days' · '#tag (뜻)' → 'tag'."""
    n = str(name or "").split(" / ")[0]
    n = re.sub(r"\s*[(（].*?[)）]\s*", " ", n).strip().lstrip("#").strip()
    return ALIASES.get(n.lower(), n)


def key_of(name):
    return hashlib.sha1(clean_name(name).lower().encode()).hexdigest()[:16]


def _wiki(name, search=True):
    qids = []
    for lang in ("ko", "en", "ja"):
        base = f"https://{lang}.wikipedia.org"
        s = _get(f"{base}/api/rest_v1/page/summary/{urllib.parse.quote(name.replace(' ', '_'))}")
        if not s or s.get("type") in (None, "disambiguation") or "title" not in s:
            if not search:
                continue
            q = _get(f"{base}/w/api.php?action=query&list=search&format=json&srlimit=1&srsearch={urllib.parse.quote(name)}")
            hits = ((q or {}).get("query") or {}).get("search") or []
            if not hits:
                continue
            s = _get(f"{base}/api/rest_v1/page/summary/{urllib.parse.quote(hits[0]['title'].replace(' ', '_'))}")
            if not s or s.get("type") == "disambiguation":
                continue
        page = ((s.get("content_urls") or {}).get("desktop") or {}).get("page")
        img = (s.get("thumbnail") or {}).get("source") or (s.get("originalimage") or {}).get("source") or ""  # 작은 그림 먼저(원본은 수 MB)
        if img:
            return img, "wikipedia", page
        if s.get("wikibase_item") and s["wikibase_item"] not in qids:
            qids.append(s["wikibase_item"])
    for qid in qids:  # 문서에 그림이 없으면 위키데이터 그림 · 로고
        e = _get(f"https://www.wikidata.org/wiki/Special:EntityData/{qid}.json")
        claims = (((e or {}).get("entities") or {}).get(qid) or {}).get("claims") or {}
        for prop in ("P18", "P154"):
            for c in claims.get(prop) or []:
                f = ((c.get("mainsnak") or {}).get("datavalue") or {}).get("value")
                if f:
                    return (f"https://commons.wikimedia.org/wiki/Special:FilePath/{urllib.parse.quote(f)}?width=640",
                            "wikidata", f"https://www.wikidata.org/wiki/{qid}")
    return None


def _steam(name):
    r = _get(f"https://store.steampowered.com/api/storesearch/?term={urllib.parse.quote(name)}&l=english&cc=kr")
    items = (r or {}).get("items") or []
    if not items:
        return None
    app = items[0].get("id")
    return (f"https://cdn.akamai.steamstatic.com/steam/apps/{app}/header.jpg", "steam",
            f"https://store.steampowered.com/app/{app}/") if app else None


def _itunes(name, entity):
    term = re.sub(r"\s+[—–-]\s+", " ", name)
    for cc in ("kr", "us"):
        r = _get(f"https://itunes.apple.com/search?term={urllib.parse.quote(term)}&entity={entity}&limit=1&country={cc}")
        res = (r or {}).get("results") or []
        if res and res[0].get("artworkUrl100"):
            return (res[0]["artworkUrl100"].replace("100x100", "600x600"), "itunes",
                    res[0].get("trackViewUrl") or res[0].get("collectionViewUrl"))
    return None


def _load(p, default):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return default


def rep_image(name, kind="ip", cat=None, log=print):
    """이름 → (data/market 기준 상대 경로, 출처 이름) 또는 None. kind: ip · tag · meme · sound."""
    sys.path.insert(0, str(HERE))
    from market_upload import fetch_image, save_small
    n = clean_name(name)
    if not n or len(n) < 2:
        return None
    k = key_of(name)
    out = DIR / f"{k}.jpg"
    src = _load(SRC, {})
    over = _load(OVERRIDE, {})
    o_url = over.get(name) or over.get(n)
    rec = src.get(n) or {}
    if out.exists() and not (o_url and rec.get("from") != "override"):
        return f"brief_thumbs/ip/{out.name}", LABEL.get(rec.get("from"), rec.get("from") or "")
    if rec.get("miss") and not o_url:
        try:
            if date.today() - date.fromisoformat(rec["miss"]) < timedelta(days=3):
                return None
        except ValueError:
            pass
    cands = []
    if o_url:
        cands.append((o_url, "override", o_url))
    if kind == "sound":
        cands.append(lambda: _itunes(n, "song"))
    else:
        cands.append(lambda: _wiki(n, search=(kind == "ip")))
        if cat == "게임" or kind == "ip":
            cands.append(lambda: _steam(n) if cat in (None, "게임") else None)
        if cat in ("음악",):
            cands.append(lambda: _itunes(n, "album"))
    for c in cands:
        got = c() if callable(c) else c
        if not got:
            continue
        url, frm, page = got
        body = fetch(url) or fetch_image(url)
        if not body:  # 잠깐 막힘(429 등)일 수 있어 한 번 더
            import time
            time.sleep(3)
            body = fetch(url)
        if body and save_small(body, out, 320):
            src[n] = {"src": url, "from": frm, "page": page, "date": date.today().isoformat()}
            DIR.mkdir(parents=True, exist_ok=True)
            SRC.write_text(json.dumps(src, ensure_ascii=False, indent=1) + "\n")
            log(f"  대표 그림 {n} ← {LABEL.get(frm, frm)}")
            return f"brief_thumbs/ip/{out.name}", LABEL.get(frm, frm)
    src[n] = {"miss": date.today().isoformat()}
    DIR.mkdir(parents=True, exist_ok=True)
    SRC.write_text(json.dumps(src, ensure_ascii=False, indent=1) + "\n")
    return None


if __name__ == "__main__":
    for a in sys.argv[1:]:
        print(a, rep_image(a))
