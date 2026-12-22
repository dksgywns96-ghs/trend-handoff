"""자동 추천 채널 — 다른 탭 자료(읽기만)로 채널을 골라 추적 목록에 '자동 추천'으로 넣어요.

출처(모두 읽기만 · 다른 프로젝트 파일은 고치지 않음):
  - 대시보드 저장소 origin/main 의 data/trends.db(YouTube 인기 영상 · 쇼츠 순위 · TikTok 인기 영상),
    data/explain.json(키워드 설명 영상), data/keyword_rank/history.json(유행 IP 해시태그 · 크리에이터),
    data/roblox_trend.json(Roblox 게임 칸), data/crosscheck/*.json(IP · 밈 이름), rules/roblox_games.json
    → git fetch 는 30분에 한 번, 대시보드 저장소의 origin/main 은 건드리지 않게 따로 받은 참조(refs/account-tracker/main)에서 읽어요.
  - 월별 인기 영상: youtube_monthly/cache/<이번 달 · 지난달>*.v2.json (로컬 캐시)

비용: 후보 계산은 0(로컬 파일만). 새 채널 확인 · 수집은 channels · playlistItems · videos(1회 1단위)만,
      자동 추천 몫은 하루(태평양시) AUTO_DAILY_UNITS 단위 상한. search.list 는 쓰지 않아요.
TikTok · Instagram 작성자는 '후보'로만 보여 주고 수집하지 않아요(Apify 추가 사용 없음).
"""
import json
import math
import re
import sqlite3
import subprocess
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CACHE = HERE / "cache"
MONTHLY = ROOT / "youtube_monthly" / "cache"
KST = timezone(timedelta(hours=9))

AUTO_MAX = 30             # 자동 추천 상한(고정 포함) · 넘으면 점수 낮은 것부터 교체
AUTO_DAILY_UNITS = 300    # 자동 추천 몫 YouTube 할당량(하루 · 태평양시)
PER_CHANNEL = 3           # 채널 하나 수집 = channels 1 + playlistItems 1 + videos 1
FETCH_EVERY = 30 * 60     # git fetch 간격(초)
WINDOW_DAYS = 14          # 대시보드 · TikTok 자료는 최근 14일만
SRC_CAP = int(AUTO_MAX * 0.4)  # 한 출처에서 온 추천은 전체의 40%(12개)까지(총괄 2026-12-07 · 월별(애니) 쏠림 방지)
SWAP_MARGIN = 1.0         # 교체할 때 이 점수만큼은 더 높아야(목록이 자꾸 흔들리지 않게)
REF = "refs/account-tracker/main"

GIT_FILES = {
    "trends.db": "data/trends.db",
    "explain.json": "data/explain.json",
    "kr_history.json": "data/keyword_rank/history.json",
    "roblox_trend.json": "data/roblox_trend.json",
    "roblox_games.json": "rules/roblox_games.json",
    "anilist.json": "data/crosscheck/anilist.json",
    "netflix.json": "data/crosscheck/netflix.json",
    "steam.json": "data/crosscheck/steam.json",
    "kym.json": "data/crosscheck/kym.json",
}

TAB = {
    "dash_video": "대시보드 인기 영상",
    "dash_shorts": "대시보드 쇼츠 순위",
    "monthly": "월별 인기 영상",
    "monthly_anim": "월별 인기 영상(애니)",
    "explain": "키워드 랭킹 설명 영상",
    "roblox": "Roblox 게임 칸",
    "tt_video": "대시보드 TikTok 인기 영상",
    "tt_ip": "유행 IP 해시태그 크리에이터",
}
FAMILY = {"dash_video": "dash", "dash_shorts": "dash", "monthly": "monthly", "monthly_anim": "monthly", "explain": "explain",
          "roblox": "roblox", "tt_video": "tt_video", "tt_ip": "tt_ip"}  # 같은 사이트 탭은 한 번만 셈
# 채널의 '출처'(목록 균형용) · 앞에 있을수록 우선: Roblox 주제 > 쇼츠 순위 > 대시보드 인기 > 키워드 > 유행 IP · 밈 이름 > 월별
SRC_ORDER = ["roblox", "dash_shorts", "dash_video", "explain", "ip", "monthly"]
SRC_LABEL = {"roblox": "Roblox", "dash_shorts": "쇼츠 순위", "dash_video": "대시보드 인기", "explain": "키워드",
             "ip": "유행 IP · 밈", "monthly": "월별"}
GAME_RE = re.compile(r"roblox|minecraft|fortnite|gaming|\bgame|게임|ゲーム|마크|sprunki|poppy playtime|fnaf|among us", re.I)
REG_ORDER = ["KR", "US", "JP", "GB", "BR", "MX", "IN", "ID"]
REG = {"KR": "한국", "US": "미국", "JP": "일본", "GB": "영국", "BR": "브라질", "MX": "멕시코", "IN": "인도", "ID": "인도네시아", "ALL": "전체"}

ROBLOX_RE = re.compile(r"roblox|로블록스|ロブロックス|roblux|\bobby\b", re.I)
# 유아 · 어린이 대상(기피 · 사용자 지시 2026-12-07) — YouTube madeForKids 를 먼저 보고, 그다음 이 낱말
KIDS_RE = re.compile(r"\bkids?\b|nursery|\bbab(y|ies)\b|toddler|preschool|kindergarten|cocomelon|peppa|\bbluey\b|baby ?shark|pinkfong|"
                     r"little ?baby ?bum|super ?simple ?songs|chu ?chu ?tv|learn(ing)? colou?rs|colou?rs? song|abc song|phonics|finger family|"
                     r"wheels on the bus|cartoons? for kids|for children|children'?s songs?|bedtime stor|동요|유아|어린이|아기|키즈|뽀로로|핑크퐁|"
                     r"타요|童謡|幼児|子供向け|こども向け|キッズ", re.I)
TOPICAL = ("roblox", "game_anim", "story_short")  # 좁히기(사용자 지시 2026-12-07): 이 주제가 하나라도 있어야 자동 추천 후보
ANIM_RE = re.compile(r"animation|animated|animatic|cartoon|애니메이션|애니|アニメ|\bstory\b|storytime|스토리|ストーリー|만화|漫画|comic", re.I)


def now_kst():
    return datetime.now(KST)


# ───────────────────────── 출처 읽기 ─────────────────────────
def _git(*args, timeout=30):
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, timeout=timeout)


