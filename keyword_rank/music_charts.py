#!/usr/bin/env python3
"""🎵 음악 탭 ① 인기 음원 → data/market/music_charts.json (12/8 총괄 지시 · 비용 0)

재료(새로 수집하지 않음 · 이미 있는 자료만):
  - YouTube: 최신 data/market/ytcharts_*.json(비서 2 · 5개국 × Shorts 노래 50 · 노래 100 주간)
             + data/trends.db youtube sound(대시보드 인기 음악 영상 · 나라별 최근 날짜 20)
  - TikTok : data/trends.db tiktok sound(대시보드 인기 음원 · 매주 · 나라별 최근 날짜)
             (키워드 수집 collect_kr 는 해시태그만이라 음원이 없어요)
  - Instagram: 무료로 읽을 길이 아직 없음 → status 에 '준비 중' 과 까닭
모든 곡: iTunes Search API(무료 · 키 없음 · 3.2초 간격)로 30초 미리듣기 · 표지 · 링크 · 장르 · 연도.
분위기: data/music_mood.json 먼저 → 없으면 같은 규칙(music_mood.ask)으로 맥 claude -p.
형식: 루트 자료형식_data_market.md 'music_charts.json' 줄.
"""
import fcntl
import hashlib
import json
import re
import sqlite3
import subprocess
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = Path.home() / "trend-explain-repo"
MARKET = REPO / "data" / "market"
OUT_REL = "data/market/music_charts.json"
HIST = HERE / "history"
ITC = HIST / "music_itunes.json"
MOODC = HIST / "music_charts_mood.json"
STATE = HIST / "music_charts_state.json"
LOGF = HIST / "music_charts.log"
UA = "ghs-trend-music/1.0"
GAP = 3.2            # iTunes 간격(초)
PER_RUN = 600        # 한 번에 새로 찾을 곡 수(12/8 총괄 '앞당겨' · 3.2초 간격 그대로 → 약 35분)
RETRY_DAYS = 7       # 못 찾은 곡 다시 찾기
MOOD_MAX = 300       # 한 번에 새로 물을 분위기 곡 수
STORE = {"US": "us", "KR": "kr", "JP": "jp", "GB": "gb", "BR": "br", "ID": "id"}

sys.path.insert(0, str(HERE))
import music_mood  # noqa: E402  (norm · song_key · ask · load_team · 같은 규칙)

# 음악 팀(music_taste/recommend.py)의 곡 키 규칙을 그대로 옮김 — recs.json id 와 같은 값이 나오게
_TAIL = re.compile(r"\b(slowed|sped\s*up|speed\s*up|reverb|nightcore|remix|remastered|remaster|version|ver|edit|"
                   r"tiktok|official|audio|video|mv|lyrics?|instrumental|extended|mix|cover|bass\s*boosted|"
                   r"illustrated\s*song|music\s*video|full\s*album|complete)\b")


def _rnorm(s):
    s = unicodedata.normalize("NFKC", s or "").lower()
    s = music_mood.BRACKETS.sub(" ", s)
    s = re.sub(r"\b(feat|ft)\.?\s.*$", " ", s)
    s = _TAIL.sub(" ", s)
    s = re.sub(r"[^\w\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def rec_id(title, artist):
    return hashlib.sha1(f"{_rnorm(title)} - {_rnorm(artist)}".encode()).hexdigest()[:12]


def log(msg):
    line = f"{datetime.now():%m-%d %H:%M:%S} {msg}"
    print(line, flush=True)
    try:
        with LOGF.open("a") as f:
            f.write(line + "\n")
    except OSError:
        pass


def jload(p, default):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def jsave(p, obj):
    p = Path(p)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(p)


def cover_key(u):
    m = re.search(r"(?:v=|youtu\.be/|/shorts/)([\w-]{11})", u or "")
    if m and "youtu" in u:
        return f"https://www.youtube.com/watch?v={m.group(1)}"
    return (u or "").split("?")[0]


# ---------------- 재료 읽기 ----------------
def latest_ytcharts():
    for f in sorted(MARKET.glob("ytcharts_*.json"), reverse=True):  # 막혀서 차트가 빈 날 파일은 건너뜀(12/19)
        d = jload(f, {})
        if any(c.get("rows") for c in d.get("charts") or []):
            return f, d
    return None, {}


def db_sounds(plat):
    """나라마다 최근 날짜 줄 + 그 앞 날짜 순위(change 용)."""
    db = REPO / "data" / "trends.db"
    if not db.exists():
        return {}
    c = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=10)
    out = {}
    try:
        for (reg,) in c.execute("select distinct region from items where platform=? and kind='sound'", (plat,)).fetchall():
            ds = [d for (d,) in c.execute("select distinct date from items where platform=? and kind='sound' and region=? "
                                          "order by date desc limit 2", (plat, reg)).fetchall()]
            if not ds:
                continue
            prev = {}
            if len(ds) > 1:
                prev = {e: r for e, r in c.execute("select external_id, rank from items where platform=? and kind='sound' "
                                                   "and region=? and date=?", (plat, reg, ds[1])).fetchall()}
            rows = []
            for rank, eid, title, url, extra in c.execute(
                    "select rank, external_id, title, url, extra from items where platform=? and kind='sound' and region=? "
                    "and date=? order by rank", (plat, reg, ds[0])).fetchall():
                try:
                    ex = json.loads(extra or "{}") or {}
                except ValueError:
                    ex = {}
                rows.append({"rank": rank, "eid": eid, "title": title or "", "url": url, "ex": ex,
                             "prev": prev.get(eid), "had_prev": bool(prev)})
            out[reg] = {"date": ds[0], "rows": rows}
    finally:
        c.close()
    return out


def split_mv(title, channel):
    """YouTube 음악 영상 제목 '가수 - 곡 (Ao Vivo)' → (곡, 가수). 나누지 못하면 (제목, 채널)."""
    t = music_mood.BRACKETS.sub(" ", unicodedata.normalize("NFKC", title or "")).strip()
    parts = re.split(r"\s+[-–—]\s+", t, maxsplit=1)
    if len(parts) == 2 and parts[0] and parts[1]:
        return parts[1].strip(), parts[0].strip()
    return t or title, re.sub(r"\s*-\s*topic$", "", channel or "", flags=re.I)


# ---------------- iTunes ----------------
_last = [0.0]


def _get(params):
    wait = GAP - (time.time() - _last[0])
    if wait > 0:
        time.sleep(wait)
    _last[0] = time.time()
    url = ("https://itunes.apple.com/lookup?" if "id" in params else "https://itunes.apple.com/search?") + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _match(res, title, artist):
    nt, na = music_mood.norm(title), set(music_mood.norm(artist).split())
    best = None
    for x in res:
        tn = music_mood.norm(x.get("trackName"))
        an = set(music_mood.norm(x.get("artistName")).split())
        if not tn or not nt:
            continue
        tok = tn == nt or (min(len(tn), len(nt)) >= 3 and (tn in nt or nt in tn))
        art = not na or bool(na & an)
        if tok and art:
            return x
        if tok and best is None:
            best = x  # 가수가 다르게 적힌 경우(예: 채널 이름) — 제목만 맞으면 후보로
    return best if best is not None and not na else None


