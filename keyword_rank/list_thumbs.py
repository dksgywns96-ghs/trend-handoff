#!/usr/bin/env python3
"""플랫폼 탭 목록 줄마다 대표 썸네일(총괄 지시 · 사용자 요청 2026-12-08).

대시보드 플랫폼 탭(YouTube · TikTok · Instagram · 빌리·도우인)의 목록 줄 그림 자료를 한 파일로 모은다.
결과: data/market/thumbs_index.json
  {"version":1, "updated":"…", "items": {"<줄 주소 또는 name:플랫폼:이름>": {"img": 경로, "src": 출처, "seen": 날짜}}}
  img = data/market 기준 상대 경로(thumbs/<해시>.jpg · covers/<해시>.jpg) 또는 YouTube 는 i.ytimg 주소 그대로(받지 않음).
  주소가 없는 줄(Spytrend 해시태그 등)의 키는 "name:instagram:fyp" 모양(소문자 · # 뺌).
찾는 순서: YouTube = i.ytimg 주소 / 빌리 · 도우인 = 올려 둔 cover_local / TikTok · IG 영상 = 계정 추적 DB 그림 파일 →
  목록에 딸린 cover 주소 → TikTok 영상만 yt-dlp 표지 / 해시태그 = 그 태그를 단 대표 영상 그림(우리 자료 안에서) /
  음원 = 목록 cover → iTunes 검색 / 계정 = 계정 추적 DB 프로필 그림(이미 가진 것만).
- 받은 그림은 data/market/thumbs/<sha1(키)[:16]>.jpg 긴 변 160px. 하루 새로 받기 최대 400개.
- 못 찾은 줄은 3일 동안 다시 찾지 않음(history/list_thumbs_miss.json).
- 30일 동안 목록에 안 나온 줄은 색인에서 빼고 그 thumbs/ 파일도 지움(covers/ 는 market_upload 몫이라 그대로).
- API 새 호출 0 · Apify 0 · 빌리 · 도우인 API · 페이지는 열지 않음(yt-dlp 는 TikTok 영상 주소에만).
보통 market_upload.py 가 올리기 · AI 설명 뒤에 부른다(30분마다 · 할 일 없으면 금방 끝남).
로그: keyword_rank/history/list_thumbs.log
"""
import hashlib
import json
import re
import sqlite3
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
REPO = Path.home() / "trend-explain-repo"
MARKET = REPO / "data" / "market"
OUT_REL = "data/market/thumbs_index.json"
TRACKER = ROOT / "account_tracker" / "data" / "tracker.db"
TRACKER_THUMBS = ROOT / "account_tracker" / "data" / "thumbs"
LOG = HERE / "history" / "list_thumbs.log"
MISS = HERE / "history" / "list_thumbs_miss.json"
PX = 480  # 12/14 카드 화질: 160 → 480(총괄 요청 · 용량 때문에 covers 보다 작게)
DAY_MAX = 1000  # 12/8 밤 400 → 1000(IG · 표지 고침 되짚기 · 한 장 약 7KB)
KEEP_DAYS = 30
MISS_DAYS = 3
PUSHF = HERE / "history" / "list_thumbs_push.json"
PUSH_MIN, PUSH_HOURS, PUSH_DAY_MAX = 5, 3, 6  # 새 그림 5장 이상 또는 마지막 올림 3시간 뒤 · 하루 6번까지(자동 배포 · Actions 시간 아끼기 · 12/8 총괄)
sys.path.insert(0, str(HERE))


def log(msg):
    line = f"{datetime.now():%F %T} {msg}"
    print(line, flush=True)
    LOG.parent.mkdir(exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def h16(s):
    return hashlib.sha1(str(s).encode()).hexdigest()[:16]


def jload(p, default=None):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return default


def latest(prefix):
    fs = sorted(f for f in MARKET.glob(f"{prefix}_*.json") if re.fullmatch(rf"{prefix}_\d{{4}}-\d{{2}}(-\d{{2}})?\.json", f.name))
    return (fs[-1], jload(fs[-1], {})) if fs else (None, {})


def ro(db):
    return sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=10, check_same_thread=False)


def yt_id(url):
    m = re.search(r"(?:v=|youtu\.be/|/shorts/|/vi/)([\w-]{11})", str(url or ""))
    return m[1] if m else None


def ytimg(vid):
    return f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg"


GOOD_BYTES = 4096  # 이보다 작은 받은 그림은 까만 · 빈 그림이 잦아 다음 후보로(12/8 총괄)