def refresh_sources(force=False):
    """대시보드 저장소 최신본을 cache/ 로. 실패하면 지난 캐시 → 없으면 작업 폴더 파일을 씀."""
    CACHE.mkdir(exist_ok=True)
    stamp = CACHE / "fetched_at.txt"
    st = {"fetch": None, "commit_at": None, "errors": []}
    last = float(stamp.read_text()) if stamp.exists() else 0
    if force or time.time() - last > FETCH_EVERY:
        try:
            r = _git("fetch", "-q", "--no-write-fetch-head", "origin", f"+refs/heads/main:{REF}", timeout=40)
            if r.returncode == 0:
                stamp.write_text(str(time.time()))
                last = time.time()
            else:
                st["errors"].append("대시보드 저장소 최신본 받기 실패(지난 자료로 계산)")
        except Exception:
            st["errors"].append("대시보드 저장소 최신본 받기 실패(지난 자료로 계산)")
    st["fetch"] = datetime.fromtimestamp(last, KST).isoformat(timespec="minutes") if last else None
    try:
        r = _git("log", "-1", "--format=%cI", REF)
        st["commit_at"] = r.stdout.decode().strip() or None
    except Exception:
        pass
    shas_p = CACHE / "shas.json"
    shas = json.loads(shas_p.read_text()) if shas_p.exists() else {}
    for name, path in GIT_FILES.items():
        dst = CACHE / name
        try:
            r = _git("rev-parse", f"{REF}:{path}")
            sha = r.stdout.decode().strip() if r.returncode == 0 else None
            if sha and (shas.get(name) != sha or not dst.exists()):
                blob = _git("cat-file", "blob", sha, timeout=60)
                if blob.returncode == 0:
                    tmp = dst.with_suffix(dst.suffix + ".tmp")
                    tmp.write_bytes(blob.stdout)
                    tmp.replace(dst)
                    shas[name] = sha
        except Exception:
            pass
        if not dst.exists() and (ROOT / path).exists():  # git 이 안 되면 작업 폴더 파일(읽기만)
            dst.write_bytes((ROOT / path).read_bytes())
    shas_p.write_text(json.dumps(shas))
    return st


def _load(name, default=None):
    p = CACHE / name
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return default


def _vid_from_url(u):
    m = re.search(r"(?:v=|/shorts/|youtu\.be/)([\w-]{11})", u or "")
    return m.group(1) if m else None


def name_lists():
    """주제 판정용 이름: Roblox 게임 사전 · IP(애니 · 넷플릭스 · 스팀) · 밈(KYM)"""
    games = []
    for g in (_load("roblox_games.json", {}) or {}).get("games", []):
        for a in g.get("aliases", []):
            if len(a) >= 4:
                games.append((a.lower(), g["name"], bool(g.get("roblox_only"))))
    ips = []
    for f, label in (("anilist.json", "IP"), ("netflix.json", "IP"), ("steam.json", "IP"), ("kym.json", "밈")):
        for it in (_load(f, {}) or {}).get("items", []):
            n = (it.get("name") or "").strip()
            if len(n) >= 6 or (" " in n and len(n) >= 5):
                ips.append((n.lower(), n, label))
    return games, ips


def topics(text, games, ips):
    t = (text or "").lower()
    out = {}
    has_rb = bool(ROBLOX_RE.search(t))
    for a, name, only in games:
        if a in t and (has_rb or not only):
            out.setdefault("game", name)
            has_rb = True
    if has_rb:
        out["roblox"] = True
    if ANIM_RE.search(t):
        out["anim"] = True
    for a, name, label in ips:
        if re.search(r"(?<!\w)" + re.escape(a) + r"(?!\w)", t):
            out.setdefault("ip", (label, name))
            break
    return out


def yt_records(conn):
    """YouTube 출처 기록: {cid, name, vid, title, views, tab, region, day, short, kw}"""
    since = (now_kst() - timedelta(days=WINDOW_DAYS)).strftime("%Y-%m-%d")
    vc = {r[0]: (r[1], r[2]) for r in conn.execute("SELECT video_id, channel_id, channel_title FROM vid_channel")}
    for vid, meta in conn.execute("SELECT video_id, meta FROM trend_meta"):
        cid = (json.loads(meta) or {}).get("channel_id")
        if cid and vid not in vc:
            vc[vid] = (cid, None)
    recs, status = [], {}
    db = CACHE / "trends.db"
    if db.exists():
        t = sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)
        try:
            n = 0
            for day, kind, region, vid, title, extra in t.execute(
                    "SELECT date, kind, region, external_id, title, extra FROM items WHERE platform='youtube' "
                    "AND kind IN ('video','shorts') AND date>=?", (since,)):
                ex = json.loads(extra or "{}")
                recs.append({"cid": vc.get(vid, (None,))[0], "name": ex.get("channel"), "vid": vid, "title": title,
                             "views": ex.get("views"), "tab": "dash_shorts" if kind == "shorts" else "dash_video",
                             "region": region, "day": day, "short": kind == "shorts"})
                n += 1
            last = t.execute("SELECT MAX(date) FROM items WHERE platform='youtube'").fetchone()[0]
            status["dash"] = f"대시보드 YouTube {n}개(최근 {WINDOW_DAYS}일 · 마지막 {last})"
        finally:
            t.close()
    # 월별 인기 영상(이번 달 · 지난달 · 나라별 + 애니)
    months = {now_kst().strftime("%Y-%m"), (now_kst().replace(day=1) - timedelta(days=1)).strftime("%Y-%m")}
    files = sorted(p for p in MONTHLY.glob("*.v2.json") if p.name[:7] in months) if MONTHLY.exists() else []
    n = 0
    for p in files:
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        tab = "monthly_anim" if "_ganim" in p.name else "monthly"
        for it in d.get("items", []):
            recs.append({"cid": it.get("channelId"), "name": it.get("channel"), "vid": it.get("id"), "title": it.get("title"),
                         "views": it.get("views"), "tab": tab, "region": d.get("region"), "day": d.get("month"),
                         "short": bool(it.get("short"))})
            n += 1
    status["monthly"] = f"월별 인기 영상 {n}개(파일 {len(files)}개 · {', '.join(sorted(months))})"
    # 키워드 랭킹 설명 영상
    n = 0
    for key, e in (_load("explain.json", {}) or {}).items():
        if not isinstance(e, dict):
            continue
        for v in e.get("videos", []) or []:
            recs.append({"cid": vc.get(v.get("id"), (None,))[0], "name": v.get("channel"), "vid": v.get("id"), "title": v.get("title"),
                         "views": v.get("views"), "tab": "explain", "region": None, "day": v.get("views_at") or e.get("at"),
                         "short": None, "kw": e.get("ko") or key})
            n += 1
    status["explain"] = f"키워드 설명 영상 {n}개"
    # Roblox 게임 칸(우리 추적 채널 영상은 빼고)
    n = 0
    for g in (_load("roblox_trend.json", {}) or {}).get("items", []):
        for v in g.get("videos", []) or []:
            if v.get("source") == "tracker_video":
                continue
            vid = _vid_from_url(v.get("url"))
            recs.append({"cid": vc.get(vid, (None,))[0], "name": v.get("channel"), "vid": vid, "title": v.get("title"),
                         "views": v.get("views"), "tab": "roblox", "region": v.get("region"), "day": v.get("date"),
                         "short": "/shorts/" in (v.get("url") or ""), "kw": g.get("name")})
            n += 1
    status["roblox"] = f"Roblox 게임 칸 영상 {n}개(추적 채널 것 제외)"
    return recs, status


