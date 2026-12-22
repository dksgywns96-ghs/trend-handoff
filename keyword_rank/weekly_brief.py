#!/usr/bin/env python3
"""주간 기획 브리프 v2 (단순판 · 사용자 지시 2026-12-08) · 매주 월 09:30 (launchd com.ghs.weekly-brief · 대시보드 09:50 배포 전에 공개 사본 push) · 맥 전용

5칸 × 플랫폼별 위 3개 카드. 긴 글 · 분석 문단 없음.
  ① 이주의 영상  ② 이주의 IP  ③ 이주의 밈  ④ 이주의 음원  ⑤ 경쟁 채널의 뜨는 영상
플랫폼: youtube · tiktok · instagram · china(빌리·도우인). 자료가 없는 플랫폼은 그 줄만 뺀다.

자료(이미 모은 것만 읽음 · 고치지 않음)
- 대시보드 저장소 `~/trend-explain-repo/data/`: trends.db(YouTube · TikTok 공개 순위) · market/*.json(Vosscore · Buzzlytics ·
  Spytrend · 빌리빌리 · 도우인 · 이번 달 누적) · music_mood.json
- 계정 추적 `account_tracker/data/tracker.db`(⑤ 경쟁 채널 · 우리 팀 비교 1줄) · 취향 지문 `account_tracker/taste_profile.json`(★ 우리 취향)
- IP 사전 `rules/ip_dict.json` + `rules/ip_aliases.json`(v2 와 같은 분류 · build_v2 의 함수 그대로)
③ 밈 고르기만 이 맥의 `claude -p`(추가 요금 없음). 나머지는 규칙으로 고른다.

출력(git 밖 · 팀 자료 포함이라 외부 평문 X)
- `weekly_brief/latest.json` + `YYYY-MM-DD.json`
  {"version":2, "week":"YYYY-MM-DD", "generated":"…", "sections":[{"key","title","platforms":[{"platform","label",
   "items":[{"title","title_orig","url","thumb","thumb_local","metric","metric_label","why","team","taste"}]}]}]}
- `weekly_brief/latest.md` + `YYYY-MM-DD.md`(같은 내용 간단판)
- 공개 사본 `data/market/brief_YYYY-MM-DD.json`(대시보드 🏠 · ①~④ 만 · team 카드 · thumb_local 없음 · push)
- 그림(12/8 총괄 지시): 카드마다 ① 원래 주소 ② TikTok 영상은 yt-dlp 표지 ③ IG 는 계정 추적 DB thumbnail ④ 빌리 · 도우인은 비서 파일 cover(market_upload 가 받아 둔 것)
  ⑤ 태그 · 밈 · IP 는 대표 영상 그림 순으로 찾아 `weekly_brief/thumbs/<카드 주소 해시>.jpg`(긴 변 480)에 두고 thumb_local · 없으면 ph:true.
  공개 사본에는 팀 카드를 뺀 그림을 `data/market/brief_thumbs/<주>/`(긴 변 320)로 넣고 thumb_local 은 data/market 기준 상대 경로.
  `--fill-thumbs` 는 이번 주 것의 그림만 다시 찾음(분석 다시 안 함).
실패하면 지난 latest.* 를 그대로 둔다. 옛 판(긴 글)은 history/weekly_brief_v1_2026-12-08.py.
"""
import argparse
import fcntl
import hashlib
import json
import re
import sqlite3
import subprocess
import sys
import tempfile
import urllib.request
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUT = ROOT / "weekly_brief"
THUMBS = OUT / "thumbs"
REPO = Path.home() / "trend-explain-repo"
MARKET = REPO / "data" / "market"
TRACKER = ROOT / "account_tracker" / "data" / "tracker.db"
CLAUDE = "/opt/homebrew/bin/claude"
MODEL = "sonnet"
PLATS = [("youtube", "▶ YouTube"), ("tiktok", "♪ TikTok"), ("instagram", "◎ Instagram"), ("china", "◆ 빌리·도우인")]
SECTIONS = [("videos", "① 이주의 영상"), ("ip", "② 이주의 IP"), ("memes", "이주의 밈(꺼 둠)"),
            ("sounds", "③ 이주의 음원"), ("rivals", "④ 경쟁 채널의 뜨는 영상")]
MEMES_ON = False  # ③ 밈 칸은 사용자 지시(12/22 '제거')로 꺼 둠 · 밈은 meme_rising.py(🏠 · TikTok '새로 퍼지는 밈')가 맡음 · 켜려면 True
TEAM = re.compile(r"^@?ghs", re.I)  # 우리 팀 계정(@GHS707x · @ghs_korea 등) · 바깥 영상 후보에서 뺌
FIELD = re.compile(r"roblox|robux|anime|animation|animated|cartoon|minecraft|brookhaven|blox|애니|만화|로블록스|"
                   r"마인크래프트|アニメ|ロブロックス|マイクラ|罗布乐思|动画|动漫|二次元|我的世界", re.I)
GENERIC = {"fyp", "foryou", "foryoupage", "fy", "fypシ", "viral", "trending", "tiktok", "xyzbca", "parati", "explore",
           "capcut", "shorts", "reels", "explorepage", "fypage"}
IP_LABEL = "수집한 인기 영상 중 건수"  # 12/14: 그 IP 의 전체 영상 수가 아니라 우리가 모은 인기 줄 표본 중 건수(외부 통계와 직접 비교 금지)
IP_LABEL_YT = "수집한 인기 영상 + 추적 계정 업로드 중 건수"  # YouTube 만: 계정 추적이 읽은 추적 계정 업로드(우리 팀 제외)를 표본에 더함(12/14 승인)
IP_LABELS = (IP_LABEL, IP_LABEL_YT, "이번 주 영상 · 태그 수")
IP_CARDS = 10  # 플랫폼마다 카드 최대 수(사용자 결정 12/14 · 증가폭 순 그대로 위에서 10개 · 화면은 3개씩 넘김)
IP_VOL = {}  # 12/21 ip_volume.json 재료(플랫폼 → IP → 건수 · 조회 합 · 못 읽은 건수)
IP_STATS = {}  # 플랫폼 → {"total": 표본 줄 수, "table": [{name, n, share}]} · ip_coverage.py 가 읽음
IP_SKIP = {"MAMA"}  # '엄마 · 妈妈' 같은 일반어에 걸려 브리프에선 뺌
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"

sys.path.insert(0, str(HERE))
try:
    import taste as _taste
    TASTE = _taste.load()
except Exception:  # noqa: BLE001
    TASTE = None


# ---------- 작은 도구 ----------
def ro(path):
    c = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10)
    c.row_factory = sqlite3.Row
    return c


def jload(p):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return None


def latest(prefix):
    fs = sorted(MARKET.glob(f"{prefix}_*.json"))
    return jload(fs[-1]) if fs else None


def num(n):
    if n is None:
        return "—"
    n = float(n)
    if n >= 1e8:
        return f"{n / 1e8:.1f}억".replace(".0억", "억")
    if n >= 1e5:
        return f"{n / 1e4:.0f}만"
    if n >= 1e4:
        return f"{n / 1e4:.1f}만".replace(".0만", "만")
    return f"{int(n):,}"


def pdate(s):
    """'2026-12-05' · '2026-12-05T..Z' · '2026-12-04 12:30:00' → date"""
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(s or ""))
    return date(int(m[1]), int(m[2]), int(m[3])) if m else None


def yt_id(url):
    m = re.search(r"(?:v=|shorts/|youtu\.be/)([\w-]{11})", url or "")
    return m[1] if m else None


def yt_thumb(url):
    i = yt_id(url)
    return f"https://i.ytimg.com/vi/{i}/mqdefault.jpg" if i else None


def card(title, url, metric=None, label="", why="", thumb=None, orig=None, team=False, acct=None, tags=None):
    t = str(title or "").strip().replace("\n", " ")
    o = str(orig or "").strip().replace("\n", " ")
    c = {"title": t[:90], "title_orig": (o[:90] if o and o != t else None), "url": url,
         "thumb": thumb, "thumb_local": None, "metric": metric, "metric_label": label, "why": (why or "")[:15],
         "team": bool(team)}
    if TASTE and not team:
        c["taste"] = TASTE.stars(f"{o} {t}", acct, tags)
    return c


def _is_ad(url):
    try:
        import ad_filter
        return ad_filter.is_ad(url)
    except Exception:  # noqa: BLE001
        return False


def pick(cands, n=3):
    seen, out = set(), []
    for c in cands:
        if _is_ad(c.get("url")) and not c.get("team"):  # 광고 추정은 빼고 다음 것으로(12/16 사용자 지시)
            continue
        if c.get("url") and c["url"] not in seen:
            seen.add(c["url"])
            out.append(c)
        if len(out) >= n:
            break
    return out


def with_taste(top, pool):
    """'★ 우리 취향' 1장 이상: 위 3개에 ★2 이상이 없으면 후보 중 취향 가장 높은(★2 이상) 것으로 3번째를 바꿈."""
    if not TASTE or any((c.get("taste") or 0) >= 2 for c in top):
        return top
    urls = {c["url"] for c in top}
    best = max((c for c in pool if c["url"] not in urls and not c.get("team")), key=lambda c: c.get("taste") or 0, default=None)
    if best and (best.get("taste") or 0) >= 2:
        best = {**best, "why": "★ 우리 취향"}
        top = (top[:-1] + [best]) if len(top) >= 3 else top + [best]  # 마지막 칸을 취향 카드로(줄당 10개여도 안 잘리게)
    return top


# ---------- 공개 자료 모으기 ----------
def db_rows(platform, kinds, since):
    db = REPO / "data" / "trends.db"
    if not db.exists() or not since:
        return []
    c = ro(db)
    try:
        q = (f"select date,kind,region,rank,external_id,title,url,extra from items where platform=? "
             f"and kind in ({','.join('?' * len(kinds))}) and date>=?")
        rows = []
        for r in c.execute(q, (platform, *kinds, since.isoformat())):
            try:
                ex = json.loads(r["extra"] or "{}")
            except ValueError:
                ex = {}
            rows.append({**dict(r), "ex": ex})
        return rows
    finally:
        c.close()


def market_items(platform):
    """Vosscore · Buzzlytics · 이번 달 누적의 영상(우리 팀 줄 뺌)."""
    out = []
    for src in (f"vosscore_{platform}_daily", f"vosscore_{platform}_weekly", f"buzzlytics_{platform}_weekly"):
        out += [it for it in (latest(src) or {}).get("items", []) if not it.get("own")]
    m = latest(f"month_{platform}") or {}
    out += [it for it in (m.get("videos") or {}).values() if not it.get("own")]
    return out


