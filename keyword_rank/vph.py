"""시간당 조회수(뜨는 속도 v2 · 12/8 밤 · 사용자 지시 '으뜸 지표') — data/market 영상 줄에 칸 더하기 + data/market/vph.json.

규칙 = design_공통기준.md '뜨는 속도 · 시간당 조회수가 으뜸 지표 (v2)'.
- `at`        : 그 값을 읽은 시각(분까지 · 줄 → 목록 → 파일 순서로 찾음 · 날짜만 있으면 비움)
- `published` : 올린 시각(TikTok · 도우인 = 영상 번호 >>32 · 빌리 = published/posted · IG = timestamp/taken_at · 날짜만이면 그날 정오)
- `vph`       : 같은 영상의 전 기록과 차이 ÷ 시간(3~72시간 · 다른 목록 · 다른 날 파일 기록도 씀 · 음수 버림)
               유튜브 차트(ytcharts) 는 화면 숫자가 '그 기간 조회수'라 일간 ÷ 24 · 주간 ÷ 168(`vph_src`)
- `vph_avg`   : 누적 ÷ 올린 뒤 시간(최소 1시간 · vph 가 없을 때 화면이 씀)
- `age_x`     : 같은 플랫폼 · 같은 값 종류 · 같은 나이 칸(24시간 · 1~3일 · 3~7일 · 7~30일 · 30일+) 가운데값 대비 배수(칸에 5개 이상일 때)
- 값이 1,000 미만(도우인 좋아요는 100 미만)이면 칸을 달지 않음. 한 번에 10배 넘게 뛰면 `vph_check: true`(다음 기록이 확인할 때까지).
기록은 keyword_rank/history/vph_seen.json(영상마다 [시각, 값, 종류] · 14일). 비용 0 · 네트워크 0.
"""
import json
import re
import statistics
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = Path.home() / "trend-explain-repo"
MARKET = REPO / "data" / "market"
SEEN = HERE / "history" / "vph_seen.json"
MED = HERE / "history" / "vph_medians.json"
PUBF = HERE / "history" / "vph_pub.json"
KST = timezone(timedelta(hours=9))
CST = timezone(timedelta(hours=8))
# 칸을 직접 다는 파일(맥이 만드는 것 · Actions 가 만드는 vosscore · buzzlytics · month_ 는 충돌을 피해 vph.json 에만)
INPLACE = ("bilibili_", "douyin_", "ytcharts_", "spytrend_", "tt_reread_", "chartslist_", "alltime_")
SCAN = INPLACE + ("vosscore_", "buzzlytics_", "month_")
TRACKER = HERE.parent / "account_tracker" / "data" / "vph_export.json"  # 계정 추적이 분 단위로 읽어 계산한 값(같은 영상이면 빌려 씀 · 12/14)
SKIP_RE = re.compile(r"_읽는법|alltime_진행")
MIN_GAP, MAX_GAP = 3, 72
KEEP_DAYS = 14
BUCKETS = ((24, "24h"), (72, "1-3d"), (168, "3-7d"), (720, "7-30d"), (10 ** 9, "30d+"))


def log(m):
    print(f"{datetime.now():%m-%d %H:%M:%S} {m}", flush=True)


# ---------- 읽기 ----------
def vid_of(url):
    """주소 → (플랫폼, 영상 키) · 영상이 아니면 None."""
    if not isinstance(url, str):
        return None
    m = re.search(r"(?:youtube\.com/(?:watch\?v=|shorts/)|youtu\.be/)([\w-]{11})", url)
    if m:
        return "youtube", m.group(1)
    m = re.search(r"tiktok\.com/.*?/video/(\d{15,20})", url)
    if m:
        return "tiktok", m.group(1)
    m = re.search(r"douyin\.com/(?:video|note)/(\d{15,20})", url)
    if m:
        return "douyin", m.group(1)
    m = re.search(r"bilibili\.com/video/(BV\w{10})", url)
    if m:
        return "bilibili", m.group(1)
    m = re.search(r"instagram\.com/(?:[\w.]+/)?(?:p|reel|reels)/([\w-]{5,})", url)
    if m:
        return "instagram", m.group(1)
    return None