def tiktok_records():
    since = (now_kst() - timedelta(days=WINDOW_DAYS)).strftime("%Y-%m-%d")
    recs = []
    db = CACHE / "trends.db"
    if db.exists():
        t = sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)
        try:
            for day, region, title, url, extra in t.execute(
                    "SELECT date, region, title, url, extra FROM items WHERE platform='tiktok' AND kind='video' AND date>=?", (since,)):
                ex = json.loads(extra or "{}")
                if ex.get("author"):
                    recs.append({"author": ex["author"], "title": title, "url": url, "views": ex.get("views"),
                                 "tab": "tt_video", "region": region, "day": day})
        finally:
            t.close()
    h = _load("kr_history.json", {}) or {}
    snaps = h.get("ip") or []
    if snaps:
        s = snaps[-1]
        for lk, items in (s.get("lists") or {}).items():
            region, _, industry = lk.partition(":")
            for it in items:
                for c in it.get("creators") or []:
                    recs.append({"author": c, "title": it.get("title"), "url": it.get("url"), "views": None, "tab": "tt_ip",
                                 "region": region, "day": (s.get("at") or "")[:10], "kw": f"{it.get('title')}({industry})"})
    return recs


# ───────────────────────── 점수 ─────────────────────────
def _norm_name(s):
    return re.sub(r"\s+", " ", (s or "").strip()).lower()


def _short(s, n=34):
    s = re.sub(r"\s+", " ", s or "").strip()
    return s if len(s) <= n else s[:n - 1] + "…"


def score_groups(recs, games, ips, key_fn):
    groups = defaultdict(lambda: {"recs": [], "tabs": defaultdict(set), "regions": set(), "days": set(), "vids": {}, "topic": {}})
    for r in recs:
        k = key_fn(r)
        if not k:
            continue
        g = groups[k]
        g["recs"].append(r)
        g["tabs"][r["tab"]].add(r.get("region") or "")
        if r.get("region") and r["region"] != "ALL":
            g["regions"].add(r["region"])
        if r.get("day"):
            g["days"].add(r["day"])
        vkey = r.get("vid") or r.get("url") or r.get("title")
        old = g["vids"].get(vkey)
        if not old or (r.get("views") or 0) > (old.get("views") or 0):
            g["vids"][vkey] = r
        tp = topics(f"{r.get('title') or ''} {r.get('kw') or ''} {r.get('name') or ''}", games, ips)
        for tk, tv in tp.items():
            if tk not in g["topic"]:
                g["topic"][tk] = (tv, r)
        if r.get("kw") and "kw" not in g["topic"] and r["tab"] in ("explain", "roblox", "tt_ip"):
            g["topic"]["kw"] = (r["kw"], r)
        if r["tab"] == "monthly_anim" and "anim" not in g["topic"]:
            g["topic"]["anim"] = (True, r)  # 월별 인기 '애니' 칸 = 애니메이션 분류
    out = []
    for k, g in groups.items():
        ntab, nreg, nday, nvid = len({FAMILY[t] for t in g["tabs"]}), len(g["regions"]), len(g["days"]), len(g["vids"])
        shorts = [v for v in g["vids"].values() if v.get("short")]
        s = 3 * ntab + 1.5 * min(nreg, 5) + 0.5 * min(nday, 7) + 0.4 * min(nvid, 10)
        tp = g["topic"]
        mostly_short = bool(nvid) and len(shorts) * 2 >= nvid
        text = " ".join(f"{r.get('title') or ''} {r.get('name') or ''}" for r in g["recs"])
        gamey = "roblox" in tp or bool(GAME_RE.search(text))
        if "roblox" in tp:
            s += 12 + (3 if "game" in tp else 0)  # Roblox(게임 이름 사전에 맞으면 더)
        if "anim" in tp:
            s += 6
            if gamey:
                s += 4  # 게임 애니
            if mostly_short:
                s += 3  # 스토리형 쇼츠
        if mostly_short:
            s += 1
        if "ip" in tp:
            s += 1.5
        repeat = ntab >= 2 or nreg >= 2 or nday >= 2 or nvid >= 2
        fams = {t if not t.startswith("monthly") else "monthly" for t in g["tabs"]}
        if "roblox" in tp or "roblox" in fams:
            fams.add("roblox")
        if "ip" in tp:
            fams.add("ip")
        src = next((x for x in SRC_ORDER if x in fams), None)
        fit = [x for x in ("roblox", "anim") if x in tp]
        if "anim" in tp and gamey and "roblox" not in tp:
            fit.append("game_anim")
        if "anim" in tp and mostly_short:
            fit.append("story_short")
        out.append({"key": k, "score": round(s, 1), "repeat": repeat, "g": g, "ntab": ntab, "nreg": nreg, "nday": nday, "nvid": nvid,
                    "fit": fit, "src": src, "topical": any(x in fit for x in TOPICAL),
                    # 넣을 수 있는 후보: 주제가 맞고, 두 번 이상 나왔거나 Roblox 주제(Roblox 는 한 번만 나와도 · 좁히기 2026-12-07)
                    "eligible": any(x in fit for x in TOPICAL) and (repeat or "roblox" in fit)})
    out.sort(key=lambda c: -c["score"])
    return out