def flat(b):
    """그림이 한 색(까만 · 흰 · 회색)이면 True. sips 로 8×8 BMP 로 줄여 밝기 퍼짐을 봄(PIL 없이)."""
    import tempfile
    if not b:
        return True
    with tempfile.TemporaryDirectory() as td:
        src, out = Path(td) / "a.img", Path(td) / "a.bmp"
        src.write_bytes(b)
        r = subprocess.run(["/usr/bin/sips", "-s", "format", "bmp", "-z", "8", "8", str(src), "--out", str(out)],
                           capture_output=True, timeout=30)
        if r.returncode or not out.exists():
            return False  # 모르면 버리지 않음
        d = out.read_bytes()
    off = int.from_bytes(d[10:14], "little")
    bpp = int.from_bytes(d[28:30], "little") // 8 or 3
    px = d[off:off + 64 * bpp]
    lum = [(px[i] + px[i + 1] + px[i + 2]) / 3 for i in range(0, len(px) - 2, bpp)]
    return not lum or max(lum) - min(lum) < 14


def good(b):
    return bool(b) and len(b) >= GOOD_BYTES and not flat(b)


def pick(cands):
    """후보(바이트를 돌려주는 함수, 출처)를 차례로 · 좋은 그림(4KB 이상 · 한 색 아님)이 먼저 · 없으면 한 색만 아닌 작은 그림."""
    spare = None
    for fn, src in cands:
        try:
            b = fn()
        except Exception:  # noqa: BLE001
            b = None
        if not b:
            continue
        if good(b):
            return b, src
        if spare is None and not flat(b):
            spare = (b, src)
    return spare or (None, None)


_IGL = None


def ig_lookup(url):
    """계정 추적 ig_cover_lookup.json(바깥 IG 게시물 → 그 계정 최근 게시물 표지 사본)에서 같은 게시물 코드의 그림."""
    global _IGL
    if _IGL is None:
        _IGL = {}
        d = jload(ROOT / "account_tracker" / "data" / "ig_cover_lookup.json", {}) or {}
        for u, v in (d.get("items") or {}).items():
            m = re.search(r"instagram\.com/(?:[\w.]+/)?(?:reel|p)/([\w-]+)", u)
            if m and isinstance(v, dict) and v.get("thumb"):
                _IGL[m[1]] = v["thumb"]
    m = re.search(r"instagram\.com/(?:[\w.]+/)?(?:reel|p)/([\w-]+)", str(url or ""))
    tf = _IGL.get(m[1]) if m else None
    if tf and re.fullmatch(r"ig/[0-9A-Za-z_-]{1,60}\.jpg", tf) and (TRACKER_THUMBS / tf).is_file():
        return (TRACKER_THUMBS / tf).read_bytes()
    return None


_EXTREP = None


def ext_rep_covers(tag):
    """비서가 읽은 브리프 대표 영상(market_ext/brief_rep_*.json · 최근 2개)의 표지 주소 중 그 태그 카드 것."""
    global _EXTREP
    if _EXTREP is None:
        _EXTREP = {}
        for f in sorted((ROOT / "market_ext").glob("brief_rep_2*.json"))[-2:]:
            for u, lst in ((jload(f, {}) or {}).get("items") or {}).items():
                m = re.search(r"tiktok\.com/tag/([^/?#]+)", u)
                if m:
                    from urllib.parse import unquote
                    _EXTREP.setdefault(unquote(m[1]).lower(), []).extend(
                        r.get("cover") for r in lst or [] if isinstance(r, dict) and r.get("cover"))
    return _EXTREP.get(tag, [])