def itunes(title, artist, country):
    """→ {found, preview, url, cover, genre, year} · 네트워크 막힘이면 예외."""
    term = f"{music_mood.norm(title)} {music_mood.norm(artist)}".strip()[:120]
    for st in dict.fromkeys([STORE.get(country, "us"), "us"]):
        d = _get({"term": term, "media": "music", "entity": "song", "limit": 8, "country": st})
        x = _match(d.get("results") or [], title, artist)
        if x is None and artist:  # 가수 이름이 길게 붙은 경우 제목만으로 한 번 더
            d = _get({"term": music_mood.norm(title)[:80], "media": "music", "entity": "song", "limit": 8, "country": st})
            x = _match(d.get("results") or [], title, artist)
        if x:
            art = x.get("artworkUrl100") or ""
            return {"found": True, "preview": x.get("previewUrl"), "url": (x.get("trackViewUrl") or "").split("&uo=")[0] or None,
                    "cover": art.replace("100x100bb", "300x300bb") or None, "genre": x.get("primaryGenreName"),
                    "year": (x.get("releaseDate") or "")[:4] or None, "it": x.get("trackName"), "ia": x.get("artistName")}
    return {"found": False}



# ---------------- 공신력 출처(12/8 밤 · 총괄 지시 · 사용자 '공식 음원 집계 사이트 적극 활용') ----------------
SRC = {  # 출처 키 → (이름, 등급, 플랫폼)
    "ytcharts": ("YouTube Charts(비서 2 화면 읽기)", "공식", "youtube"),
    "yt_music_videos": ("YouTube 인기 음악 영상(대시보드 · YouTube API 인기 목록)", "공식", "youtube"),
    "tiktok_sounds": ("TikTok 인기 음원(대시보드 · Apify 가 읽은 TikTok 순위)", "제3자", "tiktok"),
    "apple_most_played": ("Apple Music 인기곡(공식 RSS)", "공식", "apple"),
    "spotify_kworb": ("Spotify 공식 차트(kworb.net 공개 사본)", "공식", "spotify"),
    "shazam": ("Shazam 차트(비서 화면 읽기)", "공식", "shazam"),
    "tiktok_cc": ("TikTok Creative Center 인기 음원(비서 화면 읽기)", "공식", "tiktok"),
    "tiktok_billboard": ("Billboard TikTok Top 50(비서 화면 읽기)", "공식 협업", "tiktok"),
    "tokchart": ("Tokchart(비서 화면 읽기)", "제3자", "tiktok"),
    "soundcharts": ("Soundcharts(비서 화면 읽기)", "제3자", "tiktok"),
    "ig_creators": ("Instagram @creators 주간 트렌드(비서 화면 읽기)", "공식", "instagram"),
    "spytrend_ig_audio": ("Instagram 인기 릴스의 오디오(Spytrend 인기 릴스 · 비서가 릴스 화면에서 읽음)", "제3자", "instagram"),
    "ig_metricool": ("Metricool 이번 주 Instagram 인기 노래(비서 화면 읽기)", "제3자", "instagram"),
    "ig_creatordb": ("CreatorDB 이번 주 Instagram 트렌드 오디오(비서 화면 읽기)", "제3자", "instagram"),
    "charts": ("비서 음원 차트 모음(제3자 · market_ext/music_charts_날짜)", "제3자", "tiktok"),
    "ig_socialpilot": ("SocialPilot 이번 주 릴스 인기 오디오(비서 화면 읽기)", "제3자", "instagram"),
    "ig_later": ("Later 이번 주 릴스 트렌드(비서 화면 읽기)", "제3자", "instagram"),
    "ig_weekly": ("Instagram 주간 인기 오디오 목록(제3자 · 비서 화면 읽기)", "제3자", "instagram"),
}
TRUST_PT = {"공식": 3, "공식 협업": 2, "제3자": 1}
CC5 = ("US", "KR", "JP", "GB", "BR")
CC6 = CC5 + ("ID",)  # 12/15 음악 팀 · 인도네시아 더함(Apple RSS · kworb 만 · 화면 순서는 맨 뒤)
SRCC = HIST / "music_src_cache.json"   # 바깥 읽기는 하루 1번(그날 받은 것 다시 씀)
EXT_DAYS = 14
WEB_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"


def _fetch(url, tries=3, wait=6):
    err = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": WEB_UA, "Accept-Language": "en"})
            with urllib.request.urlopen(req, timeout=25) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:  # noqa: BLE001  Apple RSS 는 가끔 504 → 몇 초 뒤 다시
            err = e
            time.sleep(wait * (i + 1))
    raise err


def apple_charts():
    """Apple Music 공식 RSS 인기곡 50 × 5개국 → (charts, 상태)."""
    out, errs = [], []
    for cc in CC6:
        url = f"https://rss.marketingtools.apple.com/api/v2/{cc.lower()}/music/most-played/50/songs.json"
        try:
            feed = json.loads(_fetch(url))["feed"]
        except Exception as e:  # noqa: BLE001
            errs.append(f"{cc} {type(e).__name__}")
            continue
        rows = []
        for i, x in enumerate(feed.get("results") or [], 1):
            art = x.get("artworkUrl100") or ""
            rows.append({"rank": i, "title": x.get("name") or "", "artist": x.get("artistName") or "", "url": x.get("url"),
                         "cover_src": art.replace("100x100bb", "300x300bb") or None, "n": None, "nl": None, "change": None,
                         "apple_id": x.get("id"), "genre": next((g.get("name") for g in x.get("genres") or [] if g.get("name") not in ("Music", "음악", "ミュージック", "Música")), None),
                         "year": (x.get("releaseDate") or "")[:4] or None})
        out.append({"src": "apple_most_played", "platform": "apple", "chart": "most_played", "country": cc, "period": "daily",
                    "date": datetime.now().strftime("%Y-%m-%d"), "read_at": datetime.now().astimezone().isoformat(timespec="minutes"),
                    "url": f"https://music.apple.com/{cc.lower()}/playlist/top-100", "rows": rows})
        time.sleep(3)
    return out, errs


_A = re.compile(r'<a href="\.\./(artist|track)/[^"]+">(.*?)</a>')


def _unhtml(t):
    import html
    return html.unescape(re.sub(r"<[^>]+>", "", t or "")).strip()


def kworb_charts():
    """kworb.net Spotify 나라별 daily · weekly 위 50(robots Allow / · 쪽 사이 6초 · 10쪽)."""
    out, errs = [], []
    for cc in CC6:
        for per in ("daily", "weekly"):
            url = f"https://kworb.net/spotify/country/{cc.lower()}_{per}.html"
            try:
                page = _fetch(url, tries=2)
            except Exception as e:  # noqa: BLE001
                errs.append(f"{cc} {per} {type(e).__name__}")
                time.sleep(6)
                continue
            m = re.search(r'class="pagetitle">([^<|]+)', page)
            title = (m.group(1).strip() if m else "")
            dm = re.search(r"(\d{4})/(\d{2})/(\d{2})", title)
            body = page[page.find("<tbody>"):page.find("</tbody>")]
            rows = []
            for tr in re.findall(r"<tr>(.*?)</tr>", body, re.S):
                tds = re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)
                if len(tds) < 7:
                    continue
                arts = [_unhtml(n) for k, n in _A.findall(tds[2]) if k == "artist"]
                trk = [_unhtml(n) for k, n in _A.findall(tds[2]) if k == "track"]
                tid = re.search(r'\.\./track/([A-Za-z0-9]+)\.html', tds[2])
                if not trk:
                    continue
                pos = int(_unhtml(tds[0]) or 0)
                pp = _unhtml(tds[1])
                ch = "new" if pp.upper() in ("NEW", "RE") else (0 if pp == "=" else (int(pp) if re.fullmatch(r"[+-]\d+", pp) else None))
                streams = _unhtml(tds[6]).replace(",", "")
                rows.append({"rank": pos, "title": trk[0], "artist": ", ".join(arts), "url": f"https://open.spotify.com/track/{tid.group(1)}" if tid else None,
                             "cover_src": None, "n": int(streams) if streams.isdigit() else None, "nl": "스트리밍", "change": ch,
                             "days": int(_unhtml(tds[3])) if _unhtml(tds[3]).isdigit() else None})
                if len(rows) >= 50:
                    break
            if rows:
                out.append({"src": "spotify_kworb", "platform": "spotify", "chart": f"spotify_{per}", "country": cc, "period": per,
                            "date": "-".join(dm.groups()) if dm else datetime.now().strftime("%Y-%m-%d"), "range": title or None,
                            "read_at": datetime.now().astimezone().isoformat(timespec="minutes"), "url": url, "rows": rows})
            else:
                errs.append(f"{cc} {per} 표 없음")
            time.sleep(6)
    return out, errs