def why_line(c):
    """근거 한 줄: 어느 탭(나라) · 대표 영상 · 키워드 · IP · 주제"""
    g = c["g"]
    parts = []
    for tab, regs in sorted(g["tabs"].items(), key=lambda kv: -len(kv[1])):
        rs = [REG.get(x, x) for x in sorted((x for x in regs if x and x != "ALL"), key=lambda x: (REG_ORDER.index(x) if x in REG_ORDER else 99, x))]
        parts.append(TAB[tab] + (f" {'·'.join(rs[:4])}{' 외' if len(rs) > 4 else ''}" if rs else ""))
    line = " + ".join(parts)
    if c["nday"] >= 2 and any(t in g["tabs"] for t in ("dash_video", "dash_shorts", "tt_video")):
        line += f" · {c['nday']}일에 걸쳐"
    top = max(g["vids"].values(), key=lambda v: v.get("views") or 0)
    line += f" · 대표 '{_short(top.get('title'))}'"
    if top.get("views"):
        line += f"({_fmt(top['views'])}회)"
    tp = g["topic"]
    tags = []
    if "game" in tp:
        tags.append(f"Roblox 게임 '{tp['game'][0]}'")
    elif "roblox" in tp:
        tags.append("Roblox")
    if "anim" in tp:
        tags.append("애니 · 스토리")
    if "ip" in tp:
        tags.append(f"{tp['ip'][0][0]} '{tp['ip'][0][1]}'")
    if "kw" in tp and "game" not in tp:
        tags.append(f"키워드 '{tp['kw'][0]}'")
    if tags:
        line += " · 주제: " + ", ".join(tags)
    return line


def _fmt(n):
    if n is None:
        return "-"
    if n >= 1e8:
        return f"{n / 1e8:.1f}".rstrip("0").rstrip(".") + "억"
    if n >= 1e4:
        return f"{round(n / 1e4):,}만"
    return f"{n:,}"