# ── 목록 모으기: (목록 이름, 키, 정보) ─────────────────────────────
def collect_rows():
    """화면에 나오는 목록 줄 → [(list, key, info)] · info = {kind, platform, url, title, cover, thumb, tag, artist}."""
    rows = []

    def add(lst, kind, plat, url=None, name=None, **kw):
        key = url or (f"name:{plat}:{str(name).lstrip('#').lower()}" if name else None)
        if key:
            rows.append((lst, key, {"kind": kind, "platform": plat, "url": url, "name": name, **kw}))

    # A. 대시보드 trends.db(가장 최근 날짜)
    db = REPO / "data" / "trends.db"
    if db.exists():
        c = ro(db)
        for plat, kind in c.execute("select distinct platform, kind from items").fetchall():
            d = c.execute("select max(date) from items where platform=? and kind=?", (plat, kind)).fetchone()[0]
            if not d or d < (date.today() - timedelta(days=21)).isoformat():
                continue
            # TikTok 영상 · 음원 표지(extra.cover)는 서명 주소라 며칠 뒤 깨짐 → 지난 30일 모든 날짜 줄을 받아 둠(총괄 12/8)
            q = ("select title, url, extra from items where platform=? and kind=? and date>=? order by date desc"
                 if plat == "tiktok" and kind in ("video", "sound") else
                 "select title, url, extra from items where platform=? and kind=? and date=?")
            arg = (date.today() - timedelta(days=KEEP_DAYS)).isoformat() if "date>=" in q else d
            for title, url, extra in c.execute(q, (plat, kind, arg)):
                ex = jload_s(extra)
                lst = f"대시보드 {plat} {kind}"
                if plat == "youtube":
                    vid = ex.get("top_video") if kind == "keyword" else yt_id(url)
                    add(lst, "yt", plat, url, title, ytid=vid, thumb=ex.get("thumb"))
                elif kind == "keyword":
                    add(lst, "tag", plat, url, title, tag=str(title or "").lstrip("#").lower())
                elif kind == "sound":
                    add(lst, "sound", plat, url, title, cover=ex.get("cover"), artist=ex.get("artist"))
                else:
                    add(lst, "video", plat, url, title, cover=ex.get("cover"), views=ex.get("views"))
        c.close()
    # B. 키워드 랭킹(해시태그 · Instagram 10 · 유행 IP)
    h = jload(REPO / "data" / "keyword_rank" / "history.json", {})
    snaps = h.get("snapshots") or []
    if snaps:
        for k, items in (snaps[-1].get("lists") or {}).items():
            plat = k.split(":")[0]
            for it in items:
                add(f"키워드 랭킹 {k}", "tag", plat, it.get("url"), it.get("title"), tag=str(it.get("key") or "").lower(),
                    thumb=it.get("thumb"), creators=it.get("creators"))  # Instagram 주제는 대표 릴스 그림 주소가 있음(서명 · 곧 만료라 바로 받음)
    ips = h.get("ip") or []
    if ips:
        for k, items in (ips[-1].get("lists") or {}).items():
            for it in items:
                add(f"유행 IP {k}", "tag", "tiktok", it.get("url"), it.get("title"), tag=str(it.get("key") or "").lower())
    # C. 바깥 순위
    for src in ("vosscore", "buzzlytics"):
        for f in sorted(MARKET.glob(f"{src}_*_*_*.json")):
            m = re.match(rf"{src}_(\w+?)_(\w+?)_(\d{{4}}-\d\d-\d\d)\.json$", f.name)
            if not m or f != max(MARKET.glob(f"{src}_{m[1]}_{m[2]}_*.json")):
                continue
            for it in (jload(f, {}).get("items") or []):
                add(f"{src} {m[1]} {m[2]}", "yt" if m[1] == "youtube" else "video", m[1], it.get("url"), it.get("title"),
                    ytid=yt_id(it.get("url")) if m[1] == "youtube" else None, views=it.get("views"))
    _, sp = latest("spytrend")
    for k in ("reels", "reels_kr"):
        for it in ((sp.get(k) or {}).get("items") or []):
            add(f"spytrend {k}", "video", "instagram", it.get("url"), it.get("title") or it.get("card_title"))
    for it in ((sp.get("hashtags") or {}).get("items") or []):
        add("spytrend hashtags", "tag", "instagram", None, it.get("name"), tag=str(it.get("name") or "").lower())
    for it in ((sp.get("sounds") or {}).get("items") or []):
        if isinstance(it, dict):
            add("spytrend sounds", "sound", "instagram", it.get("url"), it.get("title") or it.get("name"),
                artist=it.get("artist"), cover=it.get("cover"))
    for pre, plat in (("hypeauditor", "instagram"), ("hypeauditor_tiktok", "tiktok")):
        f, d = latest(pre)
        for l in (d.get("lists") or []):
            for it in (l.get("items") or []):
                add(f"{pre}", "account", plat, it.get("url"), it.get("username"))
    for pre in ("bilibili", "douyin"):
        _, d = latest(pre)
        for r in walk_rows(d):
            add(pre, "china", pre, r.get("url"), r.get("title"), cover_local=r.get("cover_local"), cover=r.get("cover"))
    _, yc = latest("ytcharts")  # 유튜브 차트(비서 2 · 표지는 market_upload 가 covers/ 로 받음 · 12/8)
    for ch in yc.get("charts") or []:
        for r in ch.get("rows") or []:
            if r.get("url"):
                add(f"ytcharts {ch.get('chart')} {ch.get('country')}", "china", "youtube", r["url"], r.get("title"),
                    cover_local=r.get("cover_local"), cover=r.get("cover"))
    for plat in ("youtube", "tiktok", "instagram"):
        _, d = latest(f"month_{plat}")
        for it in (d.get("videos") or {}).values():
            add(f"이번 달 {plat}", "yt" if plat == "youtube" else "video", plat, it.get("url"), it.get("title"),
                ytid=yt_id(it.get("url")) if plat == "youtube" else None)
    return rows


def jload_s(s):
    try:
        v = json.loads(s or "{}")
        return v if isinstance(v, dict) else {}
    except ValueError:
        return {}


