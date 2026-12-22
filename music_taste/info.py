#!/usr/bin/env python3
"""🎵 곡마다 '음악 정보' 칸 만들기(비용 0 · recommend.py 끝에서 불림 · 따로 돌려도 됨).

정보 칸 = 한 줄 요약(summary) + 사실 카드(facts) + 출처(sources) — 대시보드 창 '정보 칸 A안'과 같은 칸 이름.
- 사실은 무료 공개 자료에서만: iTunes(lookup · 앨범 · 길이 · 발매일 · 장르) · MusicBrainz(처음 발매 · 길이 · 있는지 확인)
  · 위키백과 요약(가수 · 곡 문서 · 영어/한국어/일본어). 키 없는 공개 API만 · 요청 간격 지킴 · 로그인 · 유료 X.
- 한 줄 요약은 맥 `claude -p` 가 받은 사실 · 위키 글만 보고 써요. 받은 글에 없는 내용은 쓰지 않게 하고,
  출처가 없으면 `summary_est: true`('추정').
- 모르는 칸은 비워 둬요(지어내지 않음). 캐시 `cache/info.json` · 한 번 만든 곡은 30일 동안 다시 안 만듦.

python3 -B music_taste/info.py            # out/recs.json 을 읽어 정보 칸을 채워 다시 씀(되짚기)
"""
import datetime as dt
import json
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import recommend as R  # noqa: E402

INFO = R.CACHE / "info.json"
MB = R.CACHE / "mb.json"
UA = "ghs-music-taste/1.0"  # 일반 앱 이름만(개인 정보 없음)
MB_GAP = 1.15
WIKI_GAP = 0.6
NEW_MAX = 220          # 한 번에 새로 만들 곡 수
SUMMARY_BATCH = 20
_t = {"mb": 0.0, "wiki": 0.0, "it": 0.0}
_lock = threading.Lock()  # 여러 곳이 동시에 불러도 '요청 시작 사이 간격'은 지킴(MusicBrainz 는 한 줄로만 호출)


MB_DAY_MAX = 1000  # MusicBrainz 하루 요청 상한(평소 400 · 12/14 인기 음원 21위 아래 채우는 날만 1000 · 초당 1회 이하는 그대로)
MBQ = R.CACHE / "mb_quota.json"


def _mb_count():
    """오늘 MusicBrainz 요청 수를 세어 둠(한도 넘으면 False)."""
    today = dt.date.today().isoformat()
    q = R.jload(MBQ, {})
    if q.get("date") != today:
        q = {"date": today, "n": 0}
    if q["n"] >= MB_DAY_MAX:
        return False
    q["n"] += 1
    R.jsave(MBQ, q)
    return True


_mb_fail = [0]  # MusicBrainz 가 연달아 막으면(429 · 503) 이번 실행에서는 더 두드리지 않음(12/14 · 서버에 부담 안 줌)


def _get(url, kind, gap, accept="application/json"):
    if kind == "mb" and (_mb_fail[0] >= 5 or not _mb_count()):
        return None  # 연달아 막힘 · 한도 넘음 → 호출 안 함(결과는 '모름'으로 다음에 다시)
    for attempt in range(3):
        with _lock:  # 간격만 이 안에서 기다림 · 요청 자체는 밖에서(동시에 받아도 됨)
            wait = gap - (time.time() - _t[kind])
            if wait > 0:
                time.sleep(wait)
            _t[kind] = time.time()
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept})
            with urllib.request.urlopen(req, timeout=20) as r:
                if kind == "mb":
                    _mb_fail[0] = 0
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return {}
            if e.code in (429, 503):
                if kind == "mb":
                    _mb_fail[0] += 1
                    if _mb_fail[0] >= 5:
                        R.log("MusicBrainz 가 계속 막아서 이번 실행에서는 그만 불러요(iTunes · 위키로 계속)")
                        return None
                time.sleep(10 * (attempt + 1))
                continue
            return None
        except (OSError, ValueError):
            time.sleep(3)
    return None