def tt_cover_map(today):
    return {r["external_id"]: r["ex"].get("cover") for r in db_rows("tiktok", ["video"], today - timedelta(days=14))
            if r["ex"].get("cover")}


# ---------- ① 이주의 영상 ----------
def vkey(plat, url):
    """같은 영상 묶기용 키(YouTube watch · shorts 주소가 달라도 같은 영상으로)."""
    u = str(url or "")
    if plat == "youtube":
        return yt_id(u) or u.split("?")[0]
    m = re.search(r"/video/(\d+)", u) if plat == "tiktok" else re.search(r"/(?:p|reels?)/([\w-]+)", u)
    return m[1] if m else u.split("?")[0]


def tt_posted(url):
    """TikTok 영상 번호 앞 32비트 = 올린 시각(초) → 날짜(올린 날 칸이 없는 출처용)."""
    m = re.search(r"/video/(\d{15,})", str(url or ""))
    if not m:
        return None
    try:
        return datetime.fromtimestamp(int(m[1]) >> 32).date()
    except (ValueError, OSError, OverflowError):
        return None


def union_videos(plat, since):
    """이주의 영상 후보 = 출처 합집합(조회수 신뢰도 제안 3 · 총괄 12/8).
    출처끼리 겹침이 0~5%라 한 곳만 보면 큰 영상이 빠진다. 같은 영상은 한 줄(조회수는 가장 큰 값 · 출처 수 셈).
    YouTube: 대시보드 쇼츠 · 영상 · 주간 순위 + Vosscore · Buzzlytics / TikTok: 바깥 순위 + 대시보드 TikTok 영상 순위 /
    Instagram: 바깥 순위 + Spytrend 전체 · 한국 릴스. 올린 날이 없으면 다른 출처의 올린 날(TikTok 은 영상 번호)로 채움."""
    rows = []  # (url, title, views, posted, account, thumb, field, src)
    if plat == "youtube":
        for r in db_rows("youtube", ["shorts", "video", "week"], since):
            rows.append((r["url"], r["title"], r["ex"].get("views"), r["ex"].get("published"), r["ex"].get("channel"),
                         r["ex"].get("thumb") or yt_thumb(r["url"]), None, "dashboard"))
    if plat == "tiktok":
        for r in db_rows("tiktok", ["video"], since):
            rows.append((r["url"], r["title"], r["ex"].get("views"), None, r["ex"].get("author"), r["ex"].get("cover"),
                         None, "dashboard"))
    for it in market_items(plat):
        rows.append((it.get("url"), it.get("title"), it.get("views"), it.get("posted"), it.get("account"), None,
                     it.get("field"), "market"))
    if plat == "instagram":
        sp = latest("spytrend") or {}
        for k in ("reels", "reels_kr"):
            blk = sp.get(k) or {}
            for it in (blk.get("items") if isinstance(blk, dict) else blk) or []:
                if isinstance(it, dict):
                    rows.append((it.get("url"), it.get("title") or it.get("card_title"), it.get("views"),
                                 it.get("taken_at"), it.get("account"), None, None, "spytrend"))
    posted, merged = {}, {}
    for url, title, v, p, acct, thumb, field, src in rows:
        if not url or (acct and TEAM.search(str(acct))):
            continue
        k = vkey(plat, url)
        p = pdate(p) or (tt_posted(url) if plat == "tiktok" else None)
        if p:
            posted[k] = min(p, posted.get(k, p))
        m = merged.setdefault(k, {"url": url, "title": None, "v": 0, "acct": None, "thumb": None, "field": False,
                                  "srcs": set()})
        m["srcs"].add(src)
        m["title"] = m["title"] or title
        m["acct"] = m["acct"] or acct
        m["thumb"] = m["thumb"] or thumb
        m["field"] = m["field"] or bool(field)
        if isinstance(v, (int, float)) and v > m["v"]:  # 못 읽은 값(null)은 0 으로 보지 않고 건너뜀
            m["v"] = v
    out = []
    for k, m in merged.items():
        p = posted.get(k)
        if not m["v"] or not p or p < since:
            continue
        m["d"] = max(1, (since + timedelta(days=7) - p).days)
        m["avg"] = m["v"] / m["d"]
        out.append(m)
    return sorted(out, key=lambda m: -m["avg"])


TASTE_BOOST = {0: 1.0, 1: 1.5, 2: 2.2, 3: 3.0}  # 하루 평균 조회에 곱하는 '우리 분야 닮은 정도' 보정(12/21 총괄 · 영상 칸만)


def diversify(rows):
    """영상 칸 위 순서 보정(12/21 사용자 지시 '개선해줘'): 하루 평균 조회가 기준 · 닮은 정도(0~3)로 보정.
    (a) 같은 채널은 최대 2개 — 닮은 정도 0 인 영상은 한 채널 1개까지
    (b) 위 3개 중 적어도 1개는 닮은 정도 1 이상(없으면 가장 앞선 닮은 영상을 3번째에)
    TASTE 가 없으면 그대로 돌려줘요. 돌려주는 값 = (순서대로 목록, (b)로 끌어올린 주소 집합)."""
    if not TASTE or not rows:
        return rows, set()
    for x in rows:
        x["taste"] = TASTE.stars(str(x.get("title") or "")[:90], x.get("acct"))
        x["adj"] = x["avg"] * TASTE_BOOST.get(x["taste"], 1.0)
    out, per, skipped = [], {}, []
    for x in sorted(rows, key=lambda m: -m["adj"]):
        k = str(x.get("acct") or "").strip().lower()
        cap = 2 if x["taste"] >= 1 else 1
        if k and per.get(k, 0) >= cap:
            skipped.append(x)
            continue
        per[k] = per.get(k, 0) + 1
        out.append(x)
    moved = set()
    if len(out) >= 3 and not any(x["taste"] >= 1 for x in out[:3]):
        j = next((i for i, x in enumerate(out) if x["taste"] >= 1), None)
        if j is not None:
            x = out.pop(j)
            out.insert(2, x)
            moved.add(x["url"])
    return out + skipped, moved


def sec_videos(today):
    since = today - timedelta(days=7)
    res = {}
    covers = tt_cover_map(today)
    for plat in ("youtube", "tiktok", "instagram"):
        cs = []
        raw = union_videos(plat, since)
        top_url = raw[0]["url"] if raw else None
        ordered, moved = diversify(raw)
        for x in ordered:
            m = re.search(r"/video/(\d+)", x["url"])
            why = ("하루 평균 1위" if x["url"] == top_url else "우리 분야 닮음" if x["url"] in moved
                   else "우리 분야 소재" if x["field"] or FIELD.search(x["title"] or "")
                   else f"{x['d']}일 만에 {num(x['v'])}")
            thumb = x["thumb"] or (yt_thumb(x["url"]) if plat == "youtube" else covers.get(m[1]) if m else None)
            cs.append(card(x["title"] or f"@{x['acct']}", x["url"], round(x["avg"]), "하루 평균 조회", why, thumb,
                           acct=x["acct"]))
        if cs:
            res[plat] = with_taste(pick(cs, 10), cs)
    cs = []  # 빌리·도우인: 빌리 주간 · 전체 순위 + 도우인 총榜(이번 주 화면 그대로)
    bl = latest("bilibili") or {}
    for key in ("weekly", "all"):
        pg = (bl.get("pages") or {}).get(key) or {}
        for it in (pg.get("items") if isinstance(pg, dict) else pg) or []:
            if isinstance(it, dict) and it.get("url"):
                cs.append(card(it.get("title_ko") or it.get("title"), it["url"], it.get("views"), "조회수",
                               ("빌리 주간 " if key == "weekly" else "빌리 전체 ") + f"{it.get('rank')}위", orig=it.get("title")))
    for lst in (latest("douyin") or {}).get("lists", []):
        if isinstance(lst, dict) and lst.get("key") == "overall":
            for it in lst.get("items", []):
                if it.get("url"):
                    cs.append(card(it.get("title_ko") or it.get("title"), it["url"], it.get("plays"), "재생 수",
                                   f"도우인 총榜 {it.get('rank')}위", orig=it.get("title")))
    if cs:
        cs.sort(key=lambda c: -(c["metric"] or 0))
        res["china"] = with_taste(pick(cs, 10), cs)
    return res


# ---------- ② 이주의 IP ----------
def ip_finder():
    sys.path.insert(0, str(ROOT))
    import build_v2  # 대시보드 저장소 파일 · 읽기만(IP 사전 + 위키데이터 별칭 = v2 와 같은 분류)
    gen = (build_v2._load(build_v2.RULES / "generic_tags.json", {}) or {}).get("tags", [])
    ips = build_v2.with_aliases(build_v2._load(build_v2.RULES / "ip_dict.json", []),
                                build_v2._load(build_v2.RULES / "ip_aliases.json", {}), gen)
    norm = build_v2._norm
    extra = jload(HERE / "ip_extra_aliases.json") or {}  # 12/21 별칭 보강(키워드 소유 · 대시보드 규칙 파일은 안 건드림)
    if IP_BOOST:
        for d in ips:
            d["keys"] = list(d["keys"]) + [k for k in extra.get(d["name"], []) if k not in d["keys"]]
    keys = [(d, [(k.startswith("="), norm(k.lstrip("="))) for k in d["keys"] if norm(k.lstrip("="))]) for d in ips]

    def find(*titles):
        hit = []
        for t in titles:
            if str(t or "").startswith("\x00ip:"):  # 채널 대표 IP 표지(12/21) — 이름 그대로
                nm = str(t)[4:]
                if nm not in hit:
                    hit.append(nm)
                continue
            n = norm(t or "")
            if not n:
                continue
            for d, ks in keys:
                if d["name"] not in hit and any((n == k) if exact else (k in n) for exact, k in ks):
                    hit.append(d["name"])
        return hit
    return find, {d["name"]: d.get("cat") for d in ips}


IP_BOOST = True  # 12/21 놓침 줄이기 3가지(YouTube 태그 · 채널 대표 IP · 별칭 보강). False 면 옛 방식(전/후 비교용)