def walk_rows(x):
    if isinstance(x, dict):
        if isinstance(x.get("title"), str) and x.get("url"):
            yield x
        for v in x.values():
            yield from walk_rows(v)
    elif isinstance(x, list):
        for v in x:
            yield from walk_rows(v)


# ── 그림 찾기 ─────────────────────────────────────────────
class Finder:
    def __init__(self, rows):
        self.tc = ro(TRACKER) if TRACKER.exists() else None
        self.lk = threading.Lock()
        # 태그 → 대표 영상(우리 자료 안 · 조회 큰 것): TikTok 영상 목록 제목의 #태그
        self.tt_tag = {}
        for _, key, info in rows:
            if info["kind"] == "video" and info["platform"] == "tiktok":
                for t in re.findall(r"#(\w+)", str(info.get("name") or info.get("title") or "").lower()):
                    self.tt_tag.setdefault(t, {})
                    try:
                        v = int(info.get("views") or 0)
                    except (TypeError, ValueError):
                        v = 0
                    self.tt_tag[t][key] = max(v, self.tt_tag[t].get(key, 0))
        # 도우인 热榜 · 热点榜 줄(영상 아님) → 같은 주제 영상의 우리 표지(제목 6글자 이상 겹침)
        self.dy_cov = []
        for f in sorted(MARKET.glob("douyin_2*.json"))[-3:]:
            for r in walk_rows(jload(f, {}) or {}):
                if "douyin.com/video/" in str(r.get("url")) and r.get("cover_local") and (MARKET / r["cover_local"]).is_file():
                    self.dy_cov.append((r.get("title"), r["cover_local"]))
        # 태그마다 조회수 큰 영상 먼저(그 태그 '1위 영상' · 디자인 제안 12/8)
        self.tt_tag = {t: sorted(d, key=lambda k: -d[k]) for t, d in self.tt_tag.items()}

    def q(self, sql, args):
        with self.lk:
            return self.tc.execute(sql, args).fetchall()

    def tracker_video(self, url):
        if not self.tc:
            return None
        url = str(url or "")
        try:
            m = re.search(r"tiktok\.com/@[^/]+/video/(\d+)", url)
            code = None
            if m:
                row = (self.q("select thumb_file from tt_videos where video_id=? and thumb_file is not null",
                                      (m[1],)) or [None])[0]
            else:
                code = re.search(r"instagram\.com/(?:[\w.]+/)?(?:reel|p)/([\w-]+)", url)
                if not code:
                    return None
                row = (self.q("select thumb_file from ig_media where url like ? and thumb_file is not null limit 1",
                              (f"%/{code[1]}%",)) or self.q(
                    "select thumb_file from ig_tag_media where url like ? and thumb_file is not null limit 1",
                    (f"%/{code[1]}%",)) or [None])[0]
        except sqlite3.Error:
            return None
        tf = row[0] if row else None
        if tf and re.fullmatch(r"(tt|ig)/[0-9A-Za-z_-]{1,40}\.jpg", tf) and (TRACKER_THUMBS / tf).is_file():
            return (TRACKER_THUMBS / tf).read_bytes()
        if "instagram.com" in url and code:  # 그림 파일이 없으면 계정 추적이 적어 둔 그림 주소(우리 팀 제외)
            try:
                for (th,) in self.q("select thumb from ig_media where url like ? and thumb is not null and lower(handle) not in "
                                    "(select lower(handle) from ig_accounts where own=1) union all "
                                    "select thumb from ig_tag_media where url like ? and thumb is not null limit 2",
                                    (f"%/{code[1]}%", f"%/{code[1]}%")):
                    if b := fetch(th):
                        return b
            except sqlite3.Error:
                pass
        return None

    def _file(self, tf):
        if tf and re.fullmatch(r"(tt|ig)/[0-9A-Za-z_-]{1,40}\.jpg", tf) and (TRACKER_THUMBS / tf).is_file():
            return (TRACKER_THUMBS / tf).read_bytes()
        return None

    def ig_tag_img(self, tag):
        """Instagram 태그: 계정 추적이 모은 그 태그 인기 게시물(그림 파일 → 그림 주소) → 팔로잉 게시물 글에 #태그."""
        if not self.tc or not tag:
            return None
        try:
            for tf, th in self.q("select thumb_file, thumb from ig_tag_media where (thumb_file is not null or thumb is not null) "
                                 "and (',' || lower(tags) || ',') like ? order by in_top desc, likes_max desc limit 3",
                                 (f"%,{tag},%",)):
                b = self._file(tf) or (fetch(th) if th else None)
                if b:
                    return b
            for (tf,) in self.q("select m.thumb_file from ig_media m where m.thumb_file is not null and lower(m.caption) like ? "
                                "and lower(m.handle) not in (select lower(handle) from ig_accounts where own=1) "
                                "order by m.published desc limit 3", (f"%#{tag}%",)):
                if b := self._file(tf):
                    return b
        except sqlite3.Error:
            pass
        return None

    def tt_tag_img(self, tag):
        """TikTok 태그: 계정 추적이 모은 영상 제목에 #태그 → 그 그림 파일."""
        if not self.tc or not tag:
            return None
        try:
            for (tf,) in self.q("select thumb_file from tt_videos where thumb_file is not null and lower(title) like ? "
                                "and lower(handle) not in (select lower(handle) from tt_accounts where own=1) "
                                "order by published desc limit 3", (f"%#{tag}%",)):
                if b := self._file(tf):
                    return b
        except sqlite3.Error:
            pass
        return None

    def any_tag_img(self, tag):
        """`#태그` 가 그대로 붙은 계정 추적 TikTok 제목 → 인스타 글의 그림(낱말만 든 글은 안 씀 · 총괄 12/8). 우리 팀 계정은 뺌."""
        if not self.tc or not tag:
            return None
        exact = re.compile("#" + re.escape(tag) + r"(?!\w)", re.I)
        try:
            for tx, tf in self.q("select title, thumb_file from tt_videos where thumb_file is not null and lower(title) like ? "
                                 "and lower(handle) not in (select lower(handle) from tt_accounts where own=1) "
                                 "order by published desc limit 10", (f"%#{tag}%",)):
                if exact.search(tx or "") and (b := self._file(tf)):
                    return b
            for tx, tf, th in self.q("select caption, thumb_file, thumb from ig_media where lower(caption) like ? "
                                     "and lower(handle) not in (select lower(handle) from ig_accounts where own=1) "
                                     "order by published desc limit 10", (f"%#{tag}%",)):
                if exact.search(tx or "") and (b := (self._file(tf) or (fetch(th) if th else None))):
                    return b
        except sqlite3.Error:
            pass
        return None

    def account_img(self, plat, url, name):
        if not self.tc:
            return None
        h = str(name or "").lstrip("@").lower()
        try:
            if plat == "tiktok":
                row = (self.q("select thumb from tt_accounts where lower(handle) in (?, ?)", (h, "@" + h)) or [None])[0]
            else:
                row = (self.q("select thumb from ig_accounts where lower(handle)=?", (h,)) or [None])[0]
        except sqlite3.Error:
            return None
        return fetch(row[0]) if row and row[0] else None

    def find(self, info, cache):
        """(바이트 또는 경로 문자열, 출처) · 못 찾으면 (None, None)."""
        k, url = info["kind"], info.get("url")
        if k == "yt":
            vid = info.get("ytid") or yt_id(info.get("thumb"))
            if vid:
                return ytimg(vid), "YouTube"
            return None, None
        if k == "china":
            cl = info.get("cover_local")
            if cl and (MARKET / cl).is_file():
                return cl, "비서 표지"
            if re.search(r"douyin\.com/(hot|search)/", str(url or "")):
                import weekly_brief
                for t, c in self.dy_cov:
                    if weekly_brief._cjk_overlap(info.get("name"), t):
                        return c, "같은 주제 도우인 영상 표지"
            return None, None
        if k == "video":
            cands = [(lambda: self.tracker_video(url), "계정 추적"), (lambda: ig_lookup(url), "계정 추적 IG 표지 찾기"),
                     (lambda: fetch(info["cover"]) if info.get("cover") else None, "목록 표지")]
            b, src = pick(cands)
            if b and len(b) >= GOOD_BYTES:
                return b, src
            for x in ytdlp_thumbs(url):  # TikTok cover → dynamicCover → originCover · IG 공개 표지
                b2, s2 = pick([(lambda x=x: fetch(x), "yt-dlp")])
                if b2 and len(b2) >= GOOD_BYTES:
                    return b2, s2
                b, src = (b, src) if b else (b2, s2)
            return (b, src) if b else (None, None)
        if k == "sound":
            if info.get("cover") and (b := fetch(info["cover"])):
                return b, "목록 표지"
            try:
                import brief_images
                q = " ".join(x for x in (info.get("name"), info.get("artist")) if x)
                r = brief_images._itunes(q, "song") if q else None
                if r and (b := fetch(r[0].replace("600x600", "200x200"))):
                    return b, "Apple iTunes"
            except Exception:  # noqa: BLE001
                pass
            return None, None
        if k == "tag":
            tag = info.get("tag") or ""
            if info["platform"] == "instagram":
                if str(info.get("thumb") or "").startswith("https://") and (b := fetch(info["thumb"])):
                    return b, "태그 대표 릴스"
                b = self.ig_tag_img(tag)
                return (b, "계정 추적 태그 게시물") if b else (None, None)
            for vkey in self.tt_tag.get(tag, [])[:3]:  # 그 태그를 단 영상 중 조회수 1위부터(이미 받은 그림 먼저)
                if vkey in cache:
                    return ("=" + vkey), "태그 1위 영상"
                b = self.tracker_video(vkey)
                if not b and re.search(r"tiktok\.com/@[^/]+/video/\d+", vkey):
                    u = ytdlp_thumb(vkey)
                    b = fetch(u) if u else None
                if b:
                    return b, "태그 1위 영상"
            b = self.tt_tag_img(tag)
            if b:
                return b, "계정 추적 태그 영상"
            b, src = pick([(lambda c=c: fetch(c), "브리프 대표 영상(비서)") for c in ext_rep_covers(tag)])
            if b:
                return b, src
            b = self.any_tag_img(tag)  # 한국 태그 등: 따르는 계정 TikTok 제목 · 인스타 글에 같은 태그(우리 팀 제외 · 총괄 12/8)
            if b:
                return b, "계정 추적 같은 태그 글"
            for i, h in enumerate((info.get("creators") or [])[:2]):  # TikTok 이 그 태그 '인기 계정'으로 보여 준 계정의 최근 영상(12/8 밤 · 검사 직원 ③)
                vids = creator_vids(h)
                hit = next((v for v in vids if re.search("#" + re.escape(tag) + r"(?!\w)", v[1], re.I)), None)
                for u in ([hit[2]] if hit else []) + ([vids[0][2]] if (i == 0 and vids and not hit) else []):
                    if (b := fetch(u)) and good(b):
                        return b, ("태그 인기 계정의 그 태그 영상" if hit else "태그 인기 계정의 최근 영상")
            return None, None
        if k == "account":
            b = self.account_img(info["platform"], url, info.get("name"))
            return (b, "계정 추적 프로필") if b else (None, None)
        return None, None