def spytrend_audio():
    """Spytrend 인기 릴스(전체 · 한국)의 `audio`('가수 · 곡' · 원본 오디오 빼고) → IG 오디오 목록. 같은 오디오는 릴스 수로 묶음."""
    fs = sorted(f for f in MARKET.glob("spytrend_*.json") if re.match(r"spytrend_\d{4}-\d\d-\d\d\.json$", f.name))
    if not fs:
        return [], [], "없음", None
    f = fs[-1]
    if f.name[9:19] < (datetime.now() - timedelta(days=EXT_DAYS)).strftime("%Y-%m-%d"):
        return [], ["14일 넘은 파일"], "오래됨", f.name
    d = jload(f, {})
    charts = []
    for key, cc in (("reels", None), ("reels_kr", "KR")):
        blk = d.get(key) or {}
        items = blk.get("items") if isinstance(blk, dict) else blk
        agg = {}
        for x in items or []:
            if not isinstance(x, dict) or x.get("locked") or x.get("audio_original"):
                continue
            a = re.sub(r"^[♪♫\s]+", "", str(x.get("audio") or "")).strip()
            if not a or re.search(r"original audio|원본 오디오|オリジナル音源|áudio original", a, re.I):
                continue
            parts = re.split(r"\s+[·•]\s+", a, maxsplit=1)
            artist, title = (parts[0], parts[1]) if len(parts) == 2 else ("", a)
            e = agg.setdefault(music_mood.song_key(title, artist), {"title": title, "artist": artist, "reels": 0, "views": 0, "best": 999, "url": x.get("url")})
            e["reels"] += 1
            e["views"] += x.get("views") or 0
            e["best"] = min(e["best"], x.get("rank") or 999)
        rows = [{"rank": i, "title": e["title"], "artist": e["artist"], "url": e["url"], "n": e["views"] or None, "nl": "릴스 조회수 합",
                 "change": None, "reels": e["reels"]}
                for i, e in enumerate(sorted(agg.values(), key=lambda e: (-e["reels"], e["best"])), 1)]
        if rows:
            charts.append({"src": "spytrend_ig_audio", "platform": "instagram", "chart": "reels_audio", "country": cc, "period": "weekly",
                           "date": f.name[9:19], "read_at": d.get("read_at") or d.get("collected_at"), "url": "https://spytrend.com/top-viral-videos", "rows": rows})
    return charts, [], "ok" if charts else "없음", f.name


def web_sources():
    """Apple · kworb 는 하루 1번만 읽고 그날은 캐시를 씀. 실패하면 지난 캐시(오래됨 표시)."""
    cache = jload(SRCC, {})
    today = datetime.now().strftime("%Y-%m-%d")
    res = {}
    for key, fn in (("apple_most_played", apple_charts), ("spotify_kworb", kworb_charts)):
        c = cache.get(key) or {}
        fresh = c.get("at", "") > (datetime.now() - timedelta(hours=1)).isoformat()
        if c.get("day") == today and c.get("charts") and (not c.get("errs") or fresh):  # 일부 실패면 1시간 뒤 다시
            res[key] = (c["charts"], c.get("errs") or [], "ok")
            continue
        try:
            charts, errs = fn()
        except Exception as e:  # noqa: BLE001
            charts, errs = [], [f"{type(e).__name__}"]
        if charts and c.get("day") == today and len(c.get("charts") or []) > len(charts):  # 다시 읽어 더 적게 나오면 앞의 것을 둠
            charts, errs = c["charts"], errs
        if charts:
            cache[key] = {"day": today, "charts": charts, "errs": errs, "at": datetime.now().isoformat(timespec="seconds")}
            res[key] = (charts, errs, "ok")
        elif c.get("charts"):
            res[key] = (c["charts"], errs, "오래됨")
        else:
            res[key] = ([], errs, "실패")
    jsave(SRCC, cache)
    return res


_EXT_RE = re.compile(r"music_([a-z0-9_]+?)_(\d{4}-\d\d-\d\d)\.json$")


def _site_src(site):
    t = (site or "").lower()
    for k, v in (("creative center", "tiktok_cc"), ("billboard", "tiktok_billboard"), ("shazam", "shazam"), ("tokchart", "tokchart"),
                 ("soundcharts", "soundcharts"), ("@creators", "ig_creators"), ("metricool", "ig_metricool"), ("creatordb", "ig_creatordb"),
                 ("socialpilot", "ig_socialpilot"), ("later", "ig_later")):
        if k in t:
            return v
    return re.sub(r"[^a-z0-9]+", "_", t).strip("_")[:30] or "etc"


def _cc(v):
    m = re.match(r"\s*(US|KR|JP|GB|BR|UK)\b", str(v or ""))
    return ("GB" if m.group(1) == "UK" else m.group(1)) if m else None


def _ext_rows(rows):
    out = []
    for r in rows or []:
        if not isinstance(r, dict) or not str(r.get("title") or "").strip():
            continue
        if re.search(r"^(original audio|원본 오디오|오리지널 오디오)$", str(r.get("title")).strip(), re.I) or r.get("audio_original"):
            continue  # 원본 오디오는 곡이 아님
        n, nl = r.get("n"), r.get("nl")
        for k, lab in (("videos_per_day", "하루 새 영상"), ("views", "조회수"), ("reels", "릴스 수"), ("posts", "게시물 수")):  # noqa
            if n is None and isinstance(r.get(k), (int, float)):
                n, nl = r[k], lab
        out.append({"rank": r.get("rank"), "title": r.get("title"), "artist": r.get("artist") or "", "url": r.get("url"),
                    "cover_local": r.get("cover_local"), "cover_src": r.get("cover") if str(r.get("cover") or "").startswith("https://") else None,
                    "n": n, "nl": nl, "change": r.get("change"), "genre": r.get("genre")})
    return out