# ───────── 버전(원곡/slowed/remix …) ─────────
VERS = [("sped_up", r"sped\s*up|speed\s*up|nightcore"), ("slowed", r"slowed|reverb"), ("remix", r"remix|\bflip\b|bootleg"),
        ("cover", r"\bcover\b"), ("live", r"\blive\b"), ("instrumental", r"instrumental|inst\.|off\s*vocal"),
        ("edit", r"\bedit\b|version|ver\.")]
VERS_KO = {"original": "원곡", "sped_up": "빠르게(sped up)", "slowed": "느리게(slowed)", "remix": "리믹스",
           "cover": "커버", "live": "라이브", "instrumental": "반주(instrumental)", "edit": "다른 버전"}


def version_of(title):
    t = (title or "").lower()
    for k, rx in VERS:
        if re.search(rx, t):
            return k
    return "original"


# ───────── iTunes lookup(곡 번호로 · 한 번에 여러 곡) ─────────
def itunes_details(ids):
    out = {}
    ids = [i for i in ids if i]
    for i in range(0, len(ids), 150):
        part = ids[i:i + 150]
        d = _get("https://itunes.apple.com/lookup?" + urllib.parse.urlencode({"id": ",".join(part), "entity": "song"}),
                 "it", R.ITUNES_GAP)
        for r in (d or {}).get("results") or []:
            if r.get("wrapperType") == "track":
                out[str(r.get("trackId"))] = {"album": r.get("collectionName"), "length_s": int((r.get("trackTimeMillis") or 0) / 1000) or None,
                                              "release": (r.get("releaseDate") or "")[:10] or None, "genre": r.get("primaryGenreName"),
                                              "explicit": r.get("trackExplicitness") == "explicit"}
    return out


def track_id(url):
    m = re.search(r"[?&]i=(\d+)", url or "")
    return m.group(1) if m else None