# ───────────────────────── 목록 관리 ─────────────────────────
def ensure_tables(conn):
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS vid_channel (video_id TEXT PRIMARY KEY, channel_id TEXT, channel_title TEXT, fetched_at TEXT);
    CREATE TABLE IF NOT EXISTS auto_recs (
        channel_id TEXT PRIMARY KEY, title TEXT, score REAL, why TEXT, detail TEXT,
        state TEXT,            -- on(목록에 있음) · replaced(점수가 밀려 빠짐 · 다시 들어올 수 있음) · removed(사람이 뺌 · 다시 안 넣음)
        pinned INTEGER DEFAULT 0, added_at TEXT, seen_at TEXT, updated_at TEXT, note TEXT);
    """)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(auto_recs)")}
    if "src" not in cols:
        conn.execute("ALTER TABLE auto_recs ADD COLUMN src TEXT")  # 출처(SRC_ORDER 중 하나 · 목록 균형용)
    if "kids_why" not in cols:  # 유아 만화 기피: state='kids' · 까닭 한 줄 · 사람이 풀면 kids_ok=1
        conn.execute("ALTER TABLE auto_recs ADD COLUMN kids_why TEXT")
        conn.execute("ALTER TABLE auto_recs ADD COLUMN kids_ok INTEGER DEFAULT 0")
    if "mfk" not in {r[1] for r in conn.execute("PRAGMA table_info(vid_channel)")}:
        conn.execute("ALTER TABLE vid_channel ADD COLUMN mfk INTEGER")  # YouTube status.madeForKids(영상)
    conn.execute("CREATE TABLE IF NOT EXISTS chan_flags (channel_id TEXT PRIMARY KEY, mfk INTEGER, checked_at TEXT)")  # 채널 madeForKids
    conn.commit()


def save_chan_flag(conn, ch):
    """channels.list 결과(part 에 status 포함)의 madeForKids 저장 · 추가 단위 없음"""
    st = (ch or {}).get("status") or {}
    if ch and "madeForKids" in st:
        ensure_tables(conn)
        conn.execute("INSERT OR REPLACE INTO chan_flags VALUES (?,?,?)", (ch["id"], int(bool(st["madeForKids"])), now_kst().isoformat(timespec="seconds")))


def save_vid_flags(conn, items, cid=None):
    """videos.list 결과(part 에 status 포함)의 madeForKids · 채널 저장 · 추가 단위 없음"""
    ensure_tables(conn)
    ts = now_kst().isoformat(timespec="seconds")
    for it in items:
        st, sn = it.get("status") or {}, it.get("snippet") or {}
        mfk = int(bool(st["madeForKids"])) if "madeForKids" in st else None
        conn.execute("INSERT OR REPLACE INTO vid_channel (video_id, channel_id, channel_title, fetched_at, mfk) VALUES (?,?,?,?,?)",
                     (it["id"], sn.get("channelId") or cid, sn.get("channelTitle"), ts, mfk))


def kids_reason(conn, cid, name, texts):
    """유아 · 어린이 대상이면 까닭 한 줄, 아니면 None. 순서: 채널 madeForKids → 영상 madeForKids → 채널 이름 → 영상 제목 · 태그"""
    yt_says_no = False  # YouTube 가 '아동용 아님'이라고 알려 준 채널은 제목 낱말 기준을 더 엄하게(Roblox 롤플레이의 baby · toddler 같은 오탐 방지)
    if cid:
        r = conn.execute("SELECT mfk FROM chan_flags WHERE channel_id=?", (cid,)).fetchone()
        if r and r[0]:
            return "YouTube 채널 설정이 '아동용(madeForKids)'"
        known = [m for (m,) in conn.execute("SELECT mfk FROM vid_channel WHERE channel_id=? AND mfk IS NOT NULL", (cid,))]
        k = sum(known)
        if known and k * 2 >= len(known) and k >= 1:
            return f"YouTube 가 영상 {k}/{len(known)}개를 '아동용(madeForKids)'으로 표시"
        yt_says_no = (r is not None and r[0] == 0) or len(known) >= 3
    m = KIDS_RE.search(name or "")
    if m:
        return f"채널 이름 '{_short(name, 24)}'에 유아 낱말 '{m.group(0)}'"
    hits = [(t, KIDS_RE.search(t)) for t in texts if t]
    hits = [(t, m) for t, m in hits if m]
    n = len([t for t in texts if t])
    if (len(hits) >= 5 and len(hits) * 10 >= 6 * n) if yt_says_no else (len(hits) >= 2 and len(hits) * 10 >= 3 * n):
        return f"영상 제목 · 태그 {len(hits)}/{len([t for t in texts if t])}개에 유아 낱말(예: '{hits[0][1].group(0)}')"
    return None


def _cand_texts(conn, c):
    texts = [r.get("title") for r in c["g"]["recs"]]
    if c.get("cid"):
        texts += [f"{t or ''} {' '.join(json.loads(tg or '[]'))}" for t, tg in
                  conn.execute("SELECT title, tags FROM videos WHERE channel_id=? ORDER BY published DESC LIMIT 30", (c["cid"],))]
    return list(dict.fromkeys(texts))


def excluded_ids(conn):
    """우리 팀 · 직접 넣은 채널(자동 추천에서 빼요)"""
    own, manual = set(), set()
    for cid, entry, o, active in conn.execute("SELECT channel_id, entry, own, active FROM channels"):
        if o:
            own.add(cid)
        elif not (entry or "").startswith("auto:") and active:
            manual.add(cid)
    own_names = {_norm_name(r[0]) for r in conn.execute("SELECT title FROM channels WHERE own=1") if r[0]}
    return own, manual, own_names


def compute(conn):
    """후보 계산(비용 0). 반환: (youtube 후보, tiktok 후보, 출처 상태)"""
    ensure_tables(conn)
    games, ips = name_lists()
    recs, status = yt_records(conn)
    own, manual, own_names = excluded_ids(conn)
    kids_ok = {r[0] for r in conn.execute("SELECT channel_id FROM auto_recs WHERE kids_ok=1")}
    # 같은 이름이 id 로 확인된 적 있으면 그 id 로 모음
    name2cid = {}
    for r in recs:
        if r.get("cid") and r.get("name"):
            name2cid.setdefault(_norm_name(r["name"]), r["cid"])

    def key(r):
        if _norm_name(r.get("name")) in own_names or r.get("cid") in own:
            return None
        cid = r.get("cid") or name2cid.get(_norm_name(r.get("name")))
        return cid or ("name:" + _norm_name(r["name"]) if r.get("name") else None)
    yt = score_groups(recs, games, ips, key)
    for c in yt:
        c["cid"] = None if c["key"].startswith("name:") else c["key"]
        c["title"] = next((r["name"] for r in c["g"]["recs"] if r.get("name")), c["key"])
        c["manual"] = c["cid"] in manual
        c["why"] = why_line(c)
        c["kids"] = None if c["cid"] in kids_ok else kids_reason(conn, c["cid"], c["title"], _cand_texts(conn, c))
    tt = score_groups(tiktok_records(), games, ips, lambda r: r.get("author"))
    for c in tt:
        c["title"] = "@" + c["key"]
        c["url"] = f"https://www.tiktok.com/@{c['key']}"
        c["why"] = why_line(c)
        c["kids"] = kids_reason(conn, None, c["key"], [r.get("title") for r in c["g"]["recs"]])
    status["tiktok"] = f"TikTok 작성자 {len(tt)}명(후보로만)"
    return yt, tt, status


def _detail(c):
    g = c["g"]
    top = sorted(g["vids"].values(), key=lambda v: -(v.get("views") or 0))[:3]
    return json.dumps({"tabs": {TAB[t]: sorted(x for x in r if x) for t, r in g["tabs"].items()}, "n_videos": c["nvid"],
                       "n_days": c["nday"], "n_regions": c["nreg"], "fit": c["fit"],
                       "videos": [{"title": v.get("title"), "vid": v.get("vid"), "views": v.get("views"), "tab": TAB[v["tab"]]} for v in top]},
                      ensure_ascii=False)


def sync(conn, yt):
    """후보 → auto_recs 목록. 고정은 그대로 · 뺀 것은 다시 안 넣음 · 30개 넘으면 점수 낮은 것부터 교체 ·
    한 출처는 SRC_CAP(12)개까지(넘친 것은 고정 아닌 것 중 점수 낮은 것부터 빼고, 다른 출처 후보로 채움 · 모자라면 빈자리)."""
    ts = now_kst().isoformat(timespec="seconds")
    rows = {r[0]: {"state": r[1], "pinned": r[2], "score": r[3], "src": r[4], "title": r[5], "detail": r[6], "kids_ok": r[7]}
            for r in conn.execute("SELECT channel_id, state, pinned, score, src, title, detail, kids_ok FROM auto_recs")}
    by = {c["cid"]: c for c in yt if c["cid"]}
    changes = []
    # 유아 만화 = 기피: 후보에 보이면 'kids' 로 따로 적고(고정이어도 뺌) 자동 추천에 넣지 않음 · 사람이 풀면(kids_ok) 다시 판정 안 함
    for c in yt:
        cid = c["cid"]
        if not cid or not c.get("kids") or c["manual"] or not (c["repeat"] or c["topical"]):
            continue
        row = rows.get(cid)
        if row and (row["state"] == "removed" or row["kids_ok"]):
            continue
        if row and row["state"] == "on":
            changes.append(("out", cid))
        conn.execute("""INSERT INTO auto_recs (channel_id, title, score, why, detail, state, pinned, added_at, seen_at, updated_at, note, src, kids_why)
            VALUES (?,?,?,?,?,'kids',0,?,?,?,'유아 만화 · 기피',?,?) ON CONFLICT(channel_id) DO UPDATE SET state='kids', pinned=0, title=excluded.title,
            score=excluded.score, why=excluded.why, detail=excluded.detail, seen_at=excluded.seen_at, updated_at=excluded.updated_at,
            note=excluded.note, src=excluded.src, kids_why=excluded.kids_why""",
                     (cid, c["title"], c["score"], c["why"], _detail(c), ts, ts, ts, c["src"], c["kids"]))
        rows[cid] = {"state": "kids", "pinned": 0, "score": c["score"], "src": c["src"], "kids_ok": 0}
    # 기피였는데 다시 계산하니 까닭이 없어진 채널(예: YouTube 가 '아동용 아님'으로 확인) → 기피에서 풂(사람이 푼 것과 별개)
    for cid, row in rows.items():
        c = by.get(cid)
        if row["state"] == "kids" and c and not c.get("kids"):
            conn.execute("UPDATE auto_recs SET state='replaced', kids_why=NULL, note='기피 판정 풀림(다시 계산)', updated_at=? WHERE channel_id=?", (ts, cid))
            row["state"] = "replaced"
    # 이미 목록에 있는데 요즘 자료에 안 보이는 채널도 이름 · 저장된 영상으로 다시 판정
    for cid, row in rows.items():
        if row["state"] == "on" and cid not in by and not row["kids_ok"]:
            d = json.loads(row.get("detail") or "{}")
            why = kids_reason(conn, cid, row.get("title"), [v.get("title") for v in d.get("videos", [])] +
                              [t for (t,) in conn.execute("SELECT title FROM videos WHERE channel_id=? LIMIT 30", (cid,))])
            if why:
                conn.execute("UPDATE auto_recs SET state='kids', pinned=0, kids_why=?, note='유아 만화 · 기피', updated_at=? WHERE channel_id=?", (why, ts, cid))
                row.update(state="kids", pinned=0)
                changes.append(("out", cid))
    for cid, row in rows.items():  # 이미 있는 줄 점수 · 출처 갱신
        c = by.get(cid)
        if c:
            conn.execute("UPDATE auto_recs SET score=?, why=?, detail=?, src=?, seen_at=?, updated_at=? WHERE channel_id=?",
                         (c["score"], c["why"], _detail(c), c["src"], ts, ts, cid))
            row.update(score=c["score"], src=c["src"])
        elif row["state"] == "on":
            conn.execute("UPDATE auto_recs SET score=0, note='최근 자료에 안 보임', updated_at=? WHERE channel_id=?", (ts, cid))
            row["score"] = 0
    on = {cid: r for cid, r in rows.items() if r["state"] == "on"}
    # 좁히기: 주제(Roblox · 게임 애니 · 스토리형 애니 쇼츠)가 없는 채널은 빼요(사람이 고정한 것은 그대로)
    for cid, r in list(on.items()):
        c = by.get(cid)
        fit = c["fit"] if c else json.loads(r.get("detail") or "{}").get("fit", [])
        if not r["pinned"] and not any(x in fit for x in TOPICAL):
            conn.execute("UPDATE auto_recs SET state='replaced', note='주제 밖(Roblox · 게임 애니 · 스토리형 애니 쇼츠 아님)', updated_at=? WHERE channel_id=?", (ts, cid))
            on.pop(cid)
            changes.append(("out", cid))

    def drop(vk, note):
        conn.execute("UPDATE auto_recs SET state='replaced', note=?, updated_at=? WHERE channel_id=?", (note, ts, vk))
        conn.execute("UPDATE channels SET active=0 WHERE channel_id=? AND entry LIKE 'auto:%'", (vk,))
        on.pop(vk)
        changes.append(("out", vk))

    def count(src):
        return sum(1 for r in on.values() if r["src"] == src)
    # 출처 상한 넘친 것 덜어내기(고정은 그대로 · 고정만으로 넘치면 그대로 둠)
    for src in SRC_ORDER:
        extra = sorted((r["score"], k) for k, r in on.items() if r["src"] == src and not r["pinned"])
        while count(src) > SRC_CAP and extra:
            vs, vk = extra.pop(0)
            drop(vk, f"출처 균형({SRC_LABEL[src]} {SRC_CAP}개까지)")
    for c in yt:
        cid = c["cid"]
        if not cid or c["manual"] or cid in on or rows.get(cid, {}).get("state") in ("removed", "kids"):
            continue
        if not c["eligible"] or c.get("kids"):
            continue  # 좁히기 · 기피(인기만 높아서는 안 넣음 · 맞는 채널이 모자라면 빈자리)
        if count(c["src"]) >= SRC_CAP:
            continue  # 이 출처는 꽉 참 → 다른 출처 후보로
        if len(on) >= AUTO_MAX:
            victims = sorted((r["score"], k) for k, r in on.items() if not r["pinned"])
            if not victims or c["score"] < victims[0][0] + SWAP_MARGIN:
                continue
            vs, vk = victims[0]
            drop(vk, f"점수 {vs} → '{c['title']}'({c['score']})로 교체")
        conn.execute("""INSERT INTO auto_recs (channel_id, title, score, why, detail, state, pinned, added_at, seen_at, updated_at, note, src)
            VALUES (?,?,?,?,?,'on',0,?,?,?,NULL,?) ON CONFLICT(channel_id) DO UPDATE SET state='on', title=excluded.title,
            score=excluded.score, why=excluded.why, detail=excluded.detail, added_at=excluded.added_at, seen_at=excluded.seen_at,
            updated_at=excluded.updated_at, note=NULL, src=excluded.src""", (cid, c["title"], c["score"], c["why"], _detail(c), ts, ts, ts, c["src"]))
        on[cid] = {"state": "on", "pinned": 0, "score": c["score"], "src": c["src"]}
        changes.append(("in", cid))
    # 직접 넣은 채널이 된 자동 추천은 자동 목록에서 내림(직접 쪽이 우선)
    for cid in [k for k in on if by.get(k, {}).get("manual")]:
        conn.execute("UPDATE auto_recs SET state='replaced', pinned=0, note='직접 넣은 채널이 됨', updated_at=? WHERE channel_id=?", (ts, cid))
    # 예전에 직접 넣었다가 뺀 채널(꺼진 줄)이 자동 추천에 들어오면 자동 추천 줄로 바꿈
    conn.execute("""UPDATE channels SET entry='auto:'||channel_id, sort=1000 WHERE active=0 AND own=0 AND entry NOT LIKE 'auto:%'
        AND channel_id IN (SELECT channel_id FROM auto_recs WHERE state='on')""")
    # 추적 목록에서 켜고 끄기(auto: 로 넣은 줄만 · 직접 넣은 채널은 건드리지 않음)
    conn.execute("UPDATE channels SET active=0 WHERE entry LIKE 'auto:%' AND channel_id NOT IN (SELECT channel_id FROM auto_recs WHERE state='on')")
    conn.execute("UPDATE channels SET active=1 WHERE entry LIKE 'auto:%' AND channel_id IN (SELECT channel_id FROM auto_recs WHERE state='on')")
    conn.commit()
    return changes


def set_pin(conn, cid, pinned):
    conn.execute("UPDATE auto_recs SET pinned=?, updated_at=? WHERE channel_id=? AND state='on'",
                 (1 if pinned else 0, now_kst().isoformat(timespec="seconds"), cid))
    conn.commit()


def unkids(conn, cid):
    """[기피 풀기]: 이 채널은 다시 유아 판정을 하지 않음 · 주제가 맞으면 다음 계산 때 들어올 수 있음"""
    conn.execute("UPDATE auto_recs SET state='replaced', kids_ok=1, note='기피 풀기(사람이 풂)', updated_at=? WHERE channel_id=? AND state='kids'",
                 (now_kst().isoformat(timespec="seconds"), cid))
    conn.commit()


def remove(conn, cid):
    conn.execute("UPDATE auto_recs SET state='removed', pinned=0, note='직접 뺌', updated_at=? WHERE channel_id=?",
                 (now_kst().isoformat(timespec="seconds"), cid))
    conn.execute("UPDATE channels SET active=0 WHERE channel_id=? AND entry LIKE 'auto:%'", (cid,))
    conn.commit()


# ───────────────────────── 할당량 · 수집 ─────────────────────────
def auto_used(conn, day=None):
    from yt import pt_date
    r = conn.execute("SELECT COALESCE(SUM(units),0), COALESCE(SUM(calls),0) FROM quota WHERE pt_date=? AND method LIKE 'auto:%'",
                     (day or pt_date(),)).fetchone()
    return r[0]


def need_vids(conn, ycands, limit=200):
    """videos.list 로 물어볼 영상: ① 이름만 아는 후보의 대표 영상(채널 id 확인) ② 주제가 맞는 후보 중 유아(madeForKids) 판정이 아직 없는 것(대표 3개)"""
    known = {r[0]: r[1] for r in conn.execute("SELECT video_id, mfk FROM vid_channel")}
    need = []
    for c in ycands:
        if not c["eligible"] or (c["cid"] and c.get("kids")):
            continue
        vids = [v["vid"] for v in sorted(c["g"]["vids"].values(), key=lambda v: -(v.get("views") or 0)) if v.get("vid")]
        if not c["cid"]:
            vids = vids[:1]
            need += [v for v in vids if v not in known]
        else:
            need += [v for v in vids[:3] if known.get(v) is None and (v not in known or known[v] is None)]
        if len(need) >= limit:
            break
    return list(dict.fromkeys(need))[:limit]


def resolve(conn, yt, ycands, limit=200):
    """이름만 아는 후보 → 채널 id · 주제 맞는 후보의 madeForKids (videos.list snippet+status · 50개 1단위 · 같은 값)"""
    need = need_vids(conn, ycands, limit)
    tried = {r[0] for r in conn.execute("SELECT video_id FROM vid_channel WHERE mfk IS NULL AND channel_id IS NULL")}
    need = [v for v in need if v not in tried]  # 지워진 영상은 다시 안 물음
    got = 0
    for i in range(0, len(need), 50):
        if auto_used(conn) + 1 > AUTO_DAILY_UNITS:
            break
        batch = need[i:i + 50]
        data = yt.get("videos", {"part": "snippet,status", "id": ",".join(batch)})
        ts = now_kst().isoformat(timespec="seconds")
        items = data.get("items", [])
        save_vid_flags(conn, items)
        seen = {it["id"] for it in items}
        got += len(items)
        for v in batch:  # 지워진 영상 등은 빈 줄로 남겨 다시 묻지 않음
            if v not in seen:
                conn.execute("INSERT OR REPLACE INTO vid_channel (video_id, channel_id, channel_title, fetched_at, mfk) VALUES (?,?,?,?,NULL)", (v, None, None, ts))
        conn.commit()
    return got


def collect_due(conn, yt, log=print):
    """'on' 인 자동 추천 채널 중 오늘(KST) 아직 안 모은 것만 · 하루 몫 안에서"""
    import collect
    day = now_kst().strftime("%Y-%m-%d")
    rows = conn.execute("""SELECT a.channel_id, a.title FROM auto_recs a WHERE a.state='on'
        AND NOT EXISTS (SELECT 1 FROM channel_daily d WHERE d.channel_id=a.channel_id AND d.date=?)
        ORDER BY a.pinned DESC, a.score DESC""", (day,)).fetchall()
    done, skipped, failed = [], 0, []
    order = {r[0]: i for i, r in enumerate(conn.execute("SELECT channel_id FROM auto_recs WHERE state='on' ORDER BY pinned DESC, score DESC"))}
    for cid, title in rows:
        if auto_used(conn) + PER_CHANNEL > AUTO_DAILY_UNITS:
            skipped += 1
            continue
        try:
            ch = collect.fetch_channel(yt, "id", cid)
            if not ch:
                failed.append(title)
                conn.execute("UPDATE auto_recs SET note='채널을 찾지 못함' WHERE channel_id=?", (cid,))
                conn.commit()
                continue
            sn, st = ch["snippet"], ch.get("statistics", {})
            save_chan_flag(conn, ch)
            if (ch.get("status") or {}).get("madeForKids") and not conn.execute("SELECT kids_ok FROM auto_recs WHERE channel_id=?", (cid,)).fetchone()[0]:
                conn.execute("UPDATE auto_recs SET state='kids', pinned=0, kids_why=?, note='유아 만화 · 기피', updated_at=? WHERE channel_id=?",
                             ("YouTube 채널 설정이 '아동용(madeForKids)'", now_kst().isoformat(timespec="seconds"), cid))
                conn.execute("UPDATE channels SET active=0 WHERE channel_id=? AND entry LIKE 'auto:%'", (cid,))
                conn.commit()
                log(f"  · 자동 추천 {sn.get('title')}: 아동용 채널이라 기피로 옮김")
                continue
            uploads = ch.get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads") or "UU" + cid[2:]
            thumb = (sn.get("thumbnails", {}).get("default") or {}).get("url")
            existing = conn.execute("SELECT entry FROM channels WHERE channel_id=?", (cid,)).fetchone()
            if existing and not (existing[0] or "").startswith("auto:"):
                continue  # 직접 넣은 채널이 됐으면 그쪽 수집에 맡김
            conn.execute("""INSERT INTO channels (channel_id, entry, title, handle, thumb, country, uploads, active, sort, status, error, updated_at, own)
                VALUES (?,?,?,?,?,?,?,1,?,'ok',NULL,?,0) ON CONFLICT(channel_id) DO UPDATE SET entry=excluded.entry, title=excluded.title,
                handle=excluded.handle, thumb=excluded.thumb, country=excluded.country, uploads=excluded.uploads, active=1,
                sort=excluded.sort, status='ok', error=NULL, updated_at=excluded.updated_at""",
                         (cid, "auto:" + cid, sn.get("title"), sn.get("customUrl"), thumb, sn.get("country"),
                          uploads, 1000 + order.get(cid, 0), now_kst().isoformat()))
            subs = None if st.get("hiddenSubscriberCount") else collect._int(st.get("subscriberCount"))
            conn.execute("INSERT OR REPLACE INTO channel_daily VALUES (?,?,?,?,?)",
                         (day, cid, subs, collect._int(st.get("viewCount")), collect._int(st.get("videoCount"))))
            conn.execute("UPDATE auto_recs SET title=?, note=NULL WHERE channel_id=?", (sn.get("title"), cid))
            conn.commit()
            pl = yt.get("playlistItems", {"part": "contentDetails", "playlistId": uploads, "maxResults": "50"})
            ids = [x["contentDetails"]["videoId"] for x in pl.get("items", [])]
            if ids:
                collect.save_videos(conn, yt, cid, ids, day)
            done.append(sn.get("title"))
            log(f"  ✓ 자동 추천 {sn.get('title')} · 최근 영상 {len(ids)}개")
        except Exception as e:
            from yt import scrub
            failed.append(title)
            conn.execute("UPDATE auto_recs SET note=? WHERE channel_id=?", (("수집 실패: " + scrub(e))[:200], cid))
            conn.execute("UPDATE channels SET status='error', error=? WHERE channel_id=?", (scrub(e)[:200], cid))
            conn.commit()
            log(f"  ✗ 자동 추천 {title}: {scrub(e)}")
    return done, skipped, failed


def run(conn, log=print, fetch=True):
    """계산 → 목록 맞추기 → (이름만 아는 후보 id 확인 → 다시 맞추기) → 오늘 안 모은 채널 수집. 실패해도 예외를 밖으로 안 던짐."""
    from yt import YT
    out = {"added": [], "collected": [], "skipped": 0, "failed": [], "error": None}
    try:
        ensure_tables(conn)
        status = refresh_sources() if fetch else {}
        yc, tc, st = compute(conn)
        yt = YT(conn, bucket="auto")
        if need_vids(conn, yc) and auto_used(conn) < AUTO_DAILY_UNITS:
            if resolve(conn, yt, yc):  # 이름만 아는 후보 → 채널 id (먼저 확인하고 한 번에 맞춤)
                yc, tc, st = compute(conn)
        ch = sync(conn, yc)
        out["added"] = [cid for k, cid in ch if k == "in"]
        out["collected"], out["skipped"], out["failed"] = collect_due(conn, yt, log)
        if yt.run_units:
            yt.write_log("(자동 추천)")
    except Exception as e:
        from yt import scrub
        out["error"] = scrub(e)
        log("  ✗ 자동 추천: " + out["error"])
    return out


def payload(conn, ycands, tcands, status):
    """화면(자동 추천 탭)용"""
    rows = conn.execute("""SELECT a.channel_id, a.title, a.score, a.why, a.detail, a.state, a.pinned, a.added_at, a.note, c.thumb, c.handle,
        (SELECT subs FROM channel_daily d WHERE d.channel_id=a.channel_id ORDER BY date DESC LIMIT 1),
        (SELECT MAX(date) FROM channel_daily d WHERE d.channel_id=a.channel_id)
        FROM auto_recs a LEFT JOIN channels c ON c.channel_id=a.channel_id ORDER BY a.pinned DESC, a.score DESC""").fetchall()
    srcs = {r[0]: r[1] for r in conn.execute("SELECT channel_id, src FROM auto_recs")}
    kw = {r[0]: r[1] for r in conn.execute("SELECT channel_id, kids_why FROM auto_recs WHERE state='kids'")}

    def item(r):
        return {"src": srcs.get(r[0]), "src_label": SRC_LABEL.get(srcs.get(r[0]), "-"), "id": r[0], "title": r[1], "score": r[2], "why": r[3], "detail": json.loads(r[4] or "{}"), "state": r[5],
                "pinned": bool(r[6]), "added_at": r[7], "note": r[8], "thumb": r[9], "handle": r[10], "subs": r[11], "collected": r[12],
                "url": f"https://www.youtube.com/channel/{r[0]}"}
    items = [item(r) for r in rows]
    on_ids = {x["id"] for x in items if x["state"] == "on"}
    states = {x["id"]: x["state"] for x in items}
    on_list = [x for x in items if x["state"] == "on"]
    by_src = [{"src": k, "label": SRC_LABEL[k], "n": sum(1 for x in on_list if x["src"] == k)} for k in SRC_ORDER]
    nxt = [{"id": c["cid"], "title": c["title"], "score": c["score"], "why": c["why"], "fit": c["fit"],
            "src": c["src"], "src_label": SRC_LABEL.get(c["src"], "-"),
            "full": sum(1 for x in on_list if x["src"] == c["src"]) >= SRC_CAP,
            "wait": "채널 확인 대기" if not c["cid"] else None}
           for c in ycands if c["eligible"] and not c.get("kids") and not c["manual"] and c["cid"] not in on_ids
           and states.get(c["cid"]) not in ("removed", "kids")][:12]
    off_topic = sum(1 for c in ycands if c["repeat"] and not c["topical"] and not c["manual"])
    kids = [dict(x, kids_why=kw.get(x["id"])) for x in items if x["state"] == "kids"]
    try:
        tracked = {r[0].lower() for r in conn.execute("SELECT handle FROM tt_accounts WHERE active=1")}
    except sqlite3.OperationalError:
        tracked = set()
    tt = [{"title": c["title"], "url": c["url"], "score": c["score"], "why": c["why"], "fit": c["fit"],
           "tracked": ("@" + c["title"].lstrip("@")).lower() in tracked, "kids": c.get("kids")}
          for c in tcands if c["topical"] and (c["repeat"] or c["fit"])][:15]
    return {
        "at": now_kst().isoformat(timespec="seconds"),
        "max": AUTO_MAX, "src_cap": SRC_CAP, "by_src": by_src, "units": {"used": auto_used(conn), "max": AUTO_DAILY_UNITS, "per_channel": PER_CHANNEL},
        "on": [x for x in items if x["state"] == "on"],
        "removed": [x for x in items if x["state"] == "removed"],
        "replaced": [x for x in items if x["state"] == "replaced"][:10],
        "next": nxt, "tiktok": tt, "status": status, "kids": kids[:40], "kids_n": len(kids), "off_topic": off_topic,
        "rule": "점수 = 3×나온 탭 수 + 1.5×나라 수(최대 5) + 0.5×날 수(최대 7) + 0.4×영상 수(최대 10) + Roblox 12(게임 이름이 맞으면 +3) · "
                "애니/스토리 6(게임 애니 +4 · 스토리형 쇼츠 +3) · IP/밈 1.5 · 쇼츠 위주 1. 두 번 이상(다른 탭 · 나라 · 날 · 영상) 나온 채널만. "
                f"한 출처는 {SRC_CAP}개(40%)까지. 주제(Roblox · 게임 애니 · 스토리형 애니 쇼츠)가 맞는 채널만 넣고(인기만 높으면 안 넣음 · 모자라면 빈자리 · Roblox 주제는 한 번만 나와도 후보), "
                "유아 · 어린이 대상(YouTube '아동용' 표시 → 이름 · 제목 · 태그 낱말)은 기피.",
    }