def ext_sources():
    """비서 화면 읽기(market_ext → market_upload → data/market) · 출처마다 14일 안 가장 최근 것.
    모양 두 가지: `music_<src>_날짜.json`{charts:[…]} · 시험 읽기 `music_trial_날짜.json`{sites:[{site, trust, country, period, read_at, rows, blocked}]}."""
    cut = (datetime.now() - timedelta(days=EXT_DAYS)).strftime("%Y-%m-%d")
    got = {}  # src → (day, charts, errs, name, trust, file)

    def put(src, day, chart, err, name, trust, fname):
        cur = got.get(src)
        if cur and cur[0] > day:
            return
        if not cur or cur[0] < day:
            got[src] = cur = (day, [], [], name, trust, fname)
        if chart:
            sig = tuple(sorted(music_mood.norm(r.get("title")) for r in chart["rows"]))
            if any(tuple(sorted(music_mood.norm(r.get("title")) for r in x["rows"])) == sig for x in cur[1]):
                return  # 같은 날 같은 목록(시험 읽기 파일 · 차트 파일에 겹쳐 적힘)은 하나만
            cur[1].append(chart)
        if err:
            cur[2].append(err)
    for f in sorted(MARKET.glob("music_*_*.json")):
        m = _EXT_RE.match(f.name)
        if not m or m.group(2) < cut:
            continue
        fsrc, day = m.groups()
        d = jload(f, {})
        if isinstance(d.get("sites"), list):
            for st in d["sites"]:
                if not isinstance(st, dict):
                    continue
                src = _site_src(st.get("site"))
                name, trust, plat = SRC.get(src, (st.get("site") or src, "제3자", "tiktok"))
                trust = st.get("trust") if st.get("trust") in TRUST_PT else trust
                rows = _ext_rows(st.get("rows"))
                chart = None
                if rows:
                    chart = {"src": src, "platform": plat, "chart": src, "country": _cc(st.get("country")), "period": st.get("period") or "weekly",
                             "date": day, "read_at": st.get("read_at") or d.get("read_at"), "url": st.get("url"), "rows": rows}
                put(src, day, chart, None if rows else (st.get("blocked") or "줄 없음"), name, trust, f.name)
            continue
        name, trust, plat = SRC.get(fsrc, (d.get("name") or fsrc, d.get("trust") or "제3자", d.get("platform") or "tiktok"))
        trust = d.get("trust") if d.get("trust") in TRUST_PT else trust
        for c in d.get("charts") or []:
            rows = _ext_rows(c.get("rows"))
            if rows:
                ch = str(c.get("chart") or fsrc)
                csrc = _site_src(c.get("source_name") or c.get("source")) if (c.get("source") or c.get("source_name")) else fsrc
                if ch == "tiktok_sounds":  # 비서 12/14 이름 · 우리 Apify TikTok 음원 chart 는 'sounds'(src tiktok_sounds)라 겹치지 않게 출처 이름으로(12/8 tokchart · soundcharts 와 같음)
                    ch = csrc
                if csrc != fsrc:
                    cname, ctrust, _ = SRC.get(csrc, (c.get("source_name") or csrc, trust, plat))
                    ctrust = c.get("trust") if c.get("trust") in TRUST_PT else ctrust
                    rows2 = _ext_rows(c.get("rows"))
                    if rows2:
                        cp = c.get("platform") or ("instagram" if ch.startswith("ig_") else plat)
                        put(csrc, day, {"src": csrc, "platform": cp, "chart": ch, "country": _cc(c.get("country")), "period": c.get("period") or "weekly",
                                        "range": c.get("range"), "published": c.get("published"), "stale": c.get("stale"),
                                        "date": day, "read_at": c.get("read_at") or d.get("read_at"), "url": c.get("url"), "rows": rows2},
                            None, cname, ctrust, f.name)
                    else:
                        put(csrc, day, None, "줄 없음", cname, ctrust, f.name)
                    continue
                cplat = c.get("platform") or ("instagram" if ch.startswith("ig_") or "instagram" in ch else
                                              "youtube" if ch.startswith("yt_") else "tiktok" if ch.startswith("tt_") or "tiktok" in ch else plat)
                put(fsrc, day, {"src": fsrc, "platform": cplat, "chart": ch, "country": c.get("country"),
                                "period": c.get("period") or "weekly", "date": day, "read_at": c.get("read_at") or d.get("read_at"),
                                "url": c.get("url"), "rows": rows}, None, name, trust, f.name)
        if d.get("blocked") or not d.get("charts"):
            put(fsrc, day, None, d.get("blocked") or "줄 없음", name, trust, f.name)
    return {src: (cs, errs, "ok" if cs else "실패", name, trust, fname) for src, (day, cs, errs, name, trust, fname) in got.items()}


def itunes_id(aid, country):
    """Apple 인기곡 줄: 곡 번호로 바로 찾음(US 가게 먼저 → 영어 표기로 다른 출처와 같은 곡 맞추기 · 없으면 그 나라)."""
    for st in dict.fromkeys(["us", STORE.get(country, "us")]):
        d = _get({"id": aid, "country": st, "entity": "song"})
        x = next((y for y in d.get("results") or [] if y.get("wrapperType") == "track"), None)
        if x:
            art = x.get("artworkUrl100") or ""
            return {"found": True, "preview": x.get("previewUrl"), "url": (x.get("trackViewUrl") or "").split("&uo=")[0] or None,
                    "cover": art.replace("100x100bb", "300x300bb") or None, "genre": x.get("primaryGenreName"),
                    "year": (x.get("releaseDate") or "")[:4] or None, "it": x.get("trackName"), "ia": x.get("artistName")}
    return {"found": False}


def _yt_past(chart, country, period, day):
    """지난 ytcharts 파일들에서 같은 차트 · 나라 · 기간의 {영상 키: 순위} (가까운 날부터)."""
    out = []
    for f in sorted(MARKET.glob("ytcharts_*.json"), reverse=True):
        d0 = f.name[9:19]
        if d0 >= (day or "9999"):
            continue
        for c in (jload(f, {}).get("charts") or []):
            if c.get("chart") == chart and c.get("country") == country and (c.get("period") or "weekly") == period:
                out.append((d0, {cover_key(r.get("url") or ""): r.get("rank") for r in c.get("rows") or [] if r.get("url")}))
                break
    return out


def fill_daily(c, rows):
    """인기 급상승(now) · 뮤비 일간(daily): 화면에 어제 순위 · 머문 기간이 없으면 우리 파일끼리 견줘 change · days_on(12/8 총괄).
    첫날(견줄 파일 없음)은 둘 다 null."""
    past = _yt_past(c.get("chart"), c.get("country"), c.get("period") or "weekly", c.get("date"))
    if not past:
        return
    for r in rows:
        k = cover_key(r.get("url") or "")
        if r.get("prev_rank") is None:
            pr = past[0][1].get(k)
            r["prev_rank"] = pr
            r["change"] = (pr - r["rank"]) if isinstance(pr, int) and isinstance(r.get("rank"), int) else "new"
        n = 1
        for _, m in past:
            if k in m:
                n += 1
            else:
                break
        r["days_on"] = n


# ---------------- 만들기 ----------------
def _flat_err(x):
    """오류 · 막힘 칸이 글 · 목록 · dict 어느 모양이어도 글 목록으로(비서 12/14 blocked 가 list 로 옴)."""
    if not x:
        return []
    if isinstance(x, (list, tuple)):
        return [t for e in x for t in _flat_err(e)]
    if isinstance(x, dict):
        return [" ".join(str(v) for v in x.values() if v)]
    return [str(x)]