# ───────── MusicBrainz ─────────
def mb_find(title, artist, cache):
    """있는지 확인 + 처음 발매일 · 길이. 결과는 cache 에(없음도 14일 기억)."""
    key = f"{R.norm(title)} - {R.norm(artist)}"
    hit = cache.get(key)
    if hit and (hit.get("ok") or hit.get("at", "") >= (dt.date.today() - dt.timedelta(days=14)).isoformat()):
        return hit if hit.get("ok") else None
    base = re.sub(r"\s+", " ", R.BRACKETS.sub(" ", title)).strip() or title
    q = f'recording:"{base}"' + (f' AND artist:"{artist}"' if artist else "")
    d = _get("https://musicbrainz.org/ws/2/recording?" + urllib.parse.urlencode({"query": q, "fmt": "json", "limit": 10}),
             "mb", MB_GAP)
    if d is None:
        return None
    good = []
    for r in d.get("recordings") or []:
        ac = " ".join(x.get("name", "") + " " + (x.get("artist") or {}).get("name", "") for x in r.get("artist-credit") or [])
        if int(r.get("score") or 0) < 85 or R.norm(r.get("title")) != R.norm(base):
            continue
        if artist and not R.art_match(artist, {R.norm(ac)}):
            continue
        good.append(r)
    if not good:
        cache[key] = {"ok": False, "at": dt.date.today().isoformat()}
        return None
    dates = sorted(x["first-release-date"] for x in good if x.get("first-release-date"))
    lens = [x["length"] for x in good if x.get("length")]
    ac = good[0].get("artist-credit") or []
    cache[key] = {"ok": True, "at": dt.date.today().isoformat(), "id": good[0]["id"],
                  "artist": "".join(x.get("name", "") + (x.get("joinphrase") or "") for x in ac) or artist,
                  "first": dates[0] if dates else None, "length_s": int(sorted(lens)[len(lens) // 2] / 1000) if lens else None,
                  "url": f"https://musicbrainz.org/recording/{good[0]['id']}"}
    return cache[key]


# ───────── 위키백과 요약 ─────────
def wiki_lang(s):
    if re.search(r"[가-힣]", s or ""):
        return "ko"
    if re.search(r"[ぁ-んァ-ン]", s or ""):
        return "ja"
    return "en"


def wiki_summary(name, lang, want):
    """want: 'artist' | 'song'. 동명이인 · 다른 뜻 문서(disambiguation)는 버림."""
    if not name:
        return None
    d = _get(f"https://{lang}.wikipedia.org/api/rest_v1/page/summary/" + urllib.parse.quote(name.replace(" ", "_")),
             "wiki", WIKI_GAP)
    if not d or d.get("type") != "standard":
        return None
    ex = (d.get("extract") or "").strip()
    desc = (d.get("description") or "").lower()
    musicy = re.search(r"sing|music|band|rapper|composer|producer|record|song|album|DJ|vocal|가수|음악|밴드|작곡|노래|歌手|音楽|バンド|楽曲|シングル|ボカロ|作曲", ex[:400] + desc, re.I)
    if not ex or not musicy:
        return None
    return {"text": ex[:700], "url": (d.get("content_urls") or {}).get("desktop", {}).get("page"),
            "name": {"en": "Wikipedia", "ko": "위키백과(한국어)", "ja": "Wikipedia(日本語)"}[lang]}


def wiki_for(title, artist, cache):
    key = f"wiki:{R.norm(title)} - {R.norm(artist)}"
    if key in cache:
        return cache[key]
    lang = wiki_lang(title + artist)
    first_artist = re.split(r"\s*(?:&|,|feat\.?|ft\.?|×| x | and )\s*", artist or "", maxsplit=1)[0].strip()
    song = (wiki_summary(f"{title} ({first_artist} song)", lang, "song") or wiki_summary(f"{title} (song)", lang, "song")) \
        if lang == "en" else None
    art = wiki_summary(first_artist, lang, "artist") or (wiki_summary(first_artist, "en", "artist") if lang != "en" else None)
    cache[key] = {"song": song, "artist": art}
    return cache[key]


# ───────── 한 줄 요약(claude -p · 받은 글만) ─────────
SUM_PROMPT = """너는 음악 정보 칸을 쓰는 편집자야. 곡마다 아래 '받은 자료'만 보고 한국어 한 줄 요약(summary · 30자 안팎)을 써.
규칙:
- 받은 자료(facts · wiki)에 있는 사실만 써. 자료에 없는 것(수상 · 차트 기록 · 뒷이야기)은 지어내지 마.
- 좋은 예: "1930년대 영국 크루너 알 보울리의 대표 발라드", "2023년 브라질 펑크 montagem · 쇼츠 폰크 유행곡".
- '확실하지 않음' 같은 약한 말은 쓰지 마. 자료가 거의 없으면 가수 · 장르 · 연도만으로 짧게 써.
- used: 요약에 wiki 글을 썼으면 "wiki", facts 만 썼으면 "facts".
- 답은 JSON 배열만: [{{"id":"...","summary":"...","used":"wiki|facts"}}]

곡:
{items}
"""


def summarize(rows):
    items = "\n".join(json.dumps(r, ensure_ascii=False) for r in rows)
    try:
        arr = R.claude_json(SUM_PROMPT.format(items=items))
    except Exception as e:  # noqa: BLE001
        R.log(f"정보: 요약 묶음 실패 {type(e).__name__}(다음에 다시)")
        return {}
    return {x.get("id"): x for x in arr if x.get("id") and x.get("summary")}


def mmss(s):
    return f"{s // 60}:{s % 60:02d}" if s else None


LIVE = ("유행한 곳", "2차창작 쓰임")  # 2차창작 쓰임은 이제 안 만듦(사용자 12/8) · 옛 캐시 칸도 지움
TREND_NAME = {"shorts_songs": "Shorts 노래", "songs": "노래", "music_videos": "인기 음악 영상", "top_videos": "뮤직비디오 인기",
              "trending": "인기 급상승", "most_played": "가장 많이 들은 곡", "spotify_daily": "일간 인기", "spotify_weekly": "주간 인기",
              "sounds": "인기 음원", "sound": "인기 음원", "tokchart": "인기 음원", "soundcharts": "인기 음원",
              "ig_reels": "인기 릴스 음원", "reels_audio": "릴스 음원", "ig_creatordb": "인기 음원", "ig_weekly": "인기 릴스 음원",
              "missed_top": "바깥 차트 여러 곳"}
PLAT_NAME = {"youtube": "YouTube", "tiktok": "TikTok", "instagram": "Instagram", "apple": "Apple Music", "spotify": "Spotify",
             "recall": "바깥 차트", "shazam": "Shazam"}
COUNTRY_NAME = {"US": "미국", "KR": "한국", "JP": "일본", "BR": "브라질", "GB": "영국", "ID": "인도네시아", "GLOBAL": "전세계",
                "global": "전세계"}


def where_text(trending):
    """'YouTube Shorts 노래 미국 12위(공식) · … · 4곳에서 뜸' — 받은 순위만 · 지어내지 않음.
    chart 이름이 사전에 없으면 이름 대신 플랫폼 + 순위만(영어 원본 값 금지) · 플랫폼 이름이 이미 들어 있으면 한 번만(12/15)."""
    out = []
    tr = sorted(trending or [], key=lambda t: ({"공식": 0, "공식 협업": 1}.get(t.get("grade"), 2), t.get("rank") or 99))
    for t in tr:
        raw = str(t.get("platform") or "")
        p = PLAT_NAME.get(raw) or (raw if re.search(r"[가-힣]", raw) else "")
        ch = TREND_NAME.get(t.get("chart"), "")
        if ch and p and p.lower() in ch.lower():
            ch = re.sub(re.escape(p), "", ch, flags=re.I).strip()
        c = COUNTRY_NAME.get(str(t.get("country") or ""), t.get("country") if re.search(r"[가-힣]", str(t.get("country") or "")) else "")
        rk = f" {t['rank']}위" if t.get("rank") else ""
        txt = " ".join(x for x in (p, ch, c) if x) + rk
        if not p:
            continue  # 어느 플랫폼인지 모르면 순위만 있는 줄은 안 씀
        out.append(txt.strip() + (f"({t['grade']})" if t.get("grade") else ""))
    if not out:
        return None
    return " · ".join(out[:3]) + (f" · {len(out)}곳에서 뜸" if len(out) > 1 else "")


def build_info(item, det, mb, wk, today):
    """사실 카드 · 출처 만들기(요약은 나중에)."""
    facts, sources = [], []

    def fact(label, value, source, url):
        if value:
            facts.append({"label": label, "value": str(value), "source": source, "url": url})

    it_url = item.get("itunes_url")
    if it_url:
        sources.append({"name": "Apple Music", "url": it_url})
    if mb:
        sources.append({"name": "MusicBrainz", "url": mb["url"]})
    for w in (wk or {}).get("song"), (wk or {}).get("artist"):
        if w and w.get("url") and all(s["url"] != w["url"] for s in sources):
            sources.append({"name": w["name"], "url": w["url"]})

    fact("가수", item.get("artist"), "Apple Music" if it_url else ("MusicBrainz" if mb else "차트"), it_url or (mb or {}).get("url"))
    first = (mb or {}).get("first")
    rel = (det or {}).get("release") or (item.get("year") or None)
    if first and (not rel or first[:4] < str(rel)[:4]):
        fact("처음 발매", first[:4], "MusicBrainz", mb["url"])
        if rel:
            fact("이 음원 발매", str(rel)[:4], "Apple Music", it_url)
    elif rel:
        fact("발매", str(rel)[:4], "Apple Music" if it_url else "MusicBrainz", it_url or (mb or {}).get("url"))
    fact("앨범", (det or {}).get("album"), "Apple Music", it_url)
    fact("장르", (det or {}).get("genre") or item.get("genre"), "Apple Music", it_url)
    fact("길이", mmss((det or {}).get("length_s") or (mb or {}).get("length_s")), "Apple Music" if det and det.get("length_s") else "MusicBrainz",
         it_url if det and det.get("length_s") else (mb or {}).get("url"))
    v = version_of(item.get("title"))
    if v != "original":  # 원곡이면 '버전: 원곡' 같은 값 없는 카드는 만들지 않아요(12/15 사용자 지시)
        fact("버전", VERS_KO[v] + " · 원곡은 따로 있어요", "제목", None)
    fact("유행한 곳", where_text(item.get("trending")),
         " · ".join(sorted({t.get("source") for t in item.get("trending") or [] if t.get("source")})) or "우리 대시보드", None)

    check = "itunes" if item.get("verified") else ("musicbrainz" if mb else ("chart" if item.get("trending") or item.get("from_chart") else None))
    return {"facts": facts, "sources": sources, "version": v, "check": check,
            "trust": "확인됨" if check else "추정", "made_at": today}


def enrich(items, label="recs", max_new=NEW_MAX):
    """items(곡 dict 목록)에 info 칸을 채움. 캐시에 있으면 바로, 없으면 새로 조사."""
    cache = R.jload(INFO, {})
    mbc = R.jload(MB, {})
    today = dt.date.today().isoformat()
    old_cut = (dt.date.today() - dt.timedelta(days=30)).isoformat()
    todo = [x for x in items if not cache.get(x["id"]) or cache[x["id"]].get("made_at", "") < old_cut
            or not cache[x["id"]].get("summary")][:max_new]
    if todo:
        R.log(f"정보({label}): 새로 {len(todo)}곡 조사(iTunes · MusicBrainz · 위키백과)")
    CHUNK = 60  # 60곡씩 끊어서 위키 병렬 조사 → 사실 카드 → 요약 → 저장(끊겨도 끝난 만큼 남음 · 12/14)
    from concurrent.futures import ThreadPoolExecutor
    for c0 in range(0, len(todo), CHUNK):
        part = todo[c0:c0 + CHUNK]
        det = itunes_details([track_id(x.get("itunes_url")) for x in part])
        if len(part) > 10:  # 위키(느림)를 6개씩 동시에(요청 시작 간격은 그대로 지킴)
            with ThreadPoolExecutor(6) as ex:
                list(ex.map(lambda x: wiki_for(x["title"], x["artist"], mbc), part))
        rows = []
        for x in part:
            mb = mb_find(x["title"], x["artist"], mbc)
            wk = wiki_for(x["title"], x["artist"], mbc)
            inf = build_info(x, det.get(track_id(x.get("itunes_url")) or ""), mb, wk, today)
            prev = cache.get(x["id"]) or {}
            inf["summary"], inf["summary_est"] = prev.get("summary"), prev.get("summary_est", True)
            cache[x["id"]] = inf
            rows.append({"id": x["id"], "title": x["title"], "artist": x["artist"],
                         "facts": {f["label"]: f["value"] for f in inf["facts"] if f["source"] not in ("AI 추정", "우리 대시보드")},
                         "wiki": " / ".join(w["text"][:450] for w in ((wk or {}).get("song"), (wk or {}).get("artist")) if w) or None})
        R.jsave(MB, mbc)
        for i in range(0, len(rows), SUMMARY_BATCH):
            got = summarize(rows[i:i + SUMMARY_BATCH])
            for r in rows[i:i + SUMMARY_BATCH]:
                g = got.get(r["id"])
                if g:
                    cache[r["id"]]["summary"] = str(g["summary"])[:80]
                    has_src = bool(cache[r["id"]]["sources"])
                    cache[r["id"]]["summary_est"] = not (has_src and (g.get("used") == "wiki" or r["facts"]))
        R.jsave(INFO, cache)
        if len(todo) > CHUNK:
            R.log(f"정보({label}): {min(c0 + CHUNK, len(todo))}/{len(todo)}곡 저장")
    for x in items:
        inf = cache.get(x["id"])
        if inf:
            x["info"] = {k: inf.get(k) for k in ("summary", "summary_est", "facts", "sources", "made_at")}
            facts = [f for f in inf.get("facts") or [] if f["label"] not in LIVE]  # 매일 바뀌는 칸은 그날 값으로
            wt = where_text(x.get("trending"))
            if wt:
                facts.append({"label": "유행한 곳", "value": wt, "url": None, "source": " · ".join(
                    sorted({t.get("source") for t in x.get("trending") or [] if t.get("source")})) or "우리 대시보드"})
            x["info"]["facts"] = facts
            x["version"], x["check"], x["trust"] = inf.get("version"), inf.get("check"), inf.get("trust")
    return items


YT_CACHE = R.HERE / "cache" / "yt_video.json"


def yt_evidence():
    """곡 id → YouTube 근거(영상 제목 · 채널 · 조회수 · 주소). ① 우리가 찾은 공식 영상(yt_video.py) ② 키워드가 모은 같은 곡 영상."""
    ev = {}
    for k, v in R.jload(YT_CACHE, {}).items():
        if v.get("video_id"):
            ev[k] = {"title": v.get("title"), "account": v.get("account"), "views": v.get("views"), "url": v.get("url"),
                     "official": bool(v.get("official"))}
    try:
        for ch in R.jload(R.repo_dir() / "data" / "market" / "music_charts.json", {}).get("charts") or []:
            for row in ch.get("rows") or []:
                if row.get("id") in ev or not row.get("id"):
                    continue
                for v in row.get("vids") or []:
                    if v.get("platform") == "youtube" and v.get("url"):
                        ev[row["id"]] = {"title": v.get("title"), "account": v.get("account"), "views": v.get("views"),
                                         "url": v["url"], "official": False}
                        break
    except Exception:  # noqa: BLE001
        pass
    return ev


def upgrade_estimated(limit=100):
    """'추정'(근거 출처 없음) 요약 중 YouTube 근거가 있는 곡부터 근거 카드를 붙여 다시 쓰고 '추정' 표시를 뗌.
    근거를 못 찾으면 그대로 '추정'. 한 번에 limit 곡 · 새 네트워크 0(claude 요약만). 반환: (바꾼 곡, 아직 추정, 근거 없음)"""
    cache = R.jload(INFO, {})
    ev = yt_evidence()
    today = dt.date.today().isoformat()
    est = [k for k, v in cache.items() if v.get("summary_est")]
    todo = [k for k in est if k in ev and not any(f.get("source") == "YouTube" for f in cache[k].get("facts") or [])][:limit]
    songs = {}
    for ch in R.jload(R.repo_dir() / "data" / "market" / "music_charts.json", {}).get("charts") or []:
        for row in ch.get("rows") or []:
            if row.get("id") and row.get("title"):
                songs.setdefault(row["id"], {"title": row["title"], "artist": row.get("artist")})
    for x in (R.jload(R.OUT, {}).get("items") or []):
        songs.setdefault(x["id"], {"title": x["title"], "artist": x["artist"]})
    rows = []
    for k in todo:
        inf, e = cache[k], ev[k]
        fl = f"{e.get('account') or '채널 미상'} · 조회수 {int(e['views']):,}" if e.get("views") else (e.get("account") or "YouTube 영상")
        inf["facts"] = (inf.get("facts") or []) + [{"label": "공식 영상" if e["official"] else "YouTube 영상", "value": fl,
                                                    "source": "YouTube", "url": e["url"]}]
        inf["sources"] = (inf.get("sources") or []) + [{"name": "YouTube", "url": e["url"]}]
        sg = songs.get(k) or {}
        rows.append({"id": k, "title": sg.get("title") or e.get("title"),
                     "artist": sg.get("artist") or next((f["value"] for f in inf["facts"] if f["label"] == "가수"), ""),
                     "facts": {f["label"]: f["value"] for f in inf["facts"] if f["source"] not in ("AI 추정", "우리 대시보드")},
                     "wiki": None})
    n = 0
    for i in range(0, len(rows), SUMMARY_BATCH):
        got = summarize(rows[i:i + SUMMARY_BATCH])
        for r in rows[i:i + SUMMARY_BATCH]:
            g = got.get(r["id"])
            if g:
                cache[r["id"]]["summary"], cache[r["id"]]["summary_est"] = str(g["summary"])[:80], False
                cache[r["id"]]["made_at"] = today
                n += 1
        R.jsave(INFO, cache)
    left = sum(1 for v in cache.values() if v.get("summary_est"))
    return n, left, sum(1 for k in est if k not in ev)


def main():
    data = R.jload(R.OUT, {})
    if not data.get("items"):
        print("recs.json 이 없어요.")
        return 1
    enrich(data["items"])
    R.jsave(R.OUT, data)
    n = sum(1 for x in data["items"] if (x.get("info") or {}).get("summary"))
    R.log(f"정보: 요약 있는 곡 {n}/{len(data['items'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