def tracker_uploads_x(since):
    """계정 추적이 읽은 추적 채널 업로드(YouTube · since 이후) → [(영상 id, 제목, 우리 팀인가)]. 새 API 0 · 파일 읽기만."""
    import sqlite3
    db = ROOT / "account_tracker" / "data" / "tracker.db"
    if not db.exists():
        return []
    try:
        c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        rows = c.execute("select v.video_id, v.title, coalesce(ch.own,0), v.published, v.tags, v.channel_id, (select views from video_daily d where d.video_id=v.video_id order by date desc limit 1), coalesce(v.desc200,'') from videos v left join channels ch on ch.channel_id=v.channel_id "
                         "where v.published >= ?", (since.isoformat(),)).fetchall()
        c.close()
    except sqlite3.Error:
        return []
    out = []
    for a, b, o, pub, tg, ch, vw, ds in rows:
        if not a:
            continue
        titles = [b or ""]
        if IP_BOOST:  # 영상 태그도 매칭에 넣음(태그마다 따로 — 이어붙여 생기는 오탐 막음)
            try:
                titles += [str(t) for t in (json.loads(tg or "[]") or [])][:30]
            except ValueError:
                pass
        if IP_BOOST and ds:  # 설명 앞 200자(계정 추적이 12/21 부터 저장 · 맥에만) — 따로 한 덩어리로
            titles.append(ds)
        out.append((a, titles, bool(o), pub or "", ch, vw))
    return out


def tracker_uploads(since):
    """옛 모양 (영상 id, 제목, 우리 팀인가, 올린 날) — ip_surge 등이 씀"""
    return [(a, t[0], o, p) for a, t, o, p, _, _v in tracker_uploads_x(since)]


def channel_ips(find, rows):
    """채널 대표 IP(12/21): 추적 채널(우리 팀 제외)의 최근 영상이 8개 이상이고 80%↑가 같은 IP 면 그 채널의 키워드 없는 영상도 그 IP.
    돌려주는 값 = {채널 id: IP 이름}."""
    by = {}
    for vid, titles, own, pub, ch, _v in rows:
        if own or not ch:
            continue
        by.setdefault(ch, []).append(find(*titles))
    out = {}
    for ch, hits in by.items():
        if len(hits) < 8:
            continue
        cnt = Counter(n for h in hits for n in h[:1])
        if cnt:
            name, n = cnt.most_common(1)[0]
            if n / len(hits) >= 0.8:
                out[ch] = name
    return out


IPC = HERE / "history" / "ip_counts.json"


def ip_counts_prev(today, plat):
    """history/ip_counts.json 에서 today 보다 5일 이상 앞선 가장 최근 스냅샷 {counts, total} 또는 None."""
    d = jload(IPC) or {}
    cut = (today - timedelta(days=5)).isoformat()
    ks = sorted(k for k in (d.get("weeks") or {}) if k <= cut and plat in d["weeks"][k])
    return d["weeks"][ks[-1]][plat] if ks else None


def save_ip_counts(today):
    """이번 주 플랫폼별 IP 건수 + 표본 총수 쌓기(같은 날짜 키는 덮어씀 · 12주만 보관)."""
    if not IP_STATS:
        return
    d = jload(IPC) or {"weeks": {}}
    wk = d.setdefault("weeks", {})
    wk[today.isoformat()] = {pl: {"total": v["total"], "counts": {t["name"]: t["n"] for t in v["table"]}} for pl, v in IP_STATS.items()}
    for k in sorted(wk)[:-12]:
        wk.pop(k)
    IPC.parent.mkdir(exist_ok=True)
    tmp = IPC.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    tmp.replace(IPC)


def sec_ip(today):
    find, cat = ip_finder()
    w1, w2 = today - timedelta(days=7), today - timedelta(days=14)
    res = {}
    plat_now = [None]  # build() 가 어느 플랫폼 표본인지 알도록

    def build(now_items, prev_items, has_prev):
        """items: [(id, [titles], card, views)] → IP 별 이번 주 수 · 지난주 대비 · 대표 영상"""
        now, prev, rep = defaultdict(set), defaultdict(set), {}
        nv, pv, nmiss, pmiss = defaultdict(int), defaultdict(int), defaultdict(int), defaultdict(int)  # 볼륨(12/21): IP 별 조회 합 · 못 읽은 건수
        for i, titles, c, v in now_items:
            for name in find(*titles):
                if i not in now[name]:
                    if isinstance(v, (int, float)) and v > 0:
                        nv[name] += v
                    else:
                        nmiss[name] += 1
                now[name].add(i)
                if name not in rep or (v or 0) > rep[name][1]:
                    rep[name] = (c, v or 0)
        for i, titles, _, pvw in prev_items:
            for name in find(*titles):
                if i not in prev[name]:
                    if isinstance(pvw, (int, float)) and pvw > 0:
                        pv[name] += pvw
                    else:
                        pmiss[name] += 1
                prev[name].add(i)
        total = len({i for i, _, _, _ in now_items})
        prev_total = len({i for i, _, _, _ in prev_items}) if has_prev else None
        hist_prev = None
        if not has_prev:  # db 에 지난주가 없는 플랫폼은 매주 쌓은 history/ip_counts.json 의 지난주(5일 이상 전) 스냅샷
            hp = ip_counts_prev(today, plat_now[0])
            if hp:
                hist_prev, prev_total = hp["counts"], hp["total"]
        IP_VOL[plat_now[0]] = {"has_prev": bool(has_prev), "ips": {k: {"videos": len(now[k]), "views": nv[k], "views_missing": nmiss[k],
                               "prev_videos": len(prev.get(k, ())) if has_prev else None, "prev_views": pv[k] if has_prev else None,
                               "prev_views_missing": pmiss[k] if has_prev else None} for k in now}}
        IP_STATS[plat_now[0]] = {"total": total, "table": [
            {"name": k, "n": len(v), "share": round(100 * len(v) / total, 1) if total else None}
            for k, v in sorted(now.items(), key=lambda kv: -len(kv[1]))[:60]]}
        out = []
        for name in sorted([k for k in now if k not in IP_SKIP], key=lambda k: (-len(now[k]), -(len(now[k]) - len(prev.get(k, ()))))):  # 12/14 사용자 결정: 이번 주 건수 내림차순 · 같으면 증가폭 큰 쪽 먼저
            a, b = len(now[name]), len(prev.get(name, ()))
            why = (f"+{a - b} (지난주 {b})" if b else "새로 등장") if has_prev else f"{cat.get(name) or 'IP'} · {a}건"
            extra = {}
            if has_prev or hist_prev is not None:
                b = b if has_prev else hist_prev.get(name, 0)
                extra = {"delta": a - b, "prev_n": b}
                if not b:
                    extra["new"] = True
                if total and prev_total:
                    extra["delta_share"] = round(100 * a / total - 100 * b / prev_total, 2)  # 점유율 차(%p)
                    extra["delta_comparable"] = abs(total - prev_total) / max(total, prev_total) <= 0.2  # 두 주 표본 크기가 20% 넘게 다르면 false(화면은 표시 안 함)
            c = rep[name][0]
            out.append({**c, "title": name, "title_orig": c["title"], "metric": a, "metric_label": IP_LABEL_YT if plat_now[0] == "youtube" else IP_LABEL,
                        "sample_total": total, "share": round(100 * a / total, 1) if total else None,
                        "why": why[:15], **extra})
            if len(out) >= IP_CARDS:
                break
        return out

    covers = tt_cover_map(today)
    for plat, kinds in (("youtube", ["shorts", "video", "week", "keyword"]), ("tiktok", ["keyword", "video"])):
        def item(r):
            ex, tops = r["ex"], r["ex"].get("top_videos") or []
            titles = [r["title"]] + [t.get("title") for t in tops if isinstance(t, dict)]
            url = r["url"]
            if r["kind"] == "keyword" and tops and plat == "youtube":
                url = f"https://www.youtube.com/watch?v={tops[0].get('id')}"
            thumb = ex.get("thumb") or (yt_thumb(url) if plat == "youtube" else covers.get(r["external_id"]))
            return (r["kind"] + r["external_id"], titles, card(r["title"], url, thumb=thumb), ex.get("views"))
        rows = db_rows(plat, kinds, w2)
        now = [item(r) for r in rows if r["date"] >= w1.isoformat()]
        prev = [item(r) for r in rows if r["date"] < w1.isoformat()]
        if plat == "tiktok":
            now += [(it["url"], [it.get("title")], card(it.get("title"), it["url"]), it.get("views"))
                    for it in market_items("tiktok") if it.get("url")]
        plat_now[0] = plat
        team = {}
        if plat == "youtube":  # 추적 계정 업로드를 표본에 더함(같은 영상은 한 번만 · 우리 팀은 따로 세고 섞지 않음)
            have = {r["external_id"] for r in rows}
            chip = channel_ips(find, tracker_uploads_x(today - timedelta(days=60))) if IP_BOOST else {}
            for vid, tl, own, pub, chid, tvw in tracker_uploads_x(w2):  # 지난주 몫도 같이 넣어야 증가폭이 한쪽으로 부풀지 않음
                if vid in have:
                    continue
                have.add(vid)
                ttl = tl[0]
                this_week = pub >= w1.isoformat()
                if own:
                    if this_week:
                        for nm in find(*tl):
                            team[nm] = team.get(nm, 0) + 1
                    continue
                tl = list(tl)
                if chid in chip and not find(*tl):  # 키워드가 없는 영상만 채널 대표 IP 로
                    tl.append("\x00ip:" + chip[chid])
                (now if this_week else prev).append((("up" if this_week else "pp") + vid, tl,
                                                    card(ttl, f"https://www.youtube.com/watch?v={vid}"), tvw))
        got = build(now, prev, bool(prev))
        if plat == "youtube":
            IP_STATS["youtube"]["team"] = team  # 우리 팀 업로드 중 그 IP 건수(표본 건수와 따로)
        if got:
            res[plat] = got
    ig = [(it["url"], [it.get("title")], card(it.get("title"), it["url"]), it.get("views"))
          for it in market_items("instagram") if it.get("url")]
    plat_now[0] = "instagram"
    got = build(ig, [], False)
    if got:
        res["instagram"] = got
    ch = []
    bl = latest("bilibili") or {}
    for pg in (bl.get("pages") or {}).values():
        for it in (pg.get("items") if isinstance(pg, dict) else pg) or []:
            if isinstance(it, dict) and it.get("url"):
                ch.append((it["url"], [it.get("title"), it.get("title_ko")],
                           card(it.get("title_ko") or it.get("title"), it["url"], orig=it.get("title")), it.get("views")))
    for v in bl.get("videos") or []:
        if v.get("url"):
            ch.append((v["url"], [v.get("title"), v.get("title_ko")] + (v.get("tags") or []),
                       card(v.get("title_ko") or v.get("title"), v["url"], orig=v.get("title")), v.get("views")))
    for lst in (latest("douyin") or {}).get("lists", []):
        for it in (lst.get("items") if isinstance(lst, dict) else []) or []:
            if it.get("url"):
                ch.append((it["url"], [it.get("title"), it.get("title_ko")],
                           card(it.get("title_ko") or it.get("title"), it["url"], orig=it.get("title")), it.get("plays")))
    plat_now[0] = "china"
    got = build(ch, [], False)
    if got:
        res["china"] = got
    save_ip_counts(today)
    return res