def gather():
    charts = []
    yf, yd = latest_ytcharts()
    status = {}
    if yd.get("charts"):
        status["youtube"] = {"state": "ok", "from": yf.name, "range": next((c.get("range") for c in yd["charts"] if c.get("range")), None)}
        for c in yd["charts"]:
            rows = []
            for r in c.get("rows") or []:
                pr = r.get("prev_rank")
                rows.append({"rank": r.get("rank"), "title": r.get("title") or "", "artist": r.get("artist") or r.get("channel") or "",
                             "title_ko": r.get("title_ko"), "cover_local": r.get("cover_local"),
                             "cover_src": r.get("cover") if str(r.get("cover") or "").startswith("https://") else None,
                             "n": r.get("views"), "nl": "조회수", "n_text": r.get("views_text"),
                             "change": (pr - r["rank"]) if isinstance(pr, int) and isinstance(r.get("rank"), int) else ("new" if r.get("trend") == "new" or pr is None else None),
                             "prev_rank": pr, "weeks": r.get("weeks_on_chart"), "url": r.get("url")})
            if (c.get("period") or "weekly") in ("now", "daily"):
                for r in rows:  # 화면에 없는 칸 → 우리 파일끼리 견줘 채움(아래 fill_daily) · 'new' 로 잘못 두지 않게 비움
                    if r.get("prev_rank") is None:
                        r["change"] = None
                fill_daily({"chart": c.get("chart"), "country": c.get("country"), "period": c.get("period"), "date": yd.get("date")}, rows)
            charts.append({"platform": "youtube", "chart": c.get("chart"), "country": c.get("country"), "period": c.get("period") or "weekly",
                           "range": c.get("range"), "date": yd.get("date"), "read_at": c.get("read_at") or yd.get("read_at"),
                           "url": c.get("url"), "rows": rows})  # read_at = 그 차트를 읽은 분 단위 시각(12/14)
    else:
        status["youtube"] = {"state": "없음", "why": "ytcharts 파일이 아직 없어요(비서 2 월요일 읽기)"}
    for plat, chart, nl, period in (("youtube", "music_videos", "조회수", "daily"), ("tiktok", "sounds", "사용 수", "weekly")):
        got = db_sounds(plat)
        if plat == "tiktok":
            status["tiktok"] = {"state": "ok" if got else "없음", "date": max((v["date"] for v in got.values()), default=None),
                                "countries": sorted(got)}
        for reg, v in sorted(got.items()):
            rows = []
            for r in v["rows"]:
                ex = r["ex"]
                if plat == "youtube":
                    t, a = split_mv(r["title"], ex.get("channel"))
                    n = ex.get("views")
                    src = ex.get("thumb")
                else:
                    t, a, n, src = r["title"], ex.get("artist") or "", ex.get("usage"), ex.get("cover")
                ch = (r["prev"] - r["rank"]) if r["prev"] else ("new" if r["had_prev"] else None)
                rows.append({"rank": r["rank"], "title": t, "artist": a, "title_ko": None, "cover_local": None,
                             "cover_src": src if str(src or "").startswith("https://") else None,
                             "n": n, "nl": nl, "change": ch, "url": r["url"], "orig_title": r["title"] if plat == "youtube" else None})
            charts.append({"platform": plat, "chart": chart, "country": reg, "period": period, "date": v["date"], "rows": rows})
    for c in charts:  # 원래 있던 세 출처에 이름표
        c["src"] = "ytcharts" if c["platform"] == "youtube" and c["chart"] != "music_videos" else ("yt_music_videos" if c["platform"] == "youtube" else "tiktok_sounds")
    srcs = {}
    now = datetime.now().astimezone().isoformat(timespec="minutes")
    for key in ("ytcharts", "yt_music_videos", "tiktok_sounds"):
        cs = [c for c in charts if c["src"] == key]
        nm, tr, _ = SRC[key]
        srcs[key] = {"name": nm, "trust": tr, "state": "ok" if cs else "없음", "rows": sum(len(c["rows"]) for c in cs),
                     "read_at": max((c.get("date") or "" for c in cs), default=None)}
    for key, (cs, errs, state) in web_sources().items():
        nm, tr, _ = SRC[key]
        charts.extend(cs)
        srcs[key] = {"name": nm, "trust": tr, "state": state if not (state == "ok" and errs) else "일부 실패", "rows": sum(len(c["rows"]) for c in cs),
                     "read_at": max((c.get("read_at") or "" for c in cs), default=None), "error": "; ".join(errs)[:300] or None}
    for key, (cs, errs, state, nm, tr, fname) in ext_sources().items():
        charts.extend(cs)
        srcs[key] = {"name": nm, "trust": tr, "state": state, "rows": sum(len(c["rows"]) for c in cs),
                     "read_at": max((c.get("read_at") or c.get("date") or "" for c in cs), default=None), "file": fname,
                     "error": "; ".join(_flat_err(errs))[:300] or None}
    cs, errs, state, fname = spytrend_audio()
    charts.extend(cs)
    srcs["spytrend_ig_audio"] = {"name": SRC["spytrend_ig_audio"][0], "trust": "제3자", "state": state, "rows": sum(len(c["rows"]) for c in cs),
                                 "read_at": max((c.get("read_at") or "" for c in cs), default=None), "file": fname,
                                 "error": "; ".join(errs) or (None if cs else "릴스 줄에 audio 칸이 아직 없어요(다음 Spytrend 회차부터)")}
    for key in SRC:
        if key not in srcs:
            nm, tr, _ = SRC[key]
            srcs[key] = {"name": nm, "trust": tr, "state": "없음", "rows": 0, "read_at": None, "error": "아직 읽은 파일이 없어요(비서 읽기 대기)"}
    for c in charts:
        c["trust"] = srcs.get(c["src"], {}).get("trust") or SRC.get(c["src"], (None, "제3자"))[1]
        c.setdefault("read_at", c.get("date"))
    ORDER = {"US": 0, "KR": 1, "JP": 2, "BR": 3, "GB": 4, "ID": 5}
    SO = {k: i for i, k in enumerate(SRC)}
    charts.sort(key=lambda c: (ORDER.get(c.get("country"), 6), SO.get(c["src"], 99), c.get("chart") or ""))  # 사용자 12/8: 미국 먼저
    miss = [cc for cc in ("US", "KR", "JP", "BR", "GB") if cc not in {c["country"] for c in charts if c["src"] == "tiktok_sounds"}]
    status["tiktok_missing"] = {cc: ("음원 수집(Apify actor)이 영국을 지원하지 않아요" if cc == "GB" else "대시보드 음원 수집에 이 나라 줄이 아직 없어요") for cc in miss}
    status["checked_at"] = now
    status["sources"] = srcs
    status["instagram"] = {
        "state": "준비 중",
        "why": "무료로 읽을 길이 아직 없어요 — Spytrend 음원 목록은 기본 화면이 없고(404 · 나라 바꾸기는 계정당 1번) · "
               "HypeAuditor 는 계정 순위만 · Meta Graph API(business_discovery)와 우리 IG 수집 글에는 오디오 이름 칸이 없어요.",
        "next": "비서가 이미 여는 Spytrend 인기 릴스 12쪽에서 화면 아래 오디오 이름(가수 · 곡)을 같이 적으면 IG 인기 오디오 목록을 만들 수 있어요(총괄에 제안).",
    }
    igok = [k for k in ("ig_creators", "ig_weekly", "spytrend_ig_audio") if srcs.get(k, {}).get("state") == "ok"]
    if igok:
        status["instagram"] = {"state": "ok", "from": igok, "note": "공개 공식 차트가 없어 @creators 글 · 제3자 주간 목록을 '참고' 등급으로 써요"}
    return charts, status