def parse_time(v, tz=KST):
    """'2026-12-08T18:26+09:00' · '2026-12-04 12:30:00' · '2026-12-01T09:41:05Z' · 숫자(초) → (datetime, 분까지 있나)."""
    if v is None or v == "":
        return None, False
    if isinstance(v, (int, float)) and v > 1e9:
        return datetime.fromtimestamp(v / 1000 if v > 1e12 else v, KST), True
    if not isinstance(v, str):
        return None, False
    s = v.strip().split("~")[0].replace("Z", "+00:00")
    m = re.match(r"(\d{4})년\s*(\d{1,2})월\s*(\d{1,2})일", s)
    if m:
        return datetime(int(m[1]), int(m[2]), int(m[3]), 12, tzinfo=tz), False
    m = re.match(r"(\d{4}-\d\d-\d\d)(?:[T ](\d\d:\d\d(?::\d\d)?))?(.*)$", s)
    if not m:
        return None, False
    try:
        if m[2]:
            d = datetime.fromisoformat(f"{m[1]}T{m[2]}{m[3].strip()}")
            return (d if d.tzinfo else d.replace(tzinfo=tz)), True
        return datetime.fromisoformat(m[1]).replace(hour=12, tzinfo=tz), False
    except ValueError:
        return None, False


def iso(d):
    return d.astimezone(KST).strftime("%Y-%m-%dT%H:%M+09:00")


def metric_of(plat, r):
    """(값, 종류) · 도우인 = 좋아요(없으면 재생) · IG = 재생(없으면 좋아요+댓글) · 그 밖 = 조회/재생."""
    def num(k):
        v = r.get(k)
        return v if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0 else None
    if plat == "douyin":
        if num("likes") is not None:
            return num("likes"), "likes"
        if num("plays") is not None:
            return num("plays"), "plays"
        return None, None
    v = num("views") if num("views") is not None else num("plays")
    if v is not None:
        return v, "views"
    if plat == "instagram" and num("likes") is not None:
        return num("likes") + (num("comments") or 0), "likes+comments"
    return None, None


def floor_of(metric):
    return 100 if metric == "likes" else 1000


IG_ABC = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
PUB = {}  # 다른 목록 · trends.db 에서 알게 된 올린 시각(영상 키 → ISO) · build 가 채우고 history/vph_pub.json 에 둠


def ig_time(code):
    """IG shortcode → 미디어 번호 → 올린 시각(번호 위쪽 비트 = 2011-08-24 부터 ms)."""
    n = 0
    for ch in code[:11]:
        if ch not in IG_ABC:
            return None
        n = n * 64 + IG_ABC.index(ch)
    ms = (n >> 23) + 1314220021721
    return datetime.fromtimestamp(ms / 1000, KST) if 1.4e12 < ms < 2.2e12 else None


def published_of(plat, key, r):
    if plat == "instagram" and len(key) <= 12:
        d = ig_time(key)
        if d:
            return d, True
    if plat in ("tiktok", "douyin") and key.isdigit():
        try:
            t = int(key) >> 32
            if 1.4e9 < t < 2.2e9:
                return datetime.fromtimestamp(t, KST), True
        except ValueError:
            pass
    tz = CST if plat in ("bilibili", "douyin") else KST
    for k in ("published", "published_at", "timestamp", "taken_at", "upload_date", "posted"):
        d, exact = parse_time(r.get(k), tz)
        if d and exact:
            return d, exact
    if PUB.get(f"{plat}:{key}"):
        return parse_time(PUB[f"{plat}:{key}"])
    for k in ("published", "published_at", "timestamp", "taken_at", "upload_date", "posted"):
        d, exact = parse_time(r.get(k), tz)
        if d:
            return d, exact
    return None, False