# ---------- ③ 이주의 밈 (claude 가 고름) ----------
def meme_cands(today):
    since = today - timedelta(days=7)
    c = {p: [] for p, _ in PLATS}
    for r in db_rows("youtube", ["keyword"], since):
        tops = r["ex"].get("top_videos") or []
        if tops and isinstance(tops[0], dict) and tops[0].get("id"):
            u = f"https://www.youtube.com/watch?v={tops[0]['id']}"
            c["youtube"].append({"word": r["title"], "rep": tops[0].get("title"), "url": u, "thumb": yt_thumb(u),
                                 "n": r["ex"].get("videos"), "label": "관련 영상 수"})
    covers = tt_cover_map(today)
    vids = db_rows("tiktok", ["video"], since)
    for r in db_rows("tiktok", ["keyword"], since):
        tag = (r["title"] or "").lstrip("#").lower()
        if tag in GENERIC:
            continue
        rep = next((v for v in vids if f"#{tag}" in (v["title"] or "").lower()), None)
        c["tiktok"].append({"word": r["title"], "url": r["url"], "n": r["ex"].get("posts"), "label": "게시물 수",
                            "thumb": covers.get(rep["external_id"]) if rep else None})
    sp = (latest("spytrend") or {}).get("hashtags") or {}
    for it in (sp.get("items") if isinstance(sp, dict) else sp) or []:
        if isinstance(it, dict) and it.get("name") and it["name"].lower() not in GENERIC:
            c["instagram"].append({"word": "#" + it["name"], "url": f"https://www.instagram.com/explore/tags/{it['name']}/",
                                   "n": it.get("posts"), "label": "게시물 수", "trend": it.get("trend_pct")})
    dy = latest("douyin") or {}
    hot = dy.get("hot") if isinstance(dy.get("hot"), dict) else {}
    for it in (hot.get("items") or [])[:40]:
        if isinstance(it, dict) and not it.get("pinned") and it.get("url"):
            c["china"].append({"word": it.get("title_ko") or it.get("title"), "orig": it.get("title"), "url": _dy_stable(it, dy),
                               "n": it.get("heat"), "label": "도우인 열기", "genre": it.get("genre")})
    for t in (latest("bilibili") or {}).get("tags_top") or []:
        if not (isinstance(t, dict) and t.get("tag")):  # 12/21 밈 칸이 TypeError 로 빠진 자리 · 모양이 다른 줄은 건너뜀
            continue
        c["china"].append({"word": "#" + t["tag"], "orig": t["tag"], "url": f"https://search.bilibili.com/all?keyword={t['tag']}",
                           "n": t.get("count"), "label": "빌리 상위 영상 수"})
    for p in c:
        seen, keep = set(), []
        for x in c[p]:
            if x.get("word") and x["word"].lower() not in seen and x.get("url"):
                seen.add(x["word"].lower())
                keep.append(x)
        c[p] = keep[:40]
    return c


MEME_PROMPT = """너는 Roblox 애니메이션 쇼츠(스토리형 · 반전 · 밈) 팀의 리서처야. 아래는 플랫폼별 이번 주 해시태그 · 화제어 후보야.
플랫폼마다 '밈'(따라 하기 · 반복 형식 · 유행어 · 챌린지 · 웃긴 상황)으로 볼 만한 것 3개를 골라.
- 뉴스 · 정치 · 사고 · 광고 · 연예인 이름뿐인 것 · 그냥 명절(christmas 등)은 빼. 우리 분야(게임 · 애니 · 캐릭터)와 가까우면 먼저.
- why: 왜 골랐는지 15자 안 한국어(예: '반복 형식 유행', '게임 밈 확산').
- title: 한국어로 짧게(영어 해시태그는 그대로 둬도 됨).
- 밈 같은 후보가 없으면 그 플랫폼은 빈 배열.
- 답은 JSON 객체만: {{"youtube":[{{"id":"y0","title":"…","why":"…"}}], "tiktok":[…], "instagram":[…], "china":[…]}}

후보:
{items}
"""


def ask(prompt):
    with tempfile.TemporaryDirectory() as tmp:  # 상위 폴더 CLAUDE.md 를 읽지 않게 빈 폴더에서
        r = subprocess.run([CLAUDE, "-p", "--model", MODEL, "--tools", "", "--strict-mcp-config",
                            "--no-session-persistence", "--output-format", "json"],
                           input=prompt, capture_output=True, text=True, timeout=900, cwd=tmp)
    if r.returncode:
        raise RuntimeError(f"claude 종료 코드 {r.returncode}")
    res = json.loads(r.stdout)
    if res.get("is_error"):
        raise RuntimeError("claude 오류")
    text, dec = res.get("result", ""), json.JSONDecoder()
    for m in re.finditer(r"\{", text):
        try:
            obj, _ = dec.raw_decode(text, m.start())
        except ValueError:
            continue
        if isinstance(obj, dict) and any(k in obj for k, _ in PLATS):
            return obj
    raise ValueError("claude 결과에서 JSON 을 찾지 못했어요.")


def sec_memes(today):
    c = meme_cands(today)
    ids, lines = {}, []
    for p, _ in PLATS:
        if not c[p]:
            continue
        lines.append(f"[{p}]")
        for i, x in enumerate(c[p]):
            ids[f"{p[0]}{i}"] = (p, x)
            lines.append(f"{p[0]}{i} " + json.dumps({k: v for k, v in x.items() if k not in ("url", "thumb")}, ensure_ascii=False))
    if not ids:
        return {}
    raw = ask(MEME_PROMPT.format(items="\n".join(lines)))
    res = {}
    for p, _ in PLATS:
        out = []
        for h in raw.get(p) or []:
            k = str((h or {}).get("id", ""))
            if k in ids and ids[k][0] == p:
                x = ids[k][1]
                out.append(card(h.get("title") or x["word"], x["url"], x.get("n"), x.get("label", ""),
                                str(h.get("why") or "")[:15], x.get("thumb"), orig=x.get("orig") or x["word"]))
        if out:
            res[p] = pick(out)
    return res


# ---------- ④ 이주의 음원 ----------
SOUND_N = 10


def sec_sounds(today):
    mood = jload(REPO / "data" / "music_mood.json") or {}
    songs, ids = mood.get("songs") or {}, mood.get("ids") or {}
    res = {}
    for plat, label in (("tiktok", "사용 수"), ("youtube", "조회수")):
        rows = db_rows(plat, ["sound"], today - timedelta(days=7))
        if not rows:  # 음원은 주 1번 수집이라 7일 안에 없으면 가장 최근 수집 날짜
            c = ro(REPO / "data" / "trends.db")
            last = c.execute("select max(date) from items where platform=? and kind='sound'", (plat,)).fetchone()[0]
            c.close()
            rows = db_rows(plat, ["sound"], pdate(last))
        best = {}
        for r in rows:
            score = (100 - r["rank"]) + (20 if r["region"] in ("KR", "US", "JP") else 0)
            e = best.setdefault(r["external_id"], {"r": r, "score": -1, "regs": set()})
            e["regs"].add(r["region"])
            if score > e["score"]:
                e["r"], e["score"] = r, score
        cs = []
        for x in sorted(best.values(), key=lambda x: (-len(x["regs"]), -x["score"])):
            r, ex = x["r"], x["r"]["ex"]
            m = songs.get(ids.get(r["external_id"], ""), {})
            why = f"{len(x['regs'])}개국 순위" if len(x["regs"]) > 1 else f"{r['region']} {r['rank']}위"
            if m.get("mood"):
                why = f"{m['mood']} · {why}"
            artist = ex.get("artist")
            cs.append(card(r["title"] + (f" — {artist}" if artist else ""), r["url"],
                           ex.get("usage") if plat == "tiktok" else ex.get("views"), label, why,
                           ex.get("cover") or ex.get("thumb") or (yt_thumb(r["url"]) if plat == "youtube" else None)))
        if cs:
            res[plat] = pick(cs, SOUND_N)  # ④ 음원만 위 10(사용자 12/8 · 다른 칸은 3)
    return res


# ---------- ⑤ 경쟁 채널의 뜨는 영상 (계정 추적) ----------
def sec_rivals(today):
    if not TRACKER.exists():
        return {}
    since = (today - timedelta(days=7)).isoformat()
    c = ro(TRACKER)
    try:
        groups = {
            "youtube": c.execute("""
                select v.video_id id, v.title, v.published, v.thumb, v.shorts_url url, v.is_short, ch.title acct, ch.own,
                       (select views from video_daily d where d.video_id=v.video_id order by date desc limit 1) views
                from videos v join channels ch on ch.channel_id=v.channel_id
                where ch.active=1 and coalesce(v.live,0)=0 and v.published>=?""", (since,)).fetchall(),
            "tiktok": c.execute("""
                select t.video_id id, t.title, t.published, t.thumb, t.url, t.handle acct, a.own,
                       (select views from tt_video_daily d where d.video_id=t.video_id order by date desc limit 1) views
                from tt_videos t join tt_accounts a on a.handle=t.handle where a.active=1 and t.published>=?""", (since,)).fetchall(),
            "instagram": c.execute("""
                select m.media_id id, m.caption title, m.published, m.thumb thumb, m.url, m.handle acct, a.own,
                       (select coalesce(views, likes) from ig_media_daily d where d.media_id=m.media_id order by date desc limit 1) views
                from ig_media m join ig_accounts a on a.handle=m.handle where a.active=1 and m.published>=?""", (since,)).fetchall(),
        }
    finally:
        c.close()
    res = {}
    for plat, rows in groups.items():
        cs, team = [], []
        for r in rows:
            if not r["views"]:
                continue
            p = pdate(r["published"])
            d = max(1, (today - p).days) if p else 7
            url = r["url"] or f"https://www.youtube.com/watch?v={r['id']}"
            x = card(r["title"] or f"@{r['acct']}", url, r["views"], "조회수" if plat != "instagram" else "조회 · 좋아요",
                     str(r["acct"] or "")[:15], r["thumb"] or (yt_thumb(url) if plat == "youtube" else None),
                     team=bool(r["own"]), acct=r["acct"])
            x["_avg"] = r["views"] / d
            (team if r["own"] else cs).append(x)
        cs.sort(key=lambda x: -x["_avg"])
        top = with_taste(pick(cs), cs)
        if top and team:
            t = max(team, key=lambda x: x["_avg"])
            top = top + [{**t, "why": "우리 팀 · 비교용"}]
        for x in top:
            x.pop("_avg", None)
        if top:
            res[plat] = top
    return res