def covers(charts):
    ti = (jload(MARKET / "thumbs_index.json", {}) or {}).get("items") or {}
    for c in charts:
        for r in c["rows"]:
            if r.get("cover_local") and (MARKET / r["cover_local"]).exists():
                continue
            e = ti.get(cover_key(r.get("url") or "")) or ti.get(r.get("url") or "")
            img = e.get("img") if isinstance(e, dict) else None
            r["cover_local"] = img if img and (MARKET / img).exists() else None


def moods(charts, ask_new=True):
    mm = jload(REPO / "data" / "music_mood.json", {}) or {}
    songs, ids = mm.get("songs") or {}, mm.get("ids") or {}
    cache = jload(MOODC, {})
    todo, seen = [], set()
    for c in charts:
        for r in c["rows"]:
            k = music_mood.song_key(r["title"], r["artist"])
            r["song_key"] = k
            r["id"] = rec_id(r["title"], r["artist"])
            eid = (r.get("url") or "").rsplit("-", 1)[-1] if c["platform"] == "tiktok" else None
            m = (songs.get(ids.get(eid or "", "")) or songs.get(k) or {})
            if "mood" in m:
                r["mood"] = m["mood"]
            elif k in cache:
                r["mood"] = cache[k]
            else:
                r["mood"] = None
                if k and k not in seen:
                    seen.add(k)
                    todo.append((k, r["title"], r["artist"]))
    if not (ask_new and todo):
        return 0
    pairs, examples = music_mood.load_team()
    try:
        team = json.loads(music_mood.TEAM.read_text())["moods"]
        moods_txt = "\n".join(f"- {m}: {team[m]['name']} — {team[m]['desc']} · 예: {' / '.join(examples[m])}" for m in music_mood.MOODS)
    except (OSError, ValueError, KeyError):
        log("분위기: 설명 파일을 못 읽어 건너뜀")
        return 0
    new = 0
    todo = todo[:MOOD_MAX]
    for i in range(0, len(todo), music_mood.BATCH):
        batch = todo[i:i + music_mood.BATCH]
        try:
            got = {x.get("key"): x.get("mood") for x in music_mood.ask(batch, moods_txt) if isinstance(x, dict)}
        except Exception as e:  # noqa: BLE001
            log(f"분위기 묶음 실패 {type(e).__name__} · 다음에 다시")
            continue
        for k, _, _ in batch:
            if k in got:
                cache[k] = got[k] if got[k] in music_mood.MOODS else None
                new += 1
        jsave(MOODC, cache)
    for c in charts:
        for r in c["rows"]:
            if r["mood"] is None and r["song_key"] in cache:
                r["mood"] = cache[r["song_key"]]
    return new


def enrich_itunes(charts, budget=PER_RUN):
    cache = jload(ITC, {})
    now = datetime.now()
    tried = 0
    order = []
    for c in charts:  # 위 순위부터
        for r in c["rows"]:
            order.append((r.get("rank") or 999, c.get("country"), r))
    order.sort(key=lambda x: x[0])
    for _, cc, r in order:
        e = cache.get(r["id"])
        if e and (e.get("found") or e.get("at", "") > (now - timedelta(days=RETRY_DAYS)).isoformat()):
            continue
        if tried >= budget:
            continue
        try:
            got = itunes_id(r["apple_id"], cc) if r.get("apple_id") else itunes(r["title"], r["artist"], cc)
        except Exception as ex:  # noqa: BLE001  막히면 이번 회차는 여기까지
            log(f"iTunes 멈춤({type(ex).__name__}) · 찾은 만큼만")
            break
        got["at"] = now.isoformat(timespec="seconds")
        cache[r["id"]] = got
        tried += 1
        if tried % 20 == 0:
            jsave(ITC, cache)
    jsave(ITC, cache)
    found = total = 0
    for _, _, r in order:
        total += 1
        e = cache.get(r["id"]) or {}
        if e.get("found"):
            found += 1
            r["preview"], r["itunes_url"], r["itunes_cover"] = e.get("preview"), e.get("url"), e.get("cover")
            r["genre"], r["year"] = r.get("genre") or e.get("genre"), r.get("year") or e.get("year")
            r["_alt"] = music_mood.song_key(e.get("it") or "", e.get("ia") or "")
    pending = sum(1 for _, _, r in order if r["id"] not in cache)
    return {"found": found, "tried": tried, "total": total, "pending": pending}


# ---------------- 곡마다 같은 곡을 쓴 영상 위 3(12/8 총괄 · 사용자 '음원마다 조회수 위 영상 3개') ----------------
_GENERIC = re.compile(r"^(original sound|오리지널 사운드|som original|sonido original|son original|オリジナル楽曲|原声|video|what|love|intro)\b")