def rows_of(obj, fname):
    """파일 → [(줄 dict, 읽은 시각 문자열|None, 기간 칸 'day'|'week'|None)] · 목록 · 파일의 read_at 을 물려받음."""
    out = []
    chart = fname.startswith("ytcharts_")

    def walk(x, at, period):
        if isinstance(x, dict):
            for k in ("read_at", "site_updated_at", "fetched_at", "at"):
                v = x.get(k)
                if isinstance(v, str) and parse_time(v)[1]:
                    at = v
                    break
            if chart and x.get("period"):
                period = {"daily": "day", "weekly": "week"}.get(x["period"])
            if vid_of(x.get("url")) and ("title" in x or "views" in x or "plays" in x or "likes" in x or "card_title" in x):
                out.append((x, at, period))
            for k, v in x.items():
                if k in ("related",) and not chart:
                    walk(v, at, period)
                elif isinstance(v, (dict, list)):
                    walk(v, at, period)
        elif isinstance(x, list):
            for v in x:
                walk(v, at, period)
    walk(obj, None, None)
    return out


# ---------- 기록 ----------
def load(p, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def record(seen, obj, fname):
    """파일의 (영상, 읽은 시각, 값) 을 기록에 더함 · 차트 기간 조회수는 누적이 아니라 넣지 않음."""
    n_new = 0
    for r, at, period in rows_of(obj, fname):
        if period or fname.startswith("ytcharts_"):
            continue
        vk = vid_of(r.get("url"))
        at_d, exact = parse_time(r.get("read_at") or r.get("at") or at)
        if not (vk and at_d and exact):
            continue
        n, metric = metric_of(vk[0], r)
        if n is None or n < floor_of(metric):
            continue
        key = f"{vk[0]}:{vk[1]}"
        rec = [int(at_d.timestamp()), int(n), metric]
        lst = seen.setdefault(key, [])
        if rec not in lst:
            lst.append(rec)
            n_new += 1
    return n_new


def runs(lst):
    """같은 값이 이어진 기록은 처음 본 것만(바깥 순위 사이트는 값이 몇 시간씩 그대로 · 그 값이 처음 보인 때가 진짜 시각)."""
    out = []
    for m in sorted({x[2] for x in lst}):
        last = None
        for x in sorted((tuple(y) for y in lst if y[2] == m)):
            if last is None or x[1] != last:
                out.append(list(x))
                last = x[1]
    return sorted(out)


def prune(seen):
    cut = datetime.now(KST).timestamp() - KEEP_DAYS * 86400
    for k in list(seen):
        lst = runs([x for x in seen[k] if x[0] >= cut])
        if lst:
            seen[k] = lst[-40:]
        else:
            del seen[k]


# ---------- 계산 ----------
def bucket(age_h):
    for lim, name in BUCKETS:
        if age_h < lim:
            return name
    return BUCKETS[-1][1]


def calc(r, at, period, fname, seen, ref=None):
    """줄 하나 → 더할 칸 dict(없으면 {})."""
    vk = vid_of(r.get("url"))
    if not vk:
        return {}
    plat, key = vk
    n, metric = metric_of(plat, r)
    out = {}
    at_d, exact = parse_time(r.get("read_at") or r.get("at") or at)
    if at_d and exact:
        out["at"] = iso(at_d)
    pub, pub_exact = published_of(plat, key, r)
    if pub:
        out["published"] = iso(pub)
    if n is None or n < floor_of(metric):
        return out
    out["vph_metric"] = metric
    now_d = at_d if (at_d and exact) else (at_d or ref)
    if period:  # 유튜브 차트: 그 기간 조회수
        out["vph"] = round(n / (24 if period == "day" else 168))
        out["vph_src"] = "chart_day" if period == "day" else "chart_week"
    elif at_d and exact:
        t = at_d.timestamp()
        pts = [x for x in runs(seen.get(f"{plat}:{key}", [])) if x[2] == metric and x[0] <= t]
        if pts and pts[-1][1] != n:
            pts.append([int(t), int(n), metric])
        # 지금 값이 처음 보인 때(cur) ↔ 그 앞 값이 처음 보인 때(p) · 둘 사이 3~72시간
        cur = pts[-1] if pts else None
        prev = [x for x in pts[:-1] if MIN_GAP * 3600 <= cur[0] - x[0] <= MAX_GAP * 3600] if cur else []
        if prev:
            p = prev[-1]
            h = (cur[0] - p[0]) / 3600
            d = cur[1] - p[1]
            if d >= 0:
                out["vph"] = round(d / h)
                out["vph_hours"] = round(h, 1)
                out["vph_src"] = "diff"
                if p[1] > 0 and n / p[1] > 10:
                    out["vph_check"] = True
    if pub and now_d:
        age_h = (now_d - pub).total_seconds() / 3600
        if age_h >= (1 if pub_exact else 6):
            out["vph_avg"] = round(n / max(1.0, age_h))
            out["age_h"] = round(age_h, 1)
    return out


def tracker_vph():
    """계정 추적의 영상별 시간당 값 {플랫폼:키 → 값}. 파일이 없으면 {}."""
    d = load(TRACKER, {})
    out = {}
    for plat in ("youtube", "tiktok", "instagram"):
        for k, v in (d.get(plat) or {}).items():
            if v.get("vph") is not None and v.get("vph_at"):
                out[f"{plat}:{k}"] = v
    return out


def borrow(add, vk, tr):
    """이 목록 줄에 '지금' 값이 없으면 계정 추적이 같은 영상에서 계산한 값을 빌림(같은 종류 숫자일 때만)."""
    if "vph" in add or add.get("vph_src", "").startswith("chart") or not vk:
        return add
    t = tr.get(f"{vk[0]}:{vk[1]}")
    if not t or (add.get("vph_metric") and t.get("metric") and add["vph_metric"] != t["metric"]):
        return add
    add = dict(add)
    add["vph"] = t["vph"]
    add["vph_hours"] = t.get("vph_h")
    add["vph_src"] = "tracker"
    add.setdefault("vph_metric", t.get("metric") or "views")
    if not add.get("at"):
        add["at"] = t["vph_at"]
    return add


def age_x(plat, add, medians):
    """지금 시간당이 있으면 같은 칸의 '지금' 가운데값과(5개 이상) · 없으면 평균끼리."""
    if add.get("age_h") is None:
        return None
    cell = ((medians.get(plat) or {}).get(add.get("vph_metric")) or {}).get(bucket(add["age_h"])) or {}
    chart = str(add.get("vph_src", "")).startswith("chart")  # 차트 기간 값은 '지금'과 성질이 달라 평균끼리만
    for kind, field in ((("avg", "vph_avg"),) if chart else (("now", "vph"), ("avg", "vph_avg"))):
        m = cell.get(kind)
        if add.get(field) is not None and m and m["n"] >= 5 and m["med"]:
            return round(add[field] / m["med"], 1)
    return None


FIELDS = ("at", "published", "vph", "vph_hours", "vph_src", "vph_check", "vph_avg", "age_h", "age_x", "vph_metric")


def apply(r, add, medians, keep_at=True):
    for k in FIELDS:
        if k == "at" and r.get("at") and keep_at:
            continue
        if k == "published" and r.get("published"):
            continue
        r.pop(k, None) if k not in ("at", "published") else None
        if k in add:
            r[k] = add[k]
    x = age_x(vid_of(r.get("url"))[0], add, medians)
    if x is not None:
        r["age_x"] = x


def annotate(obj, fname, seen=None, medians=None):
    """올리기 단계(market_upload.stage)에서 부름: 기록에 더하고 칸을 닮. 바뀐 obj 를 돌려줌."""
    if not fname.startswith(INPLACE) or SKIP_RE.search(fname):
        return obj
    own = seen is None
    if own:
        seen = load(SEEN, {})
        medians = load(MED, {}).get("medians", {})
        PUB.update(load(PUBF, {}))
    record(seen, obj, fname)
    ref = file_ref(fname, obj)
    for r, at, period in rows_of(obj, fname):
        apply(r, calc(r, at, period, fname, seen, ref), medians)
    if own:
        prune(seen)
        SEEN.write_text(json.dumps(seen, separators=(",", ":")), encoding="utf-8")
    return obj


def file_ref(fname, obj=None):
    """읽은 시각(분까지)이 없는 줄의 기준 시각 = 파일 날짜(월 파일은 updated) 정오 · 매번 같은 값이 나오게."""
    m = re.search(r"(\d{4}-\d\d-\d\d)", fname)
    if not m and isinstance(obj, dict):
        m = re.match(r"(\d{4}-\d\d-\d\d)", str(obj.get("updated") or ""))
    return datetime.fromisoformat(m[1]).replace(hour=12, tzinfo=KST) if m else None


def market_files():
    cut = (datetime.now(KST) - timedelta(days=KEEP_DAYS)).strftime("%Y-%m-%d")
    out = []
    for f in sorted(MARKET.glob("*.json")):
        if not f.name.startswith(SCAN) or SKIP_RE.search(f.name):
            continue
        m = re.search(r"(\d{4}-\d\d-\d\d)", f.name)
        if m and m[1] < cut:
            continue
        out.append(f)
    return out


def from_db(seen):
    """대시보드 trends.db 의 YouTube 줄(읽은 시각 fetched · 조회수 · 올린 시각)을 기록 · 올린 시각에 씀(읽기만)."""
    import sqlite3
    db = REPO / "data" / "trends.db"
    if not db.exists():
        return 0
    cut = (datetime.now(KST) - timedelta(days=KEEP_DAYS)).strftime("%Y-%m-%d")
    n = 0
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        for ext_id, extra in con.execute("select external_id, extra from items where platform='youtube' and kind in ('video','shorts','week') and date >= ?", (cut,)):
            try:
                x = json.loads(extra or "{}")
            except ValueError:
                continue
            if not re.fullmatch(r"[\w-]{11}", ext_id or ""):
                continue
            key = f"youtube:{ext_id}"
            pd, pe = parse_time(x.get("published"))
            if pd and pe:
                PUB.setdefault(key, iso(pd))
            fd, fe = parse_time(x.get("fetched"))
            v = x.get("views")
            if fd and fe and isinstance(v, int) and v >= 1000:
                rec = [int(fd.timestamp()), v, "views"]
                lst = seen.setdefault(key, [])
                if rec not in lst:
                    lst.append(rec)
                    n += 1
    finally:
        con.close()
    return n


def backfill(seen, log=log):
    """git 에 남은 data/market 지난 판들을 한 번 훑어 기록을 채움(처음 · --backfill)."""
    revs = subprocess.run(["git", "-C", str(REPO), "log", "--format=%H", "--", "data/market/"],
                          capture_output=True, text=True).stdout.split()
    n = 0
    for h in revs:
        files = subprocess.run(["git", "-C", str(REPO), "show", "--name-only", "--format=", h, "--", "data/market/"],
                               capture_output=True, text=True).stdout.split()
        for p in files:
            name = p.rsplit("/", 1)[-1]
            if not name.endswith(".json") or not name.startswith(SCAN) or SKIP_RE.search(name):
                continue
            body = subprocess.run(["git", "-C", str(REPO), "show", f"{h}:{p}"], capture_output=True, text=True).stdout
            try:
                n += record(seen, json.loads(body), name)
            except ValueError:
                continue
    log(f"되짚기: 판 {len(revs)}개에서 새 기록 {n}개")


def build(repo=REPO, log=log, do_backfill=False):
    """모든 영상 파일 → 기록 갱신 → 나이 칸 가운데값 → 맥 파일에 칸 · vph.json. 바뀐 상대 경로 목록을 돌려줌."""
    seen = load(SEEN, {})
    if do_backfill or not seen:
        backfill(seen, log=log)
    files = market_files()
    objs = {}
    for f in files:
        try:
            objs[f] = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        record(seen, objs[f], f.name)
    n_db = from_db(seen)
    for f, obj in objs.items():  # 한 목록에서 안 올린 시각을 다른 목록 · 파일에서 빌려 옴
        for r, _at, _p in rows_of(obj, f.name):
            vk = vid_of(r.get("url"))
            if vk:
                d, ex = published_of(vk[0], vk[1], r)
                if d and ex:
                    PUB.setdefault(f"{vk[0]}:{vk[1]}", iso(d))
    PUBF.write_text(json.dumps(PUB, separators=(",", ":")), encoding="utf-8")
    prune(seen)
    log(f"trends.db YouTube 기록 {n_db} · 올린 시각 아는 영상 {len(PUB)}")
    # 1) 칸 계산(가운데값 전)
    best = {}  # 영상 키 → 가장 최근 줄 계산
    calcs = []
    tr = tracker_vph()
    for f, obj in objs.items():
        ref = file_ref(f.name, obj)
        for r, at, period in rows_of(obj, f.name):
            vk = vid_of(r.get("url"))
            add = borrow(calc(r, at, period, f.name, seen, ref), vk, tr)
            calcs.append((f, r, add))
            if not vk or ("vph" not in add and "vph_avg" not in add):
                continue
            k = f"{vk[0]}:{vk[1]}"
            t = add.get("at") or (iso(ref) if ref else "")
            old = best.get(k)
            score = (("vph" in add and add.get("vph_src") == "diff"), "vph" in add, t or "")
            if not old or score > old[0]:
                best[k] = (score, add, f.name)
    # 2) 가운데값
    groups = {}
    for k, (_, add, _f) in best.items():
        if add.get("vph_src", "").startswith("chart"):
            continue  # 차트 기간 값은 인기 곡뿐이라 가운데값을 끌어올림 → 빼고 셈
        if add.get("age_h") is None:
            continue
        g = (k.split(":")[0], add["vph_metric"], bucket(add["age_h"]))
        if add.get("vph") is not None:
            groups.setdefault(g + ("now",), []).append(add["vph"])
        if add.get("vph_avg") is not None:
            groups.setdefault(g + ("avg",), []).append(add["vph_avg"])
    medians = {}
    for (plat, metric, b, kind), xs in groups.items():
        medians.setdefault(plat, {}).setdefault(metric, {}).setdefault(b, {})[kind] = {"med": statistics.median(xs), "n": len(xs)}
    # 3) 칸 달기(맥 파일만) · vph.json
    changed = []
    for f, r, add in calcs:
        if f.name.startswith(INPLACE):
            apply(r, add, medians)
    for f, obj in objs.items():
        if not f.name.startswith(INPLACE):
            continue
        body = json.dumps(obj, ensure_ascii=False, indent=1) + "\n"
        if f.read_text(encoding="utf-8") != body:
            f.write_text(body, encoding="utf-8")
            changed.append(f"data/market/{f.name}")
    items, stats = {}, {}
    for k, (_, add, fname) in sorted(best.items()):
        it = {x: add[x] for x in FIELDS if x in add}
        x = age_x(k.split(":")[0], add, medians)
        if x is not None:
            it["age_x"] = x
        it["file"] = fname
        items[k] = it
    for f, r, add in calcs:  # 목록별 vph 붙은 줄 비율
        lst = list_name(f.name)
        s = stats.setdefault(lst, {"rows": 0, "vph": 0, "vph_avg_only": 0, "none": 0})
        s["rows"] += 1
        if "vph" in add:
            s["vph"] += 1
        elif "vph_avg" in add:
            s["vph_avg_only"] += 1
        else:
            s["none"] += 1
    for s in stats.values():
        s["vph_pct"] = round(100 * s["vph"] / s["rows"]) if s["rows"] else 0
        s["any_pct"] = round(100 * (s["vph"] + s["vph_avg_only"]) / s["rows"]) if s["rows"] else 0
    out = {"version": 1, "updated": iso(datetime.now(KST)),
           "rule": "design_공통기준.md 뜨는 속도 v2 · vph = 전 기록과 차이(3~72시간) · vph_avg = 누적 ÷ 올린 뒤 시간 · age_x = 같은 플랫폼 · 값 종류 · 나이 칸 가운데값 대비",
           "medians": medians, "lists": stats, "items": items}
    vp = MARKET / "vph.json"
    old = load(vp, {})
    if {k: v for k, v in old.items() if k != "updated"} != {k: v for k, v in out.items() if k != "updated"}:
        vp.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
        changed.append("data/market/vph.json")
    SEEN.write_text(json.dumps(seen, separators=(",", ":")), encoding="utf-8")
    MED.write_text(json.dumps({"updated": out["updated"], "medians": medians}, ensure_ascii=False), encoding="utf-8")
    log(f"시간당: 영상 {len(items)} · 기록 {len(seen)} · 바뀐 파일 {len(changed)}")
    return changed, stats


def list_name(fname):
    return re.sub(r"_\d{4}-\d\d(-\d\d)?\.json$", "", fname)


if __name__ == "__main__":
    ch, st = build(do_backfill="--backfill" in sys.argv)
    for k, s in sorted(st.items()):
        print(f"{k:38s} 줄 {s['rows']:5d} · vph {s['vph_pct']:3d}% · 평균까지 {s['any_pct']:3d}%")
    print(ch)