# ---------- 썸네일 받아 두기 ----------
def _tt_video(url):
    return bool(re.search(r"tiktok\.com/@[^/]+/video/\d+", str(url or "")))


def ytdlp_thumb(url):
    """TikTok 영상 · Instagram 공개 릴스만: yt-dlp 로 표지 주소 얻기(무료 · 내려받지 않음 · 로그인 없음 · 브리프 카드 몇 장뿐).
    빌리 · 도우인에는 쓰지 않음(속으로 API 를 부름)."""
    if not (_tt_video(url) or re.search(r"instagram\.com/(?:[^/]+/)?(reel|p)/[\w-]+", str(url or ""))):
        return None
    try:
        r = subprocess.run(["/opt/homebrew/bin/yt-dlp", "--skip-download", "--no-warnings", "--print", "thumbnail", url],
                           capture_output=True, text=True, timeout=60)
        u = r.stdout.strip().splitlines()[-1] if r.stdout.strip() else ""
        return u if u.startswith("http") else None
    except Exception:  # noqa: BLE001
        return None


def ig_thumb(url):
    """Instagram 릴스: 계정 추적 DB 에 thumbnail 칸이 있으면 그 주소(계정 추적 세션이 더하는 중)."""
    if "instagram.com" not in str(url or "") or not TRACKER.exists():
        return None
    try:
        c = ro(TRACKER)
        cols = [r[1] for r in c.execute("pragma table_info(ig_media)")]
        col = next((k for k in ("thumbnail_url", "thumb", "thumbnail") if k in cols), None)
        if not col:
            return None
        code = re.search(r"/(?:reel|p)/([\w-]+)", url)
        row = c.execute(f"select {col} from ig_media where url like ? and {col} is not null limit 1",
                        (f"%{code[1]}%" if code else url,)).fetchone()
        return row[0] if row else None
    except sqlite3.Error:
        return None
    finally:
        try:
            c.close()
        except Exception:  # noqa: BLE001
            pass


def china_cover(url):
    """빌리 · 도우인: 비서 파일(올린 사본)에서 같은 주소 줄의 cover_local(받아 둔 그림) 또는 cover 주소."""
    found = {}

    def walk(x):
        if isinstance(x, dict):
            if x.get("url") == url and (x.get("cover_local") or x.get("cover")):
                found.setdefault("v", (x.get("cover_local"), x.get("cover")))
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    for pre in ("bilibili", "douyin"):
        for f in sorted(MARKET.glob(f"{pre}_*.json"))[-3:]:
            walk(jload(f) or {})
    return found.get("v")


def _dy_stable(hot, dy):
    """도우인 热榜 주제 → 오래 가는 주소(12/8 총괄 · hot/ 주소는 며칠 뒤 내려감):
    tophub 순위의 같은 주제 영상(douyin.com/video · 제목 6글자 이상 겹침 · 재생 수 큰 것) → 热点榜 검색 주소 → hot 주소 그대로."""
    word = str(hot.get("title") or "")
    best, alt = None, None
    for L in dy.get("lists") or []:
        for x in L.get("items") or []:
            u = str(x.get("url") or "")
            if "douyin.com/video/" in u and _cjk_overlap(word, x.get("title")):
                v = x.get("plays") or x.get("count") or 0
                if best is None or (isinstance(v, (int, float)) and v > best[1]):
                    best = (u.split("?")[0], v if isinstance(v, (int, float)) else 0)
            elif alt is None and "douyin.com/search/" in u and word and (word in str(x.get("title") or "") or str(x.get("title") or "") in word):
                alt = u
    return best[0] if best else (alt or hot.get("url"))


def _tt_tracker_tag(tag):
    """계정 추적 tt_videos 에서 제목에 #태그를 정확히 단 영상(우리 팀 계정 뺌) → [(주소, 제목, 조회수)]."""
    if not TRACKER.exists():
        return []
    try:
        c = ro(TRACKER)
        rows = c.execute(
            "select t.url, t.title, (select max(views) from tt_video_daily d where d.video_id = t.video_id) "
            "from tt_videos t left join tt_accounts a on a.handle = t.handle "
            "where not coalesce(a.own, 0) and lower(t.title) like ?", (f"%#{tag}%",)).fetchall()
        try:  # 계정 추적 태그 넓게 모으기(tt_tag_video · tt_ingest 가 채움)
            rows += c.execute("select url, title, views_max from tt_tag_video where (',' || lower(coalesce(tags,'')) || ',') like ? "
                              "or lower(title) like ?", (f"%,{tag},%", f"%#{tag}%")).fetchall()
        except sqlite3.Error:
            pass
        c.close()
        return rows
    except sqlite3.Error:
        return []


def _cjk_overlap(a, b, n=6):
    """두 중국어 제목이 n 글자 이상 이어진 같은 글자를 나누면 True(도우인 热榜 검색어 ↔ 영상 제목)."""
    a = re.sub(r"[\s#@，。！？、“”\"'·…—\-]+", "", str(a or ""))
    b = re.sub(r"[\s#@，。！？、“”\"'·…—\-]+", "", str(b or ""))
    return any(a[i:i + n] in b for i in range(max(0, len(a) - n + 1))) if len(a) >= n else False


EXT = ROOT / "market_ext"


def _ext_reps():
    """비서가 사람 화면에서 읽어 둔 대표 영상(있으면 · 맥 전용 입력 · 올리지 않음):
    market_ext/brief_rep_YYYY-MM-DD.json = {"items": {<카드 주소>: [{url, title, views, views_text, cover}]}} (가장 최근 파일)."""
    fs = sorted(EXT.glob("brief_rep_*.json"))
    d = jload(fs[-1]) if fs else None
    items = (d or {}).get("items") or {}
    return {_ukey(k): v for k, v in items.items() if isinstance(v, list)}


def reps(it, plat, k=3):
    """밈 · 음원 · 태그 카드의 대표 영상 1~3개(총괄 지시 12/8 · 미리보기 창이 영상 주소에만 열려서).
    새 API · Apify 없이 이미 모은 자료에서만: TikTok 태그 = 대시보드 TikTok 영상 · 바깥 순위 · 계정 추적 영상 중 제목에 #태그 정확히 /
    TikTok 음원 = 대시보드 TikTok 영상 중 음원 이름이 같은 것 / 도우인 热榜 = 비서 파일 영상 중 제목이 6글자 이상 이어서 겹치는 것(4글자는 엉뚱한 영상이 걸려서) /
    빌리 검색 = 빌리 순위 중 그 말 / 카드 주소가 이미 영상이면 그 영상 하나. → [{url, title, views}] (조회수 큰 순)."""
    url = str(it.get("url") or "")
    out = {}
    if it.get("metric_label") in IP_LABELS:  # ② IP 카드: IP 이름으로
        ext = [r for r in _ext_reps().get(_ukey(url)) or [] if isinstance(r, dict)]
        got = [{"url": r.get("url"), "title": str(r.get("title") or "")[:120], "views": r.get("views"),
                "cover": r.get("cover")} for r in ext if _video_url(r.get("url"))]
        seen = {g["url"] for g in got}
        got += [r for r in ip_reps(it.get("title"), plat, k) if r["url"] not in seen]
        return got[:k]

    def add(u, title, views, cover=None):
        if not u or not _video_url(u) or _is_ad(u):
            return
        key = re.sub(r"\?.*$", "", u)
        v = views if isinstance(views, (int, float)) else 0
        if key not in out or v > (out[key]["views"] or 0):
            out[key] = {"url": u, "title": str(title or "")[:120], "views": v or None, "cover": cover, "_ext": ext}
    ext = True
    for r in _ext_reps().get(_ukey(url)) or []:  # 비서가 읽어 둔 것이 먼저
        if isinstance(r, dict):
            add(r.get("url"), r.get("title"), r.get("views"), r.get("cover"))
    ext = False  # 아래는 우리 자료(TikTok 태그 등은 우리 자료가 먼저 · 비서 읽기는 남은 카드만 · 12/8 총괄)
    m = re.search(r"tiktok\.com/tag/([^/?#]+)", url)
    if m:
        from urllib.parse import unquote
        tag = unquote(m[1]).lower()
        exact = re.compile("#" + re.escape(tag) + r"(?![\w])", re.I)
        for r in db_rows("tiktok", ["video"], date.today() - timedelta(days=21)):
            if exact.search(r["title"] or ""):
                add(r["url"], r["title"], r["ex"].get("views"))
        for x in market_items("tiktok"):
            if exact.search(x.get("title") or "") and not TEAM.search(str(x.get("account") or "")):
                add(x.get("url"), x.get("title"), x.get("views"))
        for u, t, v in _tt_tracker_tag(tag):
            if exact.search(t or ""):
                add(u, t, v)
    elif re.search(r"tiktok\.com/music/", url):
        song = re.split(r"\s+[—-]\s+", str(it.get("title_orig") or it.get("title") or ""))[0].strip().lower()
        if len(song) >= 3:
            for r in db_rows("tiktok", ["video"], date.today() - timedelta(days=21)):
                if song in str(r["ex"].get("music") or "").lower():
                    add(r["url"], r["title"], r["ex"].get("views"))
    elif re.search(r"douyin\.com/(hot|search)/", url):  # 热榜 주제 · 热点榜 검색 주소(12/8 오래 가는 주소)
        from urllib.parse import unquote
        dy = latest("douyin") or {}
        hot = next((h for h in ((dy.get("hot") or {}).get("items") or []) if h.get("url") == url), None)
        sm = re.search(r"douyin\.com/search/([^/?#]+)", url)
        word = (hot or {}).get("title") or it.get("title_orig") or (unquote(sm[1]) if sm else None)
        if word:
            def walk(x):
                if isinstance(x, dict):
                    if "douyin.com/video/" in str(x.get("url") or "") and _cjk_overlap(word, x.get("title")):
                        add(x["url"], x.get("title_ko") or x.get("title"), x.get("plays") or x.get("likes"))
                    for v in x.values():
                        walk(v)
                elif isinstance(x, list):
                    for v in x:
                        walk(v)
            walk(dy)
    elif re.search(r"search\.bilibili\.com/all\?keyword=", url):
        from urllib.parse import unquote
        kw = unquote(re.search(r"keyword=([^&]+)", url)[1])
        bl = latest("bilibili") or {}
        cands = list(bl.get("videos") or [])
        for pg in (bl.get("pages") or {}).values():
            cands += (pg.get("items") if isinstance(pg, dict) else pg) or []
        for v in cands:
            if isinstance(v, dict) and (kw in (v.get("tags") or []) or kw in str(v.get("title") or "")):
                add(v.get("url"), v.get("title_ko") or v.get("title"), v.get("views"))
    elif _video_url(url):
        add(url, it.get("title"), it.get("metric") if it.get("metric_label") in ("조회수", "하루 평균 조회") else None)
    got = sorted(out.values(), key=lambda r: (r.pop("_ext"), -(r["views"] or 0)))[:k]
    return got