def fetch(u):  # 한 번에 하나 · 0.3초 간격은 fetch_image 가 지킴(12/15)
    from market_upload import fetch_image
    return fetch_image(u)


_CV = {}


def creator_vids(handle):
    """TikTok 계정의 최근 영상 4개 → [(주소, 설명, 표지)] · yt-dlp 공개 정보만(다운로드 X) · 한 실행에 계정마다 한 번."""
    h = str(handle or "").lstrip("@").strip()
    if not re.fullmatch(r"[\w.]{2,40}", h):
        return []
    if h in _CV:
        return _CV[h]
    out = []
    try:
        with _YTL:
            time.sleep(2)
            r = subprocess.run(["/opt/homebrew/bin/yt-dlp", "--skip-download", "--no-warnings", "-I", "1:4", "-j",
                                f"https://www.tiktok.com/@{h}"], capture_output=True, text=True, timeout=120)
        for line in r.stdout.splitlines():
            try:
                d = json.loads(line)
            except ValueError:
                continue
            th = {t.get("id"): t.get("url") for t in d.get("thumbnails") or [] if isinstance(t, dict) and t.get("url")}
            cov = th.get("cover") or th.get("dynamicCover") or d.get("thumbnail")
            if cov:
                out.append((d.get("webpage_url") or "", str(d.get("description") or d.get("title") or ""), cov))
    except Exception:  # noqa: BLE001
        pass
    _CV[h] = out
    return out