def video_pool():
    """이미 모은 영상만(비용 0): 브리프 ④ 음원 카드 rep · trends.db TikTok 영상(music 칸) · YouTube 영상 · 쇼츠 · 주간 · Spytrend 릴스 audio.
    → (by_url{음원 · 곡 주소: [영상]}, by_title{정규화 곡 제목: [영상]}, yt[(정규화 영상 제목 · 채널, 영상)])"""
    ti = (jload(MARKET / "thumbs_index.json", {}) or {}).get("items") or {}

    def thumb(u, t=None):
        e = ti.get(cover_key(u)) or ti.get(u) or {}
        img = e.get("img") if isinstance(e, dict) else None
        if img and img.startswith("https://"):
            return {"thumb": img}
        if img and (MARKET / img).exists():
            return {"thumb_local": img}
        if t and str(t).startswith("https://") and "tiktokcdn" not in t:
            return {"thumb": t}
        return {}

    def posted_of(u, pub=None):
        if pub:
            return str(pub)[:10]
        try:
            import posted as _p
            return _p.id_date(u)[0]
        except Exception:  # noqa: BLE001
            return None
    by_url, by_title, yt = {}, {}, []
    fs = sorted(MARKET.glob("brief_2*.json"))
    if fs:
        for sec in jload(fs[-1], {}).get("sections") or []:
            if sec.get("key") != "sounds":
                continue
            for pl in sec.get("platforms") or []:
                for it in pl.get("items") or []:
                    for r in it.get("rep") or []:
                        if not r.get("url"):
                            continue
                        plat = "youtube" if "youtu" in r["url"] else ("tiktok" if "tiktok.com" in r["url"] else pl.get("platform"))
                        v = {"platform": plat, "title": r.get("title"), "url": r["url"], "views": r.get("views"),
                             "account": (re.search(r"tiktok\.com/@([^/]+)", r["url"]) or [None, None])[1], "posted": posted_of(r["url"]),
                             **({"thumb_local": r["thumb_local"]} if r.get("thumb_local") else thumb(r["url"]))}
                        if it.get("url"):
                            by_url.setdefault(cover_key(it["url"]), []).append(v)
    db = REPO / "data" / "trends.db"
    if db.exists():
        c = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=10)
        cut = (datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d")
        for plat, kind, title, url, extra in c.execute(
                "select platform, kind, title, url, extra from items where date>=? and ((platform='tiktok' and kind='video') "
                "or (platform='youtube' and kind in ('video','shorts','week')))", (cut,)).fetchall():
            try:
                ex = json.loads(extra or "{}") or {}
            except ValueError:
                ex = {}
            if not url:
                continue
            v = {"platform": plat, "title": title, "url": url, "views": ex.get("views"), "account": ex.get("author") or ex.get("channel"),
                 "posted": posted_of(url, ex.get("published")), **thumb(url, ex.get("thumb"))}
            if plat == "tiktok":
                mt = music_mood.norm(ex.get("music") or "")
                if len(mt) >= 6 and not _GENERIC.match(mt):
                    by_title.setdefault(mt, []).append(v)
            else:
                yt.append((music_mood.norm(title), music_mood.norm(ex.get("channel") or ""), v))
        c.close()
    fs = sorted(f for f in MARKET.glob("spytrend_*.json") if re.match(r"spytrend_\d{4}-\d\d-\d\d\.json$", f.name))
    if fs:
        d = jload(fs[-1], {})
        for key in ("reels", "reels_kr"):
            blk = d.get(key) or {}
            for x in (blk.get("items") if isinstance(blk, dict) else blk) or []:
                a = re.sub(r"^[♪♫\s]+", "", str((x or {}).get("audio") or "")).strip() if isinstance(x, dict) else ""
                if not a or x.get("audio_original") or not x.get("url"):
                    continue
                parts = re.split(r"\s+[·•]\s+", a, maxsplit=1)
                t = parts[1] if len(parts) == 2 else a
                v = {"platform": "instagram", "title": x.get("card_title") or x.get("title"), "url": x["url"], "views": x.get("views"),
                     "account": x.get("account"), "posted": str(x.get("taken_at") or "")[:10] or None, **thumb(x["url"])}
                if len(music_mood.norm(t)) >= 3:
                    by_title.setdefault(music_mood.norm(t), []).append(v)
    return by_url, by_title, yt


def match_vids(r, pool):
    by_url, by_title, yt = pool
    out = list(by_url.get(cover_key(r["url"]), [])) if r.get("url") else []
    t, a = music_mood.norm(r.get("title")), music_mood.norm(r.get("artist"))
    if len(t) >= 4:
        out += by_title.get(t, [])
        at = [w for w in a.split() if len(w) >= 3]
        for vt, ch, v in pool[2]:
            if t in vt and (not at or any(w in vt or w in ch for w in at)) and (len(t) >= 6 or at):
                out.append(v)
    if r.get("platform") == "youtube" and str(r.get("url") or "").startswith("https://www.youtube.com/watch") and r.get("chart") in ("songs", "music_videos", "top_videos", "trending"):
        out.append({"platform": "youtube", "title": r.get("orig_title") or r.get("title"), "url": r["url"], "views": r.get("n"),
                    "account": r.get("artist"), "posted": None, **({"thumb_local": r["cover_local"]} if r.get("cover_local") else {})})
    return out


PICKS = {}
DATES = {}


def finish(charts):
    """같은 곡 묶기(곡 키 + iTunes 영어 표기 키로 이어 붙임) → 줄마다 sources · hits · hit_score."""
    par = {}

    def f(x):
        while par.setdefault(x, x) != x:
            par[x] = par[par[x]]
            x = par[x]
        return x
    for c in charts:
        for r in c["rows"]:
            ks = [k for k in (r.get("song_key"), r.get("_alt")) if k and len(k) >= 3]
            for k in ks[1:]:
                par[f(ks[0])] = f(k)
            for k in ks[:1]:
                f(k)
    where, pts, gv, alt = {}, {}, {}, {}
    PICKS.clear()
    PICKS.update(jload(HIST / "music_yt_pick.json", {}))
    DATES.clear()
    DATES.update(jload(HIST / "music_yt_dates.json", {}))
    try:
        pool = video_pool()
    except Exception as e:  # noqa: BLE001
        log(f"영상 모으기 건너뜀: {type(e).__name__}")
        pool = ({}, {}, [])
    for c in charts:
        n = max(len(c["rows"]), 1)
        for r in c["rows"]:
            g = f(r["song_key"]) if r.get("song_key") else None
            r["_g"] = g
            if not g:
                continue
            if r.get("nl") == "조회수" and isinstance(r.get("n"), (int, float)) and r["n"] > (alt.get(g, (0,))[0]):
                alt[g] = (r["n"], c["src"], c["chart"], c["country"], c["trust"])
            r["platform"], r["chart"] = c["platform"], c["chart"]
            for v in match_vids(r, pool):
                gv.setdefault(g, {})
                if v["url"] not in gv[g] or (v.get("views") or 0) > (gv[g][v["url"]].get("views") or 0):
                    gv[g][v["url"]] = v
            where.setdefault(g, []).append({"src": c["src"], "trust": c["trust"], "platform": c["platform"], "chart": c["chart"],
                                            "country": c["country"], "rank": r["rank"]})
            w = 1.0 - 0.7 * ((r.get("rank") or n) - 1) / max(n - 1, 1)
            pts.setdefault(g, {})
            key = (c["src"], c["chart"], c["country"])
            pts[g][key] = max(pts[g].get(key, 0), TRUST_PT.get(c["trust"], 1) * w)
    score = {g: sum(v.values()) for g, v in pts.items()}
    top = max(score.values(), default=1) or 1
    for c in charts:
        for r in c["rows"]:
            me = (c["src"], c["platform"], c["chart"], c["country"])
            r["src"], r["platform"], r["chart"], r["country"] = me  # 줄만 줍는 쪽(음악 팀 recommend.py)도 바로 쓰게
            r["trust"], r["read_at"] = c["trust"], c.get("read_at")
            g = r.pop("_g", None)
            r.pop("_alt", None)
            r.pop("apple_id", None)
            ws = where.get(g, [])
            r["sources"] = [w for w in ws if (w["src"], w["platform"], w["chart"], w["country"]) != me]
            r["hits"] = len({w["src"] for w in ws}) or 1
            if r.get("n") is None and r.get("n_text") and g in alt:  # '<10K' 처럼 가려진 줄 → 같은 곡의 다른 차트 조회수를 '참고'로
                v, asrc, ach, acc, atr = alt[g]
                r["n_ref"], r["n_ref_src"] = v, f"{SRC.get(asrc, (asrc,))[0]} · {ach} · {acc}"
                r["n_ref_trust"] = "제3자" if atr != "공식" else "공식"
            vs = sorted((gv.get(g) or {}).values(), key=lambda v: -(v.get("views") or 0))[:3]
            pk = PICKS.get(r.get("id")) or {}
            if pk.get("url") and not any("youtube.com" in (v.get("url") or "") or "youtu.be" in (v.get("url") or "") for v in vs):
                # 12/15 영상 없는 곡: yt-dlp 검색으로 고른 YouTube 공식 영상을 맨 앞에(첫 번째 = 화면이 바로 틀 영상 · music_yt_pick.py)
                vs = [{"platform": "youtube", "title": pk.get("title"), "url": pk["url"], "views": pk.get("views"), "views_at": pk.get("views_at"),
                       "account": pk.get("channel"), "pick": pk.get("kind")}] + vs[:2]
                r["yt_views"] = {"n": pk.get("views"), "at": pk.get("views_at"), "url": pk["url"], "title": pk.get("title")}
            isyt = lambda v: "youtube.com" in (v.get("url") or "") or "youtu.be" in (v.get("url") or "")
            if str(r.get("url") or "").startswith("https://www.youtube.com/watch") and not any(v.get("url") == r["url"] for v in vs):
                vs = [{"platform": "youtube", "title": r.get("orig_title") or r.get("title"), "url": r["url"], "views": r.get("n") if r.get("nl") == "조회수" else None,
                       "account": r.get("artist")}] + vs[:2]
            vs = [v for v in vs if isyt(v)] + [v for v in vs if not isyt(v)]  # 12/15 사용자: 재생 영상은 YouTube 가 1순위(vids[0])
            r["vd_src"] = (("youtube" if isyt(vs[0]) else (vs[0].get("platform") or "other")) if vs else None)
            if vs and isyt(vs[0]):  # 12/15 업로드 날짜(published · YYYY-MM-DD · music_yt_dates.py · 영상 줄 posted 가 있으면 그것)
                mm = re.search(r"(?:v=|youtu\.be/|/shorts/)([\w-]{11})", vs[0].get("url") or "")
                pub = (DATES.get(mm.group(1)) or {}).get("d") if mm else None
                pub = pub or (vs[0].get("posted") if re.fullmatch(r"\d{4}-\d\d-\d\d", str(vs[0].get("posted") or "")) else None)
                if pub:
                    vs[0] = dict(vs[0], published=pub)
                    if r.get("yt_views") and r["yt_views"].get("url") == vs[0].get("url"):
                        r["yt_views"]["published"] = pub
            r["vids"] = [{k: v for k, v in x.items() if v is not None} for x in vs]
            if r.get("n") is None and not r.get("n_ref") and vs and vs[0].get("views"):  # 조회수 칸이 늘 있게(12/15) · 출처 = 그 영상
                r["n_ref"], r["n_ref_src"], r["n_ref_trust"] = vs[0]["views"], f"YouTube 영상 · {vs[0].get('title') or ''}"[:80], "제3자"
                if vs[0].get("views_at"):
                    r["n_ref_at"] = vs[0]["views_at"]
            r["hit_score"] = round(100 * score.get(g, 0) / top) if g else 0
            src = r.pop("cover_src", None)
            if "tiktokcdn" in (src or ""):  # 서명 주소는 며칠 뒤 깨짐 → iTunes 표지를 먼저
                src = None
            r["cover"] = None if r.get("cover_local") else (r.get("itunes_cover") or src)
            for k in [k for k, v in r.items() if v is None and k not in ("cover_local", "n", "change", "mood", "cover")]:
                r.pop(k)
    rows = [r for c in charts for r in c["rows"]]
    finish.vids_fill = {"rows": len(rows), "with_vids": sum(1 for r in rows if r.get("vids")),
                        "top10": sum(1 for c in charts for r in c["rows"] if (r.get("rank") or 99) <= 10),
                        "top10_with_vids": sum(1 for c in charts for r in c["rows"] if (r.get("rank") or 99) <= 10 and r.get("vids"))}
    return len({f(r["song_key"]) for c in charts for r in c["rows"] if r.get("song_key")})


def build(ask_new=True, budget=PER_RUN):
    charts, status = gather()
    covers(charts)
    nm = moods(charts, ask_new)
    it = enrich_itunes(charts, budget)
    n = finish(charts)
    team = jload(music_mood.TEAM, {}).get("moods") or {}
    doc = {"version": 1, "updated": datetime.now().strftime("%Y-%m-%d"), "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
           "moods": {m: (team.get(m) or {}).get("name") or m for m in music_mood.MOODS},
           "sources": status.pop("sources", {}), "status": dict(status, vids=getattr(finish, "vids_fill", None)), "charts": charts, "songs_n": n,
           "itunes": {k: it[k] for k in ("found", "total")}}
    return doc, nm, it


def same(a, b):
    strip = lambda d: {k: v for k, v in (d or {}).items() if k not in ("generated_at", "updated")}
    return strip(a) == strip(b)


def run(push=True, budget=PER_RUN):
    t0 = time.time()
    doc, nm, it = build(budget=budget)
    out = REPO / OUT_REL
    old = jload(out, {})
    if same(doc, old):
        log(f"바뀐 것 없음 · iTunes {it['found']}/{it['total']} · 남은 곡 {it['pending']}")
        return False, it
    import china_explain
    lock = china_explain.lock_wait() if push else None
    if push and lock is None:
        log("잠금을 못 얻어 이번엔 못 올림")
        return False, it
    try:
        g = china_explain.git
        if push and g(REPO, "pull", "-q", "--rebase", "--autostash", "origin", "main").returncode:
            log("pull 실패 · 이번엔 못 올림")
            return False, it
        jsave(out, doc)
        msg = (f"곡 {doc['songs_n']} · 차트 {len(doc['charts'])} · iTunes {it['found']}/{it['total']} · 새 분위기 {nm} · "
               f"{round(time.time() - t0)}초")
        if not push:
            log(f"썼음(올리지 않음) · {msg}")
            return True, it
        g(REPO, "add", "--", OUT_REL)
        g(REPO, "commit", "-q", "-m", f"market: 🎵 인기 음원 {doc['songs_n']}곡 · iTunes {it['found']}/{it['total']}({datetime.now():%m-%d %H:%M})")
        for _ in range(3):
            if g(REPO, "push", "-q", "origin", "main").returncode == 0:
                log(f"올림 · {msg}")
                return True, it
            g(REPO, "pull", "-q", "--rebase", "origin", "main")
        log("push 실패 · 다음 때 같이(commit 은 남김)")
        return True, it
    finally:
        if lock:
            lock.close()


def sig():
    yf, _ = latest_ytcharts()
    db = REPO / "data" / "trends.db"
    try:
        c = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=10)
        d = c.execute("select max(date) from items where kind='sound'").fetchone()[0]
        c.close()
    except sqlite3.Error:
        d = None
    ext = max([int(f.stat().st_mtime) for f in MARKET.glob("music_*_*.json")] + [int(f.stat().st_mtime) for f in MARKET.glob("spytrend_*.json")] + [0])
    return f"{yf.name if yf else ''}:{int(yf.stat().st_mtime) if yf else 0}:{d}:{ext}"