def _ukey(u):
    """주소 맞춤 키: 물음표 앞 · 끝 / 뺌 · 단 YouTube 영상은 watch?v=<id> 까지(? 앞만 쓰면 모든 YouTube 가 같은 키 · 12/8)."""
    u = str(u or "")
    m = re.search(r"(?:youtube\.com/(?:watch\?(?:.*&)?v=|shorts/)|youtu\.be/)([\w-]{11})", u)
    return f"https://www.youtube.com/watch?v={m[1]}" if m else u.split("?")[0].rstrip("/")


def _video_url(u):
    u = str(u or "")
    return bool(re.search(r"youtube\.com/(watch\?v=|shorts/)|youtu\.be/|tiktok\.com/@[^/]+/video/\d+|"
                          r"instagram\.com/(?:[^/]+/)?(reel|p)/|bilibili\.com/(video|bangumi)/|douyin\.com/video/\d+", u))


_IPC = {}


def ip_cands(plat):
    """② IP 대표 영상 후보: 이번 주 우리 자료에 나온 실제 영상(우리 팀 뺌) → [(주소, [제목들], 조회수)]."""
    if plat in _IPC:
        return _IPC[plat]
    since = date.today() - timedelta(days=7)
    out = []
    if plat in ("youtube", "tiktok"):
        kinds = ["shorts", "video", "week", "keyword"] if plat == "youtube" else ["video"]
        for r in db_rows(plat, kinds, since):
            if r["kind"] == "keyword":
                for t in r["ex"].get("top_videos") or []:
                    if isinstance(t, dict) and t.get("id"):
                        out.append((f"https://www.youtube.com/watch?v={t['id']}", [t.get("title"), r["title"]],
                                    t.get("views")))
            else:
                out.append((r["url"], [r["title"]], r["ex"].get("views")))
    if plat in ("youtube", "tiktok", "instagram"):
        out += [(x.get("url"), [x.get("title")], x.get("views")) for x in market_items(plat)
                if x.get("url") and not TEAM.search(str(x.get("account") or ""))]
    if plat == "youtube":
        for f in sorted(MARKET.glob("chartslist_youtube_shorts_*_*.json"))[-6:]:
            out += [(x.get("url"), [x.get("title")], x.get("views")) for x in (jload(f) or {}).get("items") or []
                    if not x.get("own")]
    if plat == "instagram":
        sp = latest("spytrend") or {}
        for k in ("reels", "reels_kr"):
            blk = sp.get(k) or {}
            out += [(x.get("url"), [x.get("title") or x.get("card_title")], x.get("views"))
                    for x in (blk.get("items") if isinstance(blk, dict) else []) or [] if isinstance(x, dict)]
    if plat in ("tiktok", "instagram") and TRACKER.exists():
        try:
            c = ro(TRACKER)
            if plat == "tiktok":
                q = ("select t.url, t.title, (select max(views) from tt_video_daily d where d.video_id = t.video_id) "
                     "from tt_videos t left join tt_accounts a on a.handle = t.handle "
                     "where not coalesce(a.own, 0) and t.published >= ?")
            else:
                q = ("select m.url, m.caption, (select max(views) from ig_media_daily d where d.media_id = m.media_id) "
                     "from ig_media m left join ig_accounts a on a.handle = m.handle "
                     "where not coalesce(a.own, 0) and m.published >= ?")
            out += [(u, [t], v) for u, t, v in c.execute(q, (since.isoformat(),))]
            c.close()
        except sqlite3.Error:
            pass
    if plat == "china":
        def walk(x):
            if isinstance(x, dict):
                if re.search(r"bilibili\.com/video/|douyin\.com/video/", str(x.get("url") or "")):
                    out.append((x["url"], [x.get("title"), x.get("title_ko")] + list(x.get("tags") or []),
                                x.get("views") or x.get("plays") or x.get("likes")))
                for v in x.values():
                    walk(v)
            elif isinstance(x, list):
                for v in x:
                    walk(v)
        walk(latest("bilibili") or {})
        walk(latest("douyin") or {})
    _IPC[plat] = [x for x in out if x[0] and _video_url(x[0])]
    return _IPC[plat]


def ip_reps(name, plat, k=3):
    """IP 이름으로 이번 주 우리 자료의 실제 영상 중 조회수 큰 것 k개(IP 사전 · 별칭으로 같은 분류)."""
    find = ip_finder()[0]
    best = {}
    for u, titles, v in ip_cands(plat):
        if name in find(*[t for t in titles if t]):
            key = re.sub(r"\?.*$", "", u) if "youtube.com/watch" not in u else u
            v = v if isinstance(v, (int, float)) else 0
            if key not in best or v > (best[key]["views"] or 0):
                best[key] = {"url": u, "title": str(next((t for t in titles if t), ""))[:120], "views": v or None,
                             "cover": None}
    return sorted(best.values(), key=lambda r: -(r["views"] or 0))[:k]


def rep_video(it, plat):
    """태그 · 밈 · IP 칸(주소가 영상이 아닐 때): 대표 영상 가운데 맨 앞 주소."""
    if _video_url(it.get("url")):
        return None
    r = reps(it, plat, 1)
    return r[0]["url"] if r else None


TRACKER_THUMBS = ROOT / "account_tracker" / "data" / "thumbs"


def tracker_file(url):
    """TikTok 영상 · IG 릴스가 계정 추적 DB 에 있으면 그쪽이 받아 둔 그림 파일(thumb_file · 긴 변 320)."""
    url = str(url or "")
    if not TRACKER.exists() or not re.search(r"tiktok\.com/@[^/]+/video/|instagram\.com/(reel|p)/", url):
        return None
    try:
        c = ro(TRACKER)
        m = re.search(r"/video/(\d+)", url)
        if m:
            row = c.execute("select thumb_file from tt_videos where video_id=?", (m[1],)).fetchone()
        else:
            code = re.search(r"/(?:reel|p)/([\w-]+)", url)
            row = c.execute("select thumb_file from ig_media where url like ? and thumb_file is not null limit 1",
                            (f"%/{code[1]}%",)).fetchone() if code else None
        c.close()
    except sqlite3.Error:
        return None
    tf = row[0] if row else None
    if not tf or not re.fullmatch(r"(tt|ig)/[0-9A-Za-z_-]{1,40}\.jpg", tf):
        return None
    f = TRACKER_THUMBS / tf
    return f.read_bytes() if f.is_file() else None


def find_image(it, plat):
    """그림 찾는 순서(총괄 지시 12/8): ① 원래 주소 ② TikTok 은 yt-dlp ③ IG 는 계정 추적 DB ④ 빌리 · 도우인은 비서 파일 cover
    ⑤ 태그 · 밈 · IP 는 대표 영상의 그림. 바이트 또는 None."""
    sys.path.insert(0, str(HERE))
    from market_upload import fetch_image

    def by_url(url, thumb=None):
        body = tracker_file(url)  # 계정 추적이 받아 둔 표지 파일(만료 없음 · 12/8)
        if body:
            return body
        body = index_file(url)  # 목록 썸네일 색인(list_thumbs)이 받아 둔 같은 주소 그림
        if body:
            return body
        body = fetch_image(thumb) if thumb else None
        if body:
            return body
        u = ytdlp_thumb(url) or ig_thumb(url)
        if u and (body := fetch_image(u)):
            return body
        cv = china_cover(url) if re.search(r"bilibili\.com|douyin\.com", str(url or "")) else None
        if cv:
            if cv[0] and (MARKET / cv[0]).exists():
                return (MARKET / cv[0]).read_bytes()
            if cv[1] and (body := fetch_image(cv[1])):
                return body
        if "youtube.com" in str(url or "") or "youtu.be" in str(url or ""):
            return fetch_image(yt_thumb(url))
        return None
    body = by_url(it.get("url"), it.get("thumb"))
    if body:
        return body
    rv = rep_video(it, plat)
    return by_url(rv) if rv else None


def index_file(url):
    """data/market/thumbs_index.json 에 같은 주소(? 앞이 같으면)의 받아 둔 그림 파일이 있으면 그 바이트."""
    global _TI
    if "_TI" not in globals():
        ti = (jload(MARKET / "thumbs_index.json") or {}).get("items") or {}
        _TI = {_ukey(k): v for k, v in ti.items() if isinstance(v, dict)}
    v = _TI.get(_ukey(url))
    img = (v or {}).get("img") or ""
    if img and not img.startswith("http") and re.fullmatch(r"(thumbs|covers)/[0-9a-f]{16}\.(jpg|webp)", img):
        f = MARKET / img
        return f.read_bytes() if f.is_file() else None
    return None


def fill_reps(it, plat, save_small, log=print):
    """밈 · 음원 카드에 rep(대표 영상 1~3 · 맨 앞이 대표)과 그 그림을 채움. 카드 그림이 없으면 대표 영상 그림으로."""
    try:
        rp = reps(it, plat)
    except Exception as e:  # noqa: BLE001
        log(f"  대표 영상 건너뜀: {type(e).__name__}")
        rp = []
    for r in rp:
        name = hashlib.sha1(str(r["url"]).encode()).hexdigest()[:16] + ".jpg"
        f = THUMBS / name
        cover = r.pop("cover", None)
        if not f.exists():
            body = find_image({"url": r["url"], "thumb": cover}, plat)
            if body:
                save_small(body, f, 480)
        r["thumb_local"] = f"thumbs/{name}" if f.exists() else None
    it["rep"] = rp
    old = it.get("thumb_local")
    if not (old and (OUT / old).exists()) and not it.get("thumb_pub") and rp and rp[0].get("thumb_local"):
        it["thumb_local"] = rp[0]["thumb_local"]
        it.pop("ph", None)
    return rp