def ytdlp_thumb(url):
    """첫 후보 하나(예전 호출 그대로)."""
    c = ytdlp_thumbs(url)
    return c[0] if c else None


_YTL = threading.Lock()


def ytdlp_thumbs(url):
    """yt-dlp 공개 정보의 표지 후보 주소들 · TikTok 은 cover → dynamicCover → originCover 순(originCover 는 까만 그림이 잦아 맨 뒤) ·
    Instagram 게시물도(공개 · 로그인 없음 · 한 번에 하나씩 3초 간격). 빌리 · 도우인에는 쓰지 않음."""
    u = str(url or "")
    tt = re.search(r"tiktok\.com/@[^/]+/video/\d+", u)
    ig = re.search(r"instagram\.com/(?:[\w.]+/)?(?:reel|p)/[\w-]+", u)
    if not (tt or ig):
        return []
    try:
        if ig:
            with _YTL:
                time.sleep(3)
                r = subprocess.run(["/opt/homebrew/bin/yt-dlp", "--skip-download", "--no-warnings", "--print", "thumbnail", u],
                                   capture_output=True, text=True, timeout=60)
            x = r.stdout.strip().splitlines()[-1] if r.stdout.strip() else ""
            return [x] if x.startswith("http") else []
        r = subprocess.run(["/opt/homebrew/bin/yt-dlp", "--skip-download", "--no-warnings", "-J", u],
                           capture_output=True, text=True, timeout=60)
        d = json.loads(r.stdout or "{}")
        th = {t.get("id"): t.get("url") for t in d.get("thumbnails") or [] if isinstance(t, dict) and t.get("url")}
        order = [th.get(k) for k in ("cover", "dynamicCover", "originCover")] + [d.get("thumbnail")] + list(th.values())
        return list(dict.fromkeys(x for x in order if x and x.startswith("http")))
    except Exception:  # noqa: BLE001
        return []