def due():
    """자료가 바뀌었거나 · 오늘 아직이거나 · iTunes 남은 곡이 있고 1시간 지났으면 True."""
    st = jload(STATE, {})
    if st.get("sig") != sig() or st.get("day") != datetime.now().strftime("%Y-%m-%d"):
        return True
    return st.get("pending", 0) > 0 and st.get("at", "") < (datetime.now() - timedelta(hours=1)).isoformat()


def daily():
    lk = open(HIST / ".music_charts.lock", "w")
    try:
        fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return
    if not due():
        return
    try:
        s = sig()
        _, it = run()
        jsave(STATE, {"sig": s, "day": datetime.now().strftime("%Y-%m-%d"), "at": datetime.now().isoformat(timespec="seconds"),
                      "pending": it.get("pending", 0), "found": it.get("found"), "total": it.get("total")})
    except Exception as e:  # noqa: BLE001  실패해도 지난 파일은 그대로
        log(f"인기 음원 실패: {type(e).__name__}: {str(e)[:120]}")


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--daily", action="store_true", help="맥 올리기 작업용(필요할 때만)")
    ap.add_argument("--dry", action="store_true", help="올리지 않고 파일만")
    ap.add_argument("--budget", type=int, default=PER_RUN, help="이번에 새로 찾을 iTunes 곡 수")
    a = ap.parse_args()
    if a.daily:
        daily()
    else:
        run(push=not a.dry, budget=a.budget)