def fill_thumbs(sections, log=print):
    """카드마다 그림을 찾아 weekly_brief/thumbs/<카드 주소 해시>.jpg 로 두고 thumb_local · 없으면 ph:true."""
    sys.path.insert(0, str(HERE))
    from market_upload import save_small
    THUMBS.mkdir(parents=True, exist_ok=True)
    got = total = 0
    try:
        import brief_images
        cats = ip_finder()[1]
    except Exception as e:  # noqa: BLE001
        brief_images, cats = None, {}
        log(f"  대표 그림 건너뜀: {type(e).__name__}")

    def use_rep(it, kind, cat=None):
        """대표 그림(위키백과 · Steam · iTunes 등)을 카드에: 공개 경로 thumb_pub + 맥 사본 thumb_local + thumb_src."""
        if not brief_images:
            return False
        try:
            r = brief_images.rep_image(it.get("title"), kind, cat, log=log)
        except Exception:  # noqa: BLE001
            r = None
        if not r:
            return False
        rel, label = r
        name = hashlib.sha1(("rep:" + rel).encode()).hexdigest()[:16] + ".jpg"
        f = THUMBS / name
        if not f.exists():
            f.write_bytes((MARKET / rel).read_bytes())
        it.update(thumb_local=f"thumbs/{name}", thumb_pub=rel, thumb_src=label)
        it.pop("ph", None)
        return True

    for s in sections:
        for p in s["platforms"]:
            for it in p["items"]:
                total += 1
                if s["key"] in ("memes", "sounds", "ip") or (s["key"] != "rivals" and not _video_url(it.get("url"))):
                    fill_reps(it, p["platform"], save_small, log)  # 영상 주소가 아닌 카드 + ② IP 는 모두(총괄 12/8)
                if s["key"] == "ip" and (it.get("thumb_pub") or use_rep(it, "ip", cats.get(it.get("title")))):
                    got += 1  # IP 칸은 대표 그림이 먼저(사용자 지시 12/8)
                    continue
                old = it.get("thumb_local")
                if old and (OUT / old).exists():
                    it.pop("ph", None)
                    got += 1
                    continue
                name = hashlib.sha1(str(it.get("url")).encode()).hexdigest()[:16] + ".jpg"
                f = THUMBS / name
                if not f.exists():
                    body = find_image(it, p["platform"])
                    if body:
                        save_small(body, f, 480)
                if f.exists():
                    it["thumb_local"] = f"thumbs/{name}"
                    it.pop("ph", None)
                    got += 1
                elif s["key"] in ("memes", "sounds") and use_rep(it, "sound" if s["key"] == "sounds" else "meme"):
                    got += 1
                else:
                    it["thumb_local"] = None
                    it["ph"] = True
    log(f"  그림 {got}/{total}칸")
    return got, total


def prune_thumbs():
    """어느 브리프 json 도 안 쓰고 8주 지난 썸네일만 지움."""
    used = set()
    for j in OUT.glob("*.json"):
        used.update(re.findall(r"thumbs/([0-9a-f]{16}\.jpg)", j.read_text(errors="ignore")))
    old = datetime.now().timestamp() - 56 * 86400
    for f in THUMBS.glob("*.jpg"):
        if f.name not in used and f.stat().st_mtime < old:
            f.unlink(missing_ok=True)


# ---------- 마크다운 간단판 ----------
def to_md(doc):
    lines = [f"# 주간 기획 브리프 · {doc['week']}", ""]
    for s in doc["sections"]:
        lines.append(f"## {s['title']}")
        if not s["platforms"]:
            lines += ["아직 없음", ""]
            continue
        for p in s["platforms"]:
            lines.append(f"**{p['label']}**")
            for i, it in enumerate(p["items"], 1):
                extra = [it["title_orig"]] if it.get("title_orig") else []
                if it.get("metric") is not None:
                    extra.append(f"{it['metric_label']} {num(it['metric'])}")
                if it.get("why"):
                    extra.append(it["why"])
                star = " ★우리 취향" if (it.get("taste") or 0) >= 2 else ""
                tm = " (우리 팀)" if it.get("team") else ""
                lines.append(f"{i}. [{it['title']}]({it['url']}){tm}{star} — " + " · ".join(extra))
            lines.append("")
    if (doc.get("auto_learn") or {}).get("line"):
        lines += [f"🤖 {doc['auto_learn']['line']}", ""]
    lines.append(f"<sub>{doc['generated']} 자동 작성 · 공개 순위 + 계정 추적 · ③ 밈만 맥 Claude(비용 0)</sub>")
    return "\n".join(lines) + "\n"


def refresh_repo():
    """대시보드 저장소를 최신으로 · 설명 작업과 겹치지 않게 같은 잠금 · 실패해도 계속."""
    try:
        with open(HERE / "history" / ".explain_job.lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            subprocess.run(["git", "-C", str(REPO), "pull", "-q", "--rebase", "origin", "main"],
                           capture_output=True, timeout=180)
    except (OSError, subprocess.TimeoutExpired):
        pass


def safe(fn, today, errs):
    try:
        return fn(today)
    except Exception as e:  # noqa: BLE001 — 한 칸이 깨져도 나머지로 만든다
        errs.append(f"{getattr(fn, '__name__', 'fn')}: {type(e).__name__} {str(e)[:80]}")
        return {}


def public_doc(doc, pub_thumbs=None):
    """대시보드 🏠 용 공개 사본: ①~④ 칸만 · team 카드 빼고 · thumb 은 https 원본만 · thumb_local 은 공개 그림(data/market 기준 상대 경로)."""
    pub_thumbs = pub_thumbs or {}
    pub = {"version": 2, "week": doc["week"], "generated": doc["generated"], "sections": []}
    for k in ("sources", "sounds_refreshed"):
        if doc.get(k):
            pub[k] = doc[k]
    for s in doc["sections"]:
        if s["key"] == "rivals":
            continue
        plats = []
        for p in s["platforms"]:
            items = [dict(it) for it in p["items"] if not it.get("team")]
            for it in items:
                if not str(it.get("thumb") or "").startswith("https://"):
                    it["thumb"] = None
                it["thumb_local"] = it.pop("thumb_pub", None) or pub_thumbs.get(it.get("thumb_local"))
                if it.get("rep"):
                    it["rep"] = [{**r, "thumb_local": pub_thumbs.get(r.get("thumb_local"))} for r in it["rep"]]
                if it["thumb_local"]:
                    it.pop("ph", None)
                else:
                    it["ph"] = True
            if items:
                plats.append({**p, "items": items})
        pub["sections"].append({**s, "platforms": plats})
    return pub


def write_public(doc):
    """공개 사본 + 공개 그림(data/market/brief_thumbs/<주>/ · 긴 변 320)을 대시보드 저장소 작업 폴더에 씀 → 바뀐 상대 경로들."""
    sys.path.insert(0, str(HERE))
    from market_upload import save_small
    week = doc["week"]
    d = MARKET / "brief_thumbs" / week
    pub_thumbs = {}
    for s in doc["sections"]:
        if s["key"] == "rivals":
            continue
        for p in s["platforms"]:
            for it in p["items"]:
                if it.get("team"):
                    continue
                srcs = [r.get("thumb_local") for r in it.get("rep") or []]
                if not it.get("thumb_pub"):
                    srcs.append(it.get("thumb_local"))
                for src in srcs:
                    if not src or src in pub_thumbs or not (OUT / src).exists():
                        continue
                    out = d / Path(src).name
                    if out.exists() or save_small((OUT / src).read_bytes(), out, 320):
                        pub_thumbs[src] = f"brief_thumbs/{week}/{out.name}"
    rel = f"data/market/brief_{week}.json"
    (REPO / rel).write_text(json.dumps(public_doc(doc, pub_thumbs), ensure_ascii=False, indent=1) + "\n")
    return [rel] + [x for x in (f"data/market/brief_thumbs/{week}", "data/market/brief_thumbs/ip") if (REPO / x).exists()]