def git(*a):
    return subprocess.run(["git", "-C", str(REPO), *a], capture_output=True, text=True, timeout=300)


def build(log=log):
    """색인 만들기(파일만 · git 안 부름). (색인, 표 줄 목록) 돌려줌."""
    from market_upload import save_small
    today = date.today().isoformat()
    rows = collect_rows()
    old = jload(MARKET.parent.parent / OUT_REL, {}) or {}
    items = old.get("items") if isinstance(old.get("items"), dict) else {}
    # 못 찾은 줄: {키: {n 시도 수, first 처음, next 다음 시도}} · 6시간 × n 뒤 다시 · 처음부터 3일 지나면 그만(그 뒤 3일 기록만 두고 지움)
    now = datetime.now()
    miss = {}
    for k, v in (jload(MISS, {}) or {}).items():
        if isinstance(v, str):  # 예전 모양(날짜만)
            v = {"n": 1, "first": v, "next": (datetime.fromisoformat(v) + timedelta(hours=6)).isoformat(timespec="minutes")}
        if v.get("first", "") >= (date.today() - timedelta(days=MISS_DAYS * 2)).isoformat():
            miss[k] = v
    wait = {k for k, v in miss.items() if v["next"] > now.isoformat() or v["first"] < (date.today() - timedelta(days=MISS_DAYS)).isoformat()}

    def missed(key, why=""):
        v = miss.get(key) or {"n": 0, "first": today}
        v["n"] += 1
        v["next"] = (now + timedelta(hours=6 * v["n"])).isoformat(timespec="minutes")
        if why:
            v["why"] = why
        miss[key] = v
    got_today = sum(1 for v in items.values() if v.get("got") == today)
    finder = Finder(rows)
    seen = {}
    for lst, key, info in rows:
        if key in seen:  # 같은 줄이 여러 목록에서 오면 빈 칸을 서로 채움(예: 대시보드 태그 줄엔 creators 가 없음 · 12/8 밤)
            base = seen[key][1]
            for k2, v2 in info.items():
                if v2 and not base.get(k2):
                    base[k2] = v2
        else:
            seen[key] = (lst, info)
    # 이미 있는 것은 seen 만 고침 · 받아 둔 그림이 4KB 미만이고 한 색이면(까만 · 흰 빈 그림) 빼고 다시 찾음(고침 · 12/8)
    healed = 0
    for key in seen:
        e = items.get(key)
        if e and not e["img"].startswith("http") and e["img"].startswith("thumbs/") and key not in wait:
            f = MARKET / e["img"]
            if f.is_file() and f.stat().st_size < GOOD_BYTES and flat(f.read_bytes()):
                items.pop(key)
                healed += 1
                continue
        if e and (e["img"].startswith("http") or (MARKET / e["img"]).is_file()):
            e["seen"] = today
        elif e:
            items.pop(key)  # 파일이 사라진 줄은 다시 찾음
    todo = [k for k in seen if k not in items and k not in wait]
    # 영상 · 음원 · 계정 먼저, 태그(대표 영상 그림을 다시 씀)는 뒤에
    todo.sort(key=lambda k: seen[k][1]["kind"] == "tag")
    (MARKET / "thumbs").mkdir(parents=True, exist_ok=True)

    def one(key):
        info = seen[key][1]
        try:
            return key, finder.find(info, items)
        except Exception as e:  # noqa: BLE001
            return key, (None, f"오류 {type(e).__name__}")
    plain = [k for k in todo if seen[k][1]["kind"] != "tag"]
    tags = [k for k in todo if seen[k][1]["kind"] == "tag"]
    new = 0
    for group, workers in ((plain, 1), (tags, 1)):  # 12/15 4 → 1(한 번에 하나)
        with ThreadPoolExecutor(workers) as ex:
            for key, (res, src) in ex.map(one, group):
                if res is None:
                    missed(key, src or "후보 없음")
                    continue
                if isinstance(res, str) and res.startswith("="):  # 대표 영상 그림을 그대로 씀
                    ref = items.get(res[1:])
                    if ref:
                        items[key] = {"img": ref["img"], "src": src, "seen": today}
                        miss.pop(key, None)
                    continue
                if isinstance(res, str):  # 주소(YouTube) 또는 이미 있는 경로(covers/)
                    items[key] = {"img": res, "src": src, "seen": today}
                    miss.pop(key, None)
                    continue
                if got_today + new >= DAY_MAX:
                    continue
                rel = f"thumbs/{h16(key)}.jpg"
                if save_small(res, MARKET / rel, PX, 78):
                    items[key] = {"img": rel, "src": src, "seen": today, "got": today}
                    miss.pop(key, None)
                    new += 1
                else:
                    missed(key, "저장 실패")
    # 해시태그 줄은 `name:<플랫폼>:<태그>` 키로도 같은 그림(대시보드가 태그 이름으로 찾게 · 디자인 제안 12/8)
    for lst, key, info in rows:
        if info["kind"] == "tag" and info.get("tag") and key in items:
            alias = f"name:{info['platform']}:{str(info['tag']).lstrip('#').lower()}"
            if alias != key and (alias not in items or items[alias].get("img") != items[key]["img"]):
                items[alias] = {"img": items[key]["img"], "src": items[key].get("src", ""), "seen": today}
            elif alias in items:
                items[alias]["seen"] = today
    # 30일 안 나온 줄 지우기
    cut = (date.today() - timedelta(days=KEEP_DAYS)).isoformat()
    keep = {k: v for k, v in items.items() if v.get("seen", "") >= cut}
    used = {v["img"] for v in keep.values()}
    removed = 0
    for f in (MARKET / "thumbs").glob("*.jpg"):
        if f"thumbs/{f.name}" not in used:
            f.unlink()
            removed += 1
    MISS.write_text(json.dumps(miss, ensure_ascii=False))
    doc = {"version": 1, "updated": datetime.now().isoformat(timespec="seconds"), "items": keep}
    # 목록별 표
    table = {}
    for lst, key, info in rows:
        t = table.setdefault(lst, [0, 0])
        t[0] += 1
        t[1] += key in keep
    log(f"줄 {len(rows)} · 서로 다른 {len(seen)} · 새로 받음 {new} · 빈 그림 다시 찾기 {healed} · 지움 {removed} · 그림 있음 "
        f"{sum(1 for k in seen if k in keep)} · 못 찾음(다시 시도 기다림) {sum(1 for k in seen if k in miss and k not in keep)}")
    return doc, table, new