def publish_public(doc, note=""):
    """공개 사본을 쓰고 설명 작업과 같은 잠금 안에서 commit · push."""
    with open(HERE / "history" / ".explain_job.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        git = lambda *a: subprocess.run(["git", "-C", str(REPO), *a], capture_output=True, text=True, timeout=180)
        git("pull", "-q", "--rebase", "origin", "main")
        rels = write_public(doc)
        git("add", *rels)
        rel = rels[0]
        if git("diff", "--cached", "--quiet").returncode:
            git("commit", "-q", "-m", f"market: 주간 브리프 공개 사본 {doc['week']}(①~④ · 팀 자료 없음)"
                                      + (f" · {note}" if note else ""))
            r = git("push", "-q", "origin", "main")
            if r.returncode:
                git("pull", "-q", "--rebase", "origin", "main")
                git("push", "-q", "origin", "main")
    return rel


def auto_learn_info():
    """계정 추적 보고서(맥 안 파일)의 자동 학습 숫자 → {learning, trial, added, pass, out, line} (없거나 이상하면 None · 참고 한 줄 · 12/21 총괄)."""
    try:
        a = (jload(ROOT / "account_tracker" / "web" / "report.json") or {}).get("auto_learn")
        w = a.get("week") or {}
        n, ps, out = int(a.get("learning")), int(w.get("pass")), int(w.get("out"))
        tr, ad = int(a.get("trial") or 0), int(w.get("added") or 0)
    except Exception:  # noqa: BLE001 — 자료가 없으면 한 줄을 뺌
        return None
    def _i(k):
        try:
            return int(w.get(k) or 0)
        except (TypeError, ValueError):
            return 0
    sc, si, sp = _i("search_cands"), _i("search_in"), _i("search_pass")  # 취향 검색 칸(12/21 · 없거나 모두 0 이면 뺌)
    line = f"자동 학습 {n}곳 · 통과 {ps} · 탈락 {out} (시험 중 {tr}곳 · 이번 주 새로 {ad}곳)"
    if sc or si or sp:
        line += f" · 검색으로 후보 {sc} · 시험 {si} · 통과 {sp}"
    return {"learning": n, "trial": tr, "added": ad, "pass": ps, "out": out,
            "search": {"cands": sc, "in": si, "pass": sp}, "line": line}


def write_brief(doc):
    """날짜본 + latest(json · md)를 씀(latest 는 바꿔치기로 안전하게)."""
    OUT.mkdir(exist_ok=True)
    al = auto_learn_info()  # 맥 안에만 둠(공개 사본은 public_doc 이 정한 칸만 써서 안 나감)
    if al:
        doc["auto_learn"] = al
    else:
        doc.pop("auto_learn", None)
    body = json.dumps(doc, ensure_ascii=False, indent=1) + "\n"
    md = to_md(doc)
    (OUT / f"{doc['week']}.json").write_text(body)
    (OUT / f"{doc['week']}.md").write_text(md)
    for name, text in (("latest.json", body), ("latest.md", md)):
        tmp = OUT / f".{name}.tmp"
        tmp.write_text(text)
        tmp.replace(OUT / name)


def sound_date(platform):
    """trends.db 에서 그 플랫폼 음원의 가장 최근 수집 날짜(없으면 None)."""
    db = REPO / "data" / "trends.db"
    if not db.exists():
        return None
    c = ro(db)
    try:
        return c.execute("select max(date) from items where platform=? and kind='sound'", (platform,)).fetchone()[0]
    finally:
        c.close()


def refresh_sounds(log=print, force=False, git_push=False):
    """④ 음원만 새로 고침(총괄 요청 12/8 · '안정적인 방향'): 월 09:30 브리프는 그날 TikTok 음원 수집(09:15 예약이 보통 늦게 들어옴)
    전에 만들어지므로, 설명 작업(12:30 · 18:30)이 더 새 음원을 보면 ④ 칸만 다시 만든다. 한 주에 한 번 · 다른 칸 그대로.
    git_push=False 면 공개 사본 파일만 쓰고 상대 경로를 돌려줌(설명 작업이 자기 commit 에 넣음)."""
    doc = jload(OUT / "latest.json")
    if not doc or doc.get("version") != 2:
        return None
    week = pdate(doc.get("week"))
    today = date.today()
    if not week or not (0 <= (today - week).days < 7):
        return None  # 지난주 브리프는 건드리지 않음
    if doc.get("sounds_refreshed") and not force:
        return None  # 한 주에 한 번
    cur, used = sound_date("tiktok"), (doc.get("sources") or {}).get("tiktok_sound")
    if not force and not (cur and cur >= week.isoformat() and (not used or cur > used)):
        return None
    got = sec_sounds(today)
    if not got:
        return None
    sec = next((s for s in doc["sections"] if s["key"] == "sounds"), None)
    if sec is None:
        return None
    sec["platforms"] = [{"platform": p, "label": lab, "items": got[p]} for p, lab in PLATS if got.get(p)]
    fill_thumbs([sec])
    doc.setdefault("sources", {})["tiktok_sound"] = cur
    doc["sources"]["youtube_sound"] = sound_date("youtube")
    doc["sounds_refreshed"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    write_brief(doc)
    rels = [publish_public(doc, "④ 음원 새로 고침")] if git_push else write_public(doc)
    rel = rels[0]
    log(f"  주간 브리프 ④ 음원 새로 고침(TikTok 음원 {used} → {cur}) · {rel}")
    return rels


def net_ok():
    import socket
    for host in ("github.com", "api.anthropic.com"):
        try:
            socket.create_connection((host, 443), 6).close()
            return True
        except OSError:
            continue
    return False


SEC_FN = {"sec_videos": "videos", "sec_ip": "ip", "sec_memes": "memes", "sec_sounds": "sounds", "sec_rivals": "rivals"}


def repair(prev):
    """같은 주 latest.json 에서 errors 에 적힌 칸만 다시 만들어 끼움. 성공한 칸 · 그림은 그대로, 실패해도 기존 칸은 안 지움."""
    today = date.fromisoformat(prev["week"])
    fns = {"videos": sec_videos, "ip": sec_ip, "memes": sec_memes, "sounds": sec_sounds, "rivals": sec_rivals}
    left, fixed = [], []
    for e in prev["errors"]:
        key = SEC_FN.get(e.split(":")[0])
        if key == "memes" and not MEMES_ON:
            continue  # 꺼 둔 칸의 옛 실패 기록은 버림
        if not key:
            left.append(e)
            continue
        errs = []
        got = safe(fns[key], today, errs)
        if errs or not got:
            left.append(errs[0] if errs else e)
            continue
        for sec in prev["sections"]:
            if sec["key"] == key:
                sec["platforms"] = [{"platform": pl, "label": lab, "items": got[pl]} for pl, lab in PLATS if got.get(pl)]
        fixed.append(key)
    if left:
        prev["errors"] = left
    else:
        prev.pop("errors", None)
    if fixed:
        fill_thumbs(prev["sections"])
        write_brief(prev)
        try:
            print("공개 사본:", publish_public(prev, "빠진 칸 다시 채움 " + "·".join(fixed)))
        except Exception as e:  # noqa: BLE001
            print(f"공개 사본 실패: {type(e).__name__}")
    print(f"빠진 칸 다시 채움: 채움 {fixed} · 아직 {left}")
    return 3 if left else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true", help="만들어서 보여 주기만(파일 안 씀)")
    ap.add_argument("--no-memes", action="store_true", help="③ 밈 건너뛰기(시험용 · claude 안 부름)")
    ap.add_argument("--refresh-sounds", action="store_true", help="④ 음원만 새로 고침(새 음원이 있을 때 · 한 주 한 번) · push")
    ap.add_argument("--force", action="store_true", help="--refresh-sounds 와 함께: 조건 없이 한 번(시험용)")
    ap.add_argument("--refresh-ip", action="store_true", help="이번 주 브리프의 ② IP 칸만 다시 만들어(카드 수 · 점유율 칸) 그림 채우고 공개 사본 push")
    ap.add_argument("--refresh-videos", action="store_true", help="이번 주 브리프의 ① 이주의 영상 칸만 다시 만들어(줄당 10개) 그림 채우고 공개 사본 push")
    ap.add_argument("--repair", action="store_true", help="이번 주 브리프에서 실패(errors)한 칸만 다시 채움 · 성공한 칸은 그대로 · 아직 빠진 칸이 있으면 종료 코드 3")
    ap.add_argument("--fill-thumbs", action="store_true", help="이번 주 브리프의 그림만 다시 찾아 고치고 공개 사본 push(분석은 다시 안 함)")
    args = ap.parse_args()
    if args.refresh_ip:
        refresh_repo()
        doc = jload(OUT / "latest.json")
        if not doc or doc.get("version") != 2:
            print("latest.json 없음")
            return 1
        errs = []
        got = safe(sec_ip, date.fromisoformat(doc["week"]), errs)
        if not got:
            print("② IP 다시 만들기 실패 · 그대로", errs)
            return 1
        for sec in doc["sections"]:
            if sec["key"] == "ip":
                sec["platforms"] = [{"platform": pl, "label": lab, "items": got[pl]} for pl, lab in PLATS if got.get(pl)]
        fill_thumbs(doc["sections"])
        write_brief(doc)
        print("공개 사본:", publish_public(doc, "② IP 카드 10개"))
        return 0
    if args.refresh_videos:
        refresh_repo()
        doc = jload(OUT / "latest.json")
        if not doc or doc.get("version") != 2:
            print("latest.json 없음")
            return 1
        errs = []
        got = safe(sec_videos, date.fromisoformat(doc["week"]), errs)
        if not got:
            print("① 영상 다시 만들기 실패 · 그대로", errs)
            return 1
        for sec in doc["sections"]:
            if sec["key"] == "videos":
                sec["platforms"] = [{"platform": pl, "label": lab, "items": got[pl]} for pl, lab in PLATS if got.get(pl)]
        fill_thumbs(doc["sections"])
        write_brief(doc)
        print("공개 사본:", publish_public(doc, "① 이주의 영상 줄당 10개"))
        return 0
    if args.fill_thumbs:
        refresh_repo()
        doc = jload(OUT / "latest.json")
        if not doc or doc.get("version") != 2:
            print("latest.json 없음")
            return 1
        fill_thumbs(doc["sections"])
        write_brief(doc)
        print("공개 사본:", publish_public(doc, "그림 다시 찾기"))
        return 0
    if args.refresh_sounds:
        refresh_repo()
        r = refresh_sounds(force=args.force, git_push=True)
        print(r or "④ 새로 고침 할 것 없음")
        return 0
    today = date.today()
    monday = today - timedelta(days=today.weekday())
    prev = jload(OUT / "latest.json")
    if not args.dry and prev and prev.get("version") == 2 and prev.get("errors") and \
            date.fromisoformat(prev["week"]) >= monday:
        refresh_repo()  # 같은 주에 빠진 칸이 있으면 새로 만들지 않고 빠진 칸만 채움(catchup 재시도 · 12/22)
        return repair(prev)
    if args.repair:
        print("이번 주 브리프에 빠진 칸 없음")
        return 0
    if not args.dry:
        if not net_ok():
            print("인터넷이 안 돼서 시작 못 함 · 나중에 다시")
            return 4
        refresh_repo()
    errs = []
    fns = {"videos": sec_videos, "ip": sec_ip, "memes": (lambda t: {}) if args.no_memes else sec_memes,
           "sounds": sec_sounds, "rivals": sec_rivals}
    doc = {"version": 2, "week": today.isoformat(), "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
           "sources": {"tiktok_sound": sound_date("tiktok"), "youtube_sound": sound_date("youtube")}, "sections": []}
    for key, title in SECTIONS:
        if key == "memes" and not MEMES_ON:
            continue  # 꺼 둔 칸 · errors 에 안 넣음
        got = safe(fns[key], today, errs)
        doc["sections"].append({"key": key, "title": title, "platforms": [
            {"platform": p, "label": lab, "items": got[p]} for p, lab in PLATS if got.get(p)]})
    n = sum(len(p["items"]) for s in doc["sections"] for p in s["platforms"])
    if errs:
        doc["errors"] = errs
    if args.dry:
        print(json.dumps(doc, ensure_ascii=False, indent=1))
        return 0
    if n < 10:
        print(f"주간 브리프 실패 · 카드 {n}장뿐 · 지난 latest 그대로 · {errs}")
        return 1
    fill_thumbs(doc["sections"])
    write_brief(doc)
    try:
        print("공개 사본:", publish_public(doc))
    except Exception as e:  # noqa: BLE001 — 공개 사본이 실패해도 브리프는 그대로
        print(f"공개 사본 실패: {type(e).__name__}")
    try:  # IP 요약(새 IP 카드만 · 맥 claude -p · 비용 0 · 총괄 승인 12/15)
        import ip_summary
        ip_summary.run()
    except Exception as e:  # noqa: BLE001
        print(f"IP 요약 건너뜀: {type(e).__name__}")
    try:
        prune_thumbs()
    except OSError:
        pass
    print(f"주간 브리프 완료: weekly_brief/{today.isoformat()}.json · 카드 {n}장" + (f" · 건너뛴 칸 {errs}" if errs else ""))
    return 3 if errs else 0  # 칸이 빠졌으면 0 이 아니게 끝냄 → catchup 이 15분 뒤 다시(빠진 칸만 · 최대 3번 · 12/22)


if __name__ == "__main__":
    sys.exit(main())