def run(push=True, log=log):
    import fcntl
    lk = open(HERE / "history" / ".list_thumbs.lock", "w")  # 표지 고침(launchd 30분) · 맥 올리기 작업이 겹쳐 돌지 않게
    try:
        fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        log("다른 표지 작업이 도는 중 · 이번엔 건너뜀")
        return {}, 0
    t0 = time.time()
    doc, table, new = build(log=log)
    out = MARKET.parent.parent / OUT_REL
    body = json.dumps(doc, ensure_ascii=False, indent=0) + "\n"
    old = jload(out, {}) or {}
    if old.get("items") == doc["items"] and not git("status", "--porcelain", "--", "data/market/thumbs").stdout.strip():
        return table, 0  # 바뀐 것 없음
    out.write_text(body, encoding="utf-8")  # 파일은 늘 고침(push 는 아래 조건일 때만 · 다른 올리기가 있으면 그때 같이 실림)
    if not push:
        return table, new
    st = jload(PUSHF, {}) or {}
    pend = st.get("pending", 0) + new
    day_n = st.get("n", 0) if st.get("day") == date.today().isoformat() else 0
    since = (datetime.now() - datetime.fromisoformat(st["last"])).total_seconds() / 3600 if st.get("last") else 99
    if not (pend >= PUSH_MIN or since >= PUSH_HOURS) or day_n >= PUSH_DAY_MAX:
        PUSHF.write_text(json.dumps(dict(st, pending=pend)))
        log(f"올리기 미룸(새 그림 {pend}장 · 마지막 올림 {since:.1f}시간 전 · 오늘 {day_n}번)")
        return table, new
    import china_explain
    lock = china_explain.lock_wait()
    if not lock:
        log("잠금을 못 얻어 이번엔 못 올림")
        return table, new
    try:
        out.write_text(body, encoding="utf-8")
        git("add", "-A", "--", OUT_REL, "data/market/thumbs")
        if git("diff", "--cached", "--quiet").returncode:
            git("commit", "-q", "-m", f"market: 목록 썸네일 색인(새 그림 {new} · {datetime.now():%m-%d %H:%M})")
        for _ in range(3):
            if git("pull", "-q", "--rebase", "--autostash", "origin", "main").returncode == 0 and \
                    git("push", "-q", "origin", "main").returncode == 0:
                log(f"올림 · {round(time.time() - t0)}초")
                PUSHF.write_text(json.dumps({"last": datetime.now().isoformat(timespec="seconds"), "day": date.today().isoformat(),
                                             "n": day_n + 1, "pending": 0}))
                break
        else:
            log("push 실패 · 다음 실행 때 다시")
    finally:
        lock.close()
    return table, new


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    table, new = run(push=not a.dry)
    for k, (n, g) in sorted(table.items()):
        print(f"{k:40s} {g:4d}/{n:<4d}")
