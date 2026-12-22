"""수집한 채널 데이터를 읽어 화면용 report.json 을 만든다 (API 호출 없음 · 규칙 기반 통계).

- 평소의 N배: 조회수를 '올린 지 며칠 됐는지'로 보정한 뒤, 같은 형식(쇼츠 / 짧은 영상 / 롱폼) 영상의 중앙값과 비교
    형식: 쇼츠 = 3분 이하 + 세로(YouTube /shorts/ 주소와 일치 확인) · 짧은 영상 = 1분 이하인데 가로(티저 등 · 쇼츠 아님) · 롱폼 = 나머지
    보정: 대부분의 조회수는 처음 몇 주에 쌓이므로, 90일까지는 log(1+일수)/log(91) 만큼 쌓였다고 보고 나눔
- 잘 된 까닭: 잘 된 영상 vs 나머지 영상의 차이(형식 · 길이 · 제목 · 요일·시간 · 태그)
- 트렌드 겹침: 루트 data/trends.db (대시보드 데이터 · 읽기만) 의 YouTube 인기 태그 · 인기 영상 목록
- 추천: trends.db 인기 영상 중 채널 태그·제목과 겹치는 것 → 부족하면 collect.py 가 search.list 결과를 캐시에 넣어 둠
"""
import json
import math
import re
import sqlite3
import statistics
import urllib.parse

import china
import discover
import speed
import instagram
import sources
import tiktok
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
TRENDS_DB = ROOT / "data" / "trends.db"
RULES = ROOT / "rules"
KST = timezone(timedelta(hours=9))
WD = "월화수목금토일"
HIT_MULT = 2.0
# 대시보드 밈 후보와 같은 '챌린지·밈 단어' 규칙 (static/v2.html 의 SIGNAL)
SIGNAL = re.compile(r"challenge|챌린지|チャレンジ|dance|댄스|ダンス|meme|밈|ミーム|pov|core$|trend|remix|리믹스", re.I)
STOP = set("""the and for with you your from this that are was not but all out new now how what why who official video
music mv m/v feat ft shorts short full ver version live clip teaser trailer episode ep part vs 1080p 4k hd lyrics
youtube tiktok channel 영상 공식 뮤직비디오 can will just get got make made does did has have had his her him she they them
their our its it's i'm im you're we're don't can't won't any every one two three first last best most more than then into
over under after before about when where which while there here very really much many some only also still even ever
never again back off down day days time times year years way world people man men guy guys girl girls thing things
vs try tried trying see watch watching look looking going gonna want wanna need know think say said tell like love
ever got gets win wins won lose lost $1 subscriber subscribers""".split())


def norm(s):  # 대시보드 v2 의 norm 과 같게: 소문자 · 띄어쓰기와 기호 # _ - : ' ’ . 빼기
    return re.sub(r"[\s#_\-:'’.]", "", (s or "").lower())


def tokens(title):
    out = set()
    for w in re.findall(r"[\w가-힣ぁ-んァ-ン一-龥']+", (title or "").lower()):
        w = w.strip("'")
        if w in STOP or w.isdigit():
            continue
        if re.fullmatch(r"[a-z0-9']+", w) and len(w) < 3:
            continue
        if len(w) < 2:
            continue
        out.add(w)
    return out


def hashtags(text):
    return {norm(h) for h in re.findall(r"#([\w가-힣ぁ-んァ-ン一-龥]+)", text or "")}


def _load(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def generic_set():
    g = _load(RULES / "generic_tags.json", {}).get("tags", [])
    f = _load(RULES / "filters.json", {}).get("exact", [])
    return {norm(x) for x in [*g, *f]}


def parse_time(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def days_between(a, b):
    return (datetime.fromisoformat(b) - datetime.fromisoformat(a)).days


# ------------------------------------------------------------------ 트렌드(대시보드 DB · 읽기만)
def trend_context(conn_tracker=None):
    if not TRENDS_DB.exists():
        return None
    t = sqlite3.connect(TRENDS_DB.as_uri() + "?mode=ro", uri=True)
    try:
        dates = [r[0] for r in t.execute(
            "SELECT DISTINCT date FROM items WHERE platform='youtube' AND kind='keyword' ORDER BY date DESC LIMIT 2")]
        if not dates:
            return None
        d = dates[0]
        p = dates[1] if len(dates) > 1 else None
        fresh = bool(p) and days_between(p, d) <= 3
        generic = generic_set()
        prev = defaultdict(dict)
        if p:
            for region, rank, title in t.execute(
                    "SELECT region, rank, title FROM items WHERE platform='youtube' AND kind='keyword' AND date=?", (p,)):
                prev[region][norm(title)] = rank
        tags = {}
        for region, rank, title, extra in t.execute(
                "SELECT region, rank, title, extra FROM items WHERE platform='youtube' AND kind='keyword' AND date=? ORDER BY rank", (d,)):
            k = norm(title)
            if not k or k in generic or len(k) < 2:
                continue
            ex = json.loads(extra or "{}")
            e = tags.setdefault(k, {"tag": title, "where": [], "meme": False, "new": False, "views": 0})
            e["where"].append({"region": region, "rank": rank})
            e["views"] = max(e["views"], ex.get("views") or 0)
            is_new = fresh and region in prev and k not in prev[region] and rank <= len(prev[region])
            e["new"] = e["new"] or is_new
            e["meme"] = e["meme"] or bool(SIGNAL.search(title)) or is_new
        vids = {}
        vd = t.execute("SELECT MAX(date) FROM items WHERE platform='youtube' AND kind IN ('video','sound')").fetchone()[0]
        for kind, region, rank, ext, title, url, extra in t.execute(
                """SELECT kind, region, rank, external_id, title, url, extra FROM items
                   WHERE platform='youtube' AND kind IN ('video','sound') AND date=? ORDER BY rank""", (vd,)):
            ex = json.loads(extra or "{}")
            v = vids.setdefault(ext, {"id": ext, "title": title, "url": url or f"https://www.youtube.com/watch?v={ext}",
                                      "channel": ex.get("channel"), "views": ex.get("views"), "published": ex.get("published"),
                                      "thumb": ex.get("thumb"), "where": []})
            v["where"].append({"region": region, "rank": rank, "kind": kind})
        # 채널 영상이 인기 목록에 오른 적이 있는지 (전체 기록)
        history = defaultdict(list)
        for date, kind, region, rank, ext in t.execute(
                "SELECT date, kind, region, rank, external_id FROM items WHERE platform='youtube' AND kind IN ('video','sound')"):
            history[ext].append({"date": date, "kind": kind, "region": region, "rank": rank})
        return {"date": d, "prev_date": p, "fresh": fresh, "tags": tags, "videos": vids, "video_date": vd, "history": history}
    finally:
        t.close()


# ------------------------------------------------------------------ 영상 점수
AGE_CAP = 90  # 90일이 지나면 조회수가 거의 다 쌓였다고 봄


def age_factor(age_days):
    return min(1.0, math.log1p(max(age_days, 0.04)) / math.log1p(AGE_CAP))


CLIP_MAX = 60  # 이 길이(초) 이하인데 쇼츠가 아니면 '짧은 영상'
FMT_NAME = {"short": "쇼츠", "clip": "짧은 영상", "long": "롱폼"}


def vfmt(v):
    if v["is_short"]:
        return "short"
    return "clip" if 0 < (v["duration"] or 0) <= CLIP_MAX else "long"


def score_videos(rows, now):
    vids = []
    for r in rows:
        pub = parse_time(r["published"])
        age = (now - pub).total_seconds() / 86400
        views = r["views"] or 0
        vids.append({**r, "age_days": round(age, 1), "adj": views / age_factor(age), "young": age < 1})
    for v in vids:
        v["fmt"] = vfmt(v)
    groups = {}
    for fmt in FMT_NAME:
        mine = [v for v in vids if v["fmt"] == fmt]
        if not mine:
            continue
        grp = [v for v in mine if not v["young"]]
        pool = grp if len(grp) >= 5 else [v for v in vids if not v["young"]] or vids
        b = baseline([v["adj"] for v in pool])
        spike_ids = {id(v) for v in pool if v["adj"] > b["fence"]}
        counts = Counter()
        for v in mine:
            v["mult"] = round(v["adj"] / b["median"], 2) if b["median"] else None
            v["basis"] = FMT_NAME[fmt] if len(grp) >= 5 else "전체"
            v["basis_n"] = b["n_used"]
            v["basis_med"] = round(b["median"])
            v["range"] = [round(b["q1"]), round(b["q3"])]
            if v["young"]:
                v["band"] = None
                continue
            v["spike"] = id(v) in spike_ids
            v["band"] = "위" if v["adj"] > b["q3"] else "아래" if v["adj"] < b["q1"] else "안"
            counts[v["band"]] += 1
        groups[fmt] = {"name": FMT_NAME[fmt], "own_group": len(grp) >= 5, "n": len(pool), "n_used": b["n_used"],
                       "spikes": b["n"] - b["n_used"], "median": round(b["median"]), "q1": round(b["q1"]), "q3": round(b["q3"]),
                       "counts": {"안": counts["안"], "위": counts["위"], "아래": counts["아래"]}, "n_videos": len(grp)}
    return vids, groups


SPIKE_K = 1.5      # Q3 + 1.5×(Q3−Q1) 보다 크면 '급상승' → 기준값 계산에서 뺌 (흔히 쓰는 튜키 기준)
SPIKE_MAX = 0.1    # 그래도 표본의 10% 넘게는 빼지 않음(가장 큰 것부터)


def baseline(vals):
    """기준값 = 급상승을 뺀 중앙값 + 일반 범위(25%~75%).
    kabo 처럼 '한 번의 대박이 나머지를 실패처럼 보이게 하지 않도록'."""
    vals = [max(x, 1) for x in vals]
    if not vals:
        return {"median": 0, "q1": 0, "q3": 0, "fence": float("inf"), "n": 0, "n_used": 0}
    fence = float("inf")
    if len(vals) >= 8:
        q1, _, q3 = statistics.quantiles(vals, n=4, method="inclusive")
        fence = q3 + SPIKE_K * (q3 - q1)
        over = sorted((x for x in vals if x > fence), reverse=True)
        cap = max(1, int(len(vals) * SPIKE_MAX))
        if len(over) > cap:  # 너무 많이 빠지지 않게: 큰 것부터 cap 개만
            fence = over[cap - 1] - 0.5
    used = [x for x in vals if x <= fence] or vals
    if len(used) >= 4:
        q1, med, q3 = statistics.quantiles(used, n=4, method="inclusive")
    else:
        med = statistics.median(used)
        q1, q3 = min(used), max(used)
    return {"median": med, "q1": q1, "q3": q3, "fence": fence, "n": len(vals), "n_used": len(used)}


HIT_SHARE = 0.2  # '잘 된 영상' = 조회수 상위 20%(최소 3개) — 사용자 지시 2026-12-07: 배수가 아니라 높은 조회수 기준


# ------------------------------------------------------------------ 채널 분류(2026-12-07 · 구독 채널 237개 · 최근 영상 제목 · 태그로)
CAT_RULES = [  # 앞에 있을수록 먼저(로블록스 → 마인크래프트 → 애니)
    ("roblox", re.compile(r"roblox|rblx|로블록스|ロブロックス|\bobby\b|brookhaven|99 ?nights?|forsaken|grow a garden|steal a brainrot|blox ?fruits?|\bdoors\b|bedwars|adopt me", re.I)),
    ("minecraft", re.compile(r"minecraft|마인크래프트|마크 |マイクラ|creeper|herobrine|enderman|\bmc\b", re.I)),
    ("animation", re.compile(r"anim|cartoon|\btoons?\b|애니|애니메이션|アニメ|animação|animación|short film|2d|3d|blender|comic|만화", re.I)),
]
CAT_SHARE = 0.2   # 최근 영상의 20% 이상에 그 낱말이 있으면 그 분류
CAT_LABEL = {"roblox": "로블록스", "minecraft": "마인크래프트", "animation": "애니", "other": "기타", "ref": "레퍼런스(장르 밖)"}


REF_CHANNELS = Path(__file__).resolve().parent.parent / "youtube_monthly" / "ref_channels.json"  # 월별 세션이 만든 분류(읽기만)


def ref_types():
    """월별 인기 영상 세션의 237곳 분류(최근 영상 50개 기준) → {채널 id 또는 @handle 소문자: type}. 두 탭이 같은 분류를 쓰게(2026-12-07)."""
    try:
        d = json.loads(REF_CHANNELS.read_text(encoding="utf-8"))
    except Exception:
        return {}
    out = {}
    for x in d.get("channels") or []:
        t = x.get("type")
        if t not in ("roblox", "minecraft", "animation", "other"):
            continue
        if x.get("id"):
            out[x["id"]] = t
        if x.get("handle"):
            out[x["handle"].lower()] = t
    return out


def _monthly(conn, chans):
    """이번 달 TOP(monthly.py · 날마다 기록만 · 호출 0)"""
    try:
        import monthly
        return monthly.build(conn, chans)
    except Exception as e:
        return {"months": [], "data": {}, "first": {}, "rule": f"못 만들었어요: {str(e)[:80]}"}


def _wide(conn):
    """'이번 달 TOP' 전체(해시태그에서 모음 · wide.py · 호출 0)"""
    try:
        import wide
        return wide.build(conn)
    except Exception as e:
        return {"data": {}, "status": {}, "months": [], "rule": f"못 만들었어요: {str(e)[:80]}"}


def _buzz(conn):
    """팔로잉 해시태그 '우리 분야 유행'(buzz.py · 호출 0) + TikTok 숫자 의심 · 공식 확인 요약"""
    try:
        import buzz
        b = buzz.build(conn)
    except Exception as e:
        b = {"items": [], "rule": f"못 만들었어요: {str(e)[:80]}"}
    try:
        b["tt_check"] = tiktok.check_summary(conn) if _has(conn, "tt_suspect") else None
    except Exception:
        b["tt_check"] = None
    return b


def _ig_ref_payload(conn):
    try:
        import ig_ref
        on = {r[0].lower() for r in conn.execute("SELECT handle FROM ig_accounts WHERE active=1")} if _has(conn, "ig_accounts") else set()
        return ig_ref.payload(conn, on)
    except Exception as e:
        return {"items": [], "note": f"후보를 못 만들었어요: {str(e)[:80]}"}


def channel_cat(title, rows):
    """채널 분류: 최근 영상(최대 50개) 제목 · 태그에서 낱말이 나온 비율. 영상이 없으면 채널 이름만 봄."""
    texts = [f"{r.get('title') or ''} {' '.join(r.get('tags') or [])}" for r in rows[:50]]
    for key, rx in CAT_RULES:
        if texts:
            if sum(1 for t in texts if rx.search(t)) >= max(1, CAT_SHARE * len(texts)):
                return key
        elif rx.search(title or ""):
            return key
    if rows and CAT_RULES[2][1].search(title or ""):  # 영상 제목엔 없어도 채널 이름이 애니면 애니
        return "animation"
    return "other"


def _has(conn, table):
    return bool(conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone())


def pick_hits(vids):
    """잘 된 영상 고르기: 단순 조회수가 높은 순(올린 지 하루 안 된 영상은 뺌). 평소의 N배(mult)는 참고로만 남김."""
    ok = [v for v in vids if not v["young"] and v.get("views") is not None]
    k = max(3 if len(ok) >= 6 else 1, round(len(ok) * HIT_SHARE)) if ok else 0
    hits = sorted(ok, key=lambda v: -(v["views"] or 0))[:k]
    note = None
    ids = {v["id"] for v in hits}
    rest = [v for v in ok if v["id"] not in ids]
    return hits, rest, note


# ------------------------------------------------------------------ 잘 된 까닭(규칙 기반)
EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿]")


def feats(v):
    t = v["title"] or ""
    pub = parse_time(v["published"]).astimezone(KST)
    return {
        "short": bool(v["is_short"]),
        "clip": vfmt(v) == "clip",
        "long": vfmt(v) == "long",
        "num": bool(re.search(r"\d", t)),
        "q": "?" in t or "？" in t,
        "bracket": bool(re.search(r"[\[\]【】()（）]", t)),
        "emoji": bool(EMOJI.search(t)),
        "caps": bool(re.search(r"\b[A-Z]{3,}\b", t)),
        "hashtag": "#" in t,
        "tlen": len(t),
        "dur": v["duration"] or 0,
        "ntags": len(v["tags"]),
        "wd": pub.weekday(),
        "hr": pub.hour // 3,
    }


BIN = [("short", "쇼츠"), ("clip", "짧은 영상(1분 이하 · 쇼츠 아님)"), ("num", "제목에 숫자"), ("q", "제목에 물음표"), ("bracket", "제목에 괄호"),
       ("emoji", "제목에 이모지"), ("caps", "제목에 대문자 단어"), ("hashtag", "제목에 해시태그")]


def pct(n, d):
    return round(100 * n / d) if d else 0


def fmt_dur(s):
    if not s:
        return "-"
    return f"{s // 60}분 {s % 60:02d}초" if s >= 60 else f"{s}초"


EVID_MIN = 10  # 표본이 이보다 적으면 화면에 '근거 부족'(회색)


def F(text, n):
    return {"text": text, "n": n, "thin": n < EVID_MIN}


def evid(period, n, basis, source_label, source_url=None):
    """모든 결론 아래 붙이는 근거 줄: 기간 · n · 기준 · 출처"""
    return {"period": period, "n": n, "basis": basis, "source": source_label, "url": source_url, "thin": n < EVID_MIN}


def title_opener(t):
    t = (t or "").strip()
    w = t.split()[0].lower() if t.split() else ""
    if re.match(r"^[\[【(（「\"“'‘]", t):
        return "괄호 · 따옴표로 시작"
    if re.match(r"^[$#]?\d", t):
        return "숫자로 시작"
    if w in {"i", "i'm", "i’m", "my", "we", "we're", "me"} or re.match(r"^(내가|나는|저는|제가|우리)", t):
        return "1인칭으로 시작(I · 내가)"
    if t.endswith("?") or w in {"what", "how", "why", "can", "who", "would", "is", "are", "do"} or re.match(r"^(왜|어떻게|누가|뭐|무엇)", t):
        return "질문형"
    if re.match(r"^[A-Z0-9&]{2,}\b", t):
        return "대문자 이름으로 시작"
    return "그 밖"


HOOK_RULES = [
    ("말 없이 시작(음악 · 효과음)", lambda t: not re.sub(r"\[[^\]]*\]|>>|♪", "", t).strip()),
    ("질문으로 시작", lambda t: "?" in t or bool(re.match(r"^(what|how|why|can|who|would|do|did|is|are|왜|어떻게|누가|뭐|なんで|どう)", t, re.I))),
    ("숫자 · 돈", lambda t: bool(re.search(r"\d|\$|달러|만원|원\b|円", t))),
    ("보는 사람 부르기(you · 여러분)", lambda t: bool(re.search(r"\byou\b|\byour\b|여러분|너는|너희|あなた|みんな", t, re.I))),
    ("1인칭 선언(I · 저는)", lambda t: bool(re.match(r"^(i\b|i'm|i’m|we\b|my\b|저는|나는|제가|내가|僕|私)", t, re.I))),
    ("도전 · 내기 · 마지막", lambda t: bool(re.search(r"challenge|챌린지|last to|win|bet|이기면|살아남|survive", t, re.I))),
]


def hook_patterns(entries):
    texts = [e for e in entries if e["kind"] != "error"]
    out = []
    for label, rule in HOOK_RULES:
        n = sum(1 for e in texts if rule((e["text"] or "").strip()))
        if n:
            out.append({"label": label, "count": n, "n": len(texts)})
    out.sort(key=lambda x: -x["count"])
    return out


def reasons(hits, rest, trend_hits):
    if len(hits) < 2 or len(rest) < 3:
        return {"findings": [F("비교할 영상이 아직 적어서 까닭을 정리하지 못했어요.", len(hits))], "table": [], "n_hit": len(hits), "n_rest": len(rest)}
    fh, fr = [feats(v) for v in hits], [feats(v) for v in rest]
    bp = boilerplate(hits + rest)
    findings, table = [], []
    for key, label in BIN:
        a, b = sum(f[key] for f in fh), sum(f[key] for f in fr)
        pa, pb = pct(a, len(fh)), pct(b, len(fr))
        diff = abs(pa - pb) >= 25
        table.append({"label": f"{label} 비율", "hit": f"{pa}%", "rest": f"{pb}%", "diff": diff})
        if diff:
            more = "더 높아요" if pa > pb else "더 낮아요"
            findings.append(F(f"잘 된 영상은 {label} 비율이 {more}: {pa}%({a}/{len(fh)}) · 나머지 {pb}%.", len(fh)))

    def med(fs, k, cond=lambda f: True):
        xs = [f[k] for f in fs if cond(f)]
        return statistics.median(xs) if xs else None

    long_ = lambda f: f["long"]  # noqa: E731  (롱폼 길이는 진짜 롱폼만: 쇼츠 · 짧은 영상 제외)
    for key, label, fmt, cond in [("dur", "롱폼 길이(중앙값 · 1분 넘는 가로 영상만)", fmt_dur, long_), ("tlen", "제목 길이(중앙값)", lambda x: f"{round(x)}자", lambda f: True),
                                  ("ntags", "태그 개수(중앙값)", lambda x: f"{round(x)}개", lambda f: True)]:
        a, b = med(fh, key, cond), med(fr, key, cond)
        if a is None or b is None:
            continue
        diff = b > 0 and (a / b >= 1.3 or a / b <= 0.77) and sum(cond(f) for f in fh) >= 2 and sum(cond(f) for f in fr) >= 2
        table.append({"label": label, "hit": fmt(int(a)), "rest": fmt(int(b)), "diff": diff})
        if diff:
            findings.append(F(f"잘 된 영상의 {label.split('(')[0].strip()}가 {'더 길어요' if a > b else '더 짧아요'}: {fmt(int(a))} · 나머지 {fmt(int(b))}.",
                              sum(cond(f) for f in fh)))
    for key, label, name in [("wd", "주로 올린 요일", lambda x: WD[x] + "요일"), ("hr", "주로 올린 시간(한국)", lambda x: f"{x * 3}~{x * 3 + 3}시")]:
        ca, cb = Counter(f[key] for f in fh), Counter(f[key] for f in fr)
        top, n = ca.most_common(1)[0]
        sa, sb = pct(n, len(fh)), pct(cb.get(top, 0), len(fr))
        rest_top = cb.most_common(1)[0][0]
        diff = sa >= 40 and sa - sb >= 15 and n >= 2
        table.append({"label": label, "hit": f"{name(top)} {sa}%", "rest": f"{name(rest_top)} {pct(cb[rest_top], len(fr))}%", "diff": diff})
        if diff:
            findings.append(F(f"잘 된 영상은 {name(top)}에 올린 것이 많아요: {sa}% · 나머지 영상은 {sb}%.", len(fh)))
    # 태그 · 제목 단어: 잘 된 쪽에 2개 이상 있고, 비율이 나머지의 2배 이상
    for src, label in [("tags", "태그"), ("words", "제목 단어")]:
        def bag(v):
            return {norm(t) for t in v["tags"]} - bp if src == "tags" else tokens(v["title"])
        show = {}
        for v in hits + rest:
            for t in (v["tags"] if src == "tags" else tokens(v["title"])):
                show.setdefault(norm(t) if src == "tags" else t, t)
        ch, cr = Counter(), Counter()
        for v in hits:
            ch.update(bag(v))
        for v in rest:
            cr.update(bag(v))
        good = [(k, ch[k]) for k in ch if ch[k] >= 2 and pct(ch[k], len(hits)) >= 2 * max(pct(cr[k], len(rest)), 10)]
        good.sort(key=lambda x: -x[1])
        if good:
            names = ", ".join(f"'{show.get(k, k)}'({n}/{len(hits)})" for k, n in good[:4])
            findings.append(F(f"잘 된 쪽에 자주 나오는 {label}: {names}.", len(hits)))
    oh, orr = Counter(title_opener(v["title"]) for v in hits), Counter(title_opener(v["title"]) for v in rest)
    top, n = oh.most_common(1)[0]
    sa, sb = pct(n, len(hits)), pct(orr.get(top, 0), len(rest))
    table.append({"label": "제목 첫머리(잘 된 쪽에 가장 많은 것)", "hit": f"{top} {sa}%", "rest": f"{sb}%", "diff": sa - sb >= 25 and n >= 2})
    if sa - sb >= 25 and n >= 2 and top != "그 밖":
        findings.append(F(f"잘 된 영상은 제목이 '{top}'인 경우가 많아요: {sa}%({n}/{len(hits)}) · 나머지 {sb}%.", len(hits)))
    if trend_hits:
        findings.append(F(f"잘 된 영상 중 {len(trend_hits)}개가 YouTube 인기 영상 목록(대시보드)에 오른 적이 있어요 — 알고리즘이 넓게 밀어준 흔적이에요.", len(hits)))
    if not findings:
        findings.append(F("잘 된 영상과 나머지 사이에 형식 · 제목 · 올린 시간의 뚜렷한 차이는 없었어요. 주제(내용) 차이일 가능성이 커요.", len(hits) + len(rest)))
    return {"findings": findings, "table": table, "n_hit": len(hits), "n_rest": len(rest),
            "caveat": "영상 수가 적어서 우연일 수 있어요. 날마다 쌓이면 더 믿을 만해져요." if len(hits) < 5 else None}


# ------------------------------------------------------------------ 시리즈 · 고정 주인공
SPLIT = re.compile(r"\s+[-–—]\s+|\s*[|｜]\s*|\s*//\s*")
EP = re.compile(r"^\s*[\[【(]?\s*(?:ep\.?|episode|part|#|제)?\s*(\d{1,3})\s*(?:화|편)?\s*[\]】)]?\s*", re.I)
NAME_TAG = re.compile(r"^(?:[A-Z][a-z]{1,11}|[A-Z]{2,6}|[가-힣]{2,4})$")
COMMON_LOWER = set("""story origin fan dark ate son daughter brother sister friend friends family forest nights night house home
school game games real life world animal hospital minecraft roblox animation cartoon short movie update new final finale
part episode trailer edit fight combo full sad funny best""".split())  # 이름처럼 보여도 주제어라 '반복 이름'에서 뺌
COMMON_CAP = set("""The A An I In On Of To And Or But My Your His Her Our Their This That These Those When Why How What Who
Where Is Are Was Be It Its Me We You He She They Not No Yes Day Night Life Love Mom Dad Baby Girl Boy Man Best New Old All
Every Only Just Can Will Roblox ROBLOX Animation ANIMATION Shorts POV Pov vs VS Vs Part Episode Full Story Funny Sad""".split())


def _clean_label(x):
    x = EMOJI.sub("", x)
    x = re.sub(r"[()（）\[\]【】#!?.…]+", " ", x)
    return " ".join(x.split()).strip().upper()


def series_groups(vids):
    """제목의 꼬리표(' - 99 NIGHT IN THE FOREST | ROBLOX ANIMATION')와 반복 인물 이름으로 묶는다.
    거의 모든 영상에 붙는 꼬리표(채널 공통)는 시리즈가 아니라서 뺀다."""
    n = len(vids)
    labels = {}
    for v in vids:
        parts = SPLIT.split(v["title"] or "")
        tail = parts[1:]
        m = re.search(r"\(([^()]{3,40})\)\s*$", parts[0])  # '(Roblox Animation)' 같은 끝 괄호
        if m:
            tail.append(m.group(1))
        for b in re.findall(r"[\[【]([^\]】]{3,40})[\]】]", v["title"] or ""):  # '[Animal Hospital]' 같은 대괄호(숫자만 있는 회차 표시는 빼고)
            if not re.fullmatch(r"[\s\d#.ep화편-]+", b, re.I):
                tail.append(b)
        labels[v["id"]] = {_clean_label(t) for t in tail if 2 <= len(_clean_label(t)) <= 40}
        v["episode"] = bool(EP.match(v["title"] or ""))
    cnt = Counter(l for ls in labels.values() for l in ls)
    common = {l for l, c in cnt.items() if c >= 0.6 * n}
    groups = defaultdict(set)
    for v in vids:
        key = " · ".join(sorted(labels[v["id"]] - common))
        if key:
            groups[("시리즈", key)].add(v["id"])
    # 반복 인물: 제목에 대문자로 나오는 이름 · 이름처럼 생긴 태그 (3개 이상 · 60% 미만)
    who = defaultdict(set)
    tag_words = Counter(t.lower() for v in vids for t in v["tags"])
    for v in vids:
        body = re.sub(r"^\S+\s*", "", v["title"] or "")  # 첫 단어는 문장 시작이라 뺌
        words = set(re.findall(r"\b([A-Z][a-z]{2,11})\b", body))
        # 대문자만 쓴 단어(BACON · OWL)는 태그에도 있을 때만 이름으로 봄(제목을 통째로 대문자로 쓰는 채널의 잡음 방지)
        words |= {w for w in re.findall(r"\b([A-Z]{2,8})\b", body) if tag_words.get(w.lower(), 0) >= 2}
        words |= {t for t in v["tags"] if NAME_TAG.match(t)}
        for w in words:
            if w not in COMMON_CAP and w.lower() not in STOP and w.lower() not in COMMON_LOWER:
                who[w].add(v["id"])
    label_words = {w for k in groups for w in k[1].split()}
    for w, ids in who.items():
        if 3 <= len(ids) < 0.6 * n and w.upper() not in label_words:
            groups[("반복 이름", w)] |= ids
    # 같은 영상 묶음이면 하나로 합침(예: 'Glee · PP · Nvee · Lila' 는 늘 함께 나옴)
    merged = {}
    for (kind, name), ids in groups.items():
        if len(ids) < 3:
            continue
        key = (kind, frozenset(ids))
        merged.setdefault(key, []).append(name)
    out = []
    for (kind, ids), names in merged.items():
        out.append({"kind": kind, "name": " · ".join(sorted(names)[:4]), "ids": ids})
    return out, sorted(common)


def series_stats(vids, groups):
    by = {v["id"]: v for v in vids}
    rows = []
    for g in groups:
        mine = [by[i] for i in g["ids"] if by[i].get("mult") is not None and not by[i]["young"]]
        rest = [v for v in vids if v["id"] not in g["ids"] and v.get("mult") is not None and not v["young"]]
        if len(mine) < 3 or len(rest) < 3:
            continue
        a, b = statistics.median(v["mult"] for v in mine), statistics.median(v["mult"] for v in rest)
        rows.append({"kind": g["kind"], "name": g["name"], "n": len(mine), "median_mult": round(a, 2), "rest_mult": round(b, 2),
                     "ratio": round(a / b, 2) if b else None, "hits": sum(1 for v in mine if v.get("is_hit")),
                     "median_views": round(statistics.median(v["views"] or 0 for v in mine)),
                     "episodes": sum(v.get("episode", False) for v in mine),
                     "best": max(mine, key=lambda v: v.get("views") or 0)["title"], "thin": len(mine) < EVID_MIN})
    rows.sort(key=lambda r: -(r["ratio"] or 0))
    return rows


SHORT_LEN = [(0, 20, "20초 미만"), (20, 40, "20~40초"), (40, 181, "40초 이상")]


def length_buckets(vids):
    out = []
    for lo, hi, label in SHORT_LEN:
        xs = [v["mult"] for v in vids if v["fmt"] == "short" and not v["young"] and v.get("mult") and lo <= (v["duration"] or 0) < hi]
        if xs:
            out.append({"label": label, "n": len(xs), "median_mult": round(statistics.median(xs), 2)})
    return out


def diagnose(vids, series, buckets, hooks_cmp, reasons_rs, focus):
    """진단: 숫자 되풀이 대신 'A 가 B 보다 몇 배' 처럼 구체적 비교만 · 차이가 큰 순 · 항목마다 n"""
    items = []
    for r in series:
        if r["ratio"] and r["ratio"] >= 1.3:
            items.append((r["ratio"], F(f"{r['kind']} '{r['name']}' 영상 {r['n']}개는 중앙값이 평소의 {r['median_mult']}배예요. 나머지 영상({r['rest_mult']}배)보다 {r['ratio']}배 잘 돼요. 가장 잘 된 것: '{r['best'][:40]}'.", r["n"])))
        elif r["ratio"] and r["ratio"] <= 0.7:
            items.append((1 / r["ratio"], F(f"{r['kind']} '{r['name']}' 영상 {r['n']}개는 평소의 {r['median_mult']}배로, 나머지({r['rest_mult']}배)보다 약해요.", r["n"])))
    ok = [b for b in buckets if b["n"] >= 3]
    if len(ok) >= 2:
        hi, lo = max(ok, key=lambda b: b["median_mult"]), min(ok, key=lambda b: b["median_mult"])
        if lo["median_mult"] and hi["median_mult"] / lo["median_mult"] >= 1.3:
            items.append((hi["median_mult"] / lo["median_mult"], F(f"쇼츠 길이 {hi['label']}({hi['n']}개)가 평소의 {hi['median_mult']}배로, {lo['label']}({lo['n']}개 · {lo['median_mult']}배)보다 잘 돼요.", min(hi["n"], lo["n"]))))
    if hooks_cmp:
        items.append((hooks_cmp[0], F(hooks_cmp[1], hooks_cmp[2])))
    for t in reasons_rs.get("table", []):
        if t.get("diff") and t["label"].startswith("제목 첫머리"):
            items.append((1.2, F(f"잘 된 {focus}는 제목이 '{t['hit'].rsplit(' ', 1)[0]}'인 경우가 {t['hit'].rsplit(' ', 1)[1]}로, 나머지({t['rest']})보다 많아요.", reasons_rs.get("n_hit", 0))))
    items.sort(key=lambda x: (x[1]["thin"], -x[0]))  # 근거가 충분한 비교를 먼저
    return [x[1] for x in items[:5]]


# ------------------------------------------------------------------ 채널별 보고서
def cadence(vids, now):
    pubs = sorted(parse_time(v["published"]) for v in vids)
    last30 = [p for p in pubs if (now - p).days < 30]
    s30 = sum(1 for v in vids if (now - parse_time(v["published"])).days < 30 and v["is_short"])
    gaps = [(b - a).total_seconds() / 86400 for a, b in zip(pubs, pubs[1:])]
    kst = [p.astimezone(KST) for p in pubs]
    wd = Counter(p.weekday() for p in kst).most_common(1)
    hr = Counter(p.hour for p in kst).most_common(1)
    return {"last30": len(last30), "last30_shorts": s30, "per_week": round(len(last30) / 30 * 7, 1),
            "median_gap_days": round(statistics.median(gaps), 1) if gaps else None,
            "top_weekday": WD[wd[0][0]] + "요일" if wd else None, "top_hour": f"{hr[0][0]}시" if hr else None,
            "last_upload": pubs[-1].isoformat() if pubs else None, "span": len(vids)}


def boilerplate(vids):
    """거의 모든 영상에 붙는 채널 이름 태그(예: 'HYBE', '하이브')는 주제가 아니라서 뺀다."""
    if len(vids) < 5:
        return set()
    c = Counter()
    for v in vids:
        c.update({norm(t) for t in v["tags"]})
    return {k for k, n in c.items() if n >= 0.6 * len(vids)}


def search_query(hits, vids):
    """검색 추천용 검색어: 최근(60일 안) 가장 잘 된 영상 제목에서 해시태그 · 괄호 · 흔한 말을 뺀 앞부분"""
    pool = [v for v in hits if v["age_days"] <= 60] or hits or sorted(vids, key=lambda v: -(v.get("views") or 0))[:1]
    if not pool:
        return None, None
    top = max(pool, key=lambda v: v.get("views") or 0)
    t = re.sub(r"#\S+", " ", top["title"] or "")
    t = re.sub(r"\b(official|mv|m/v|music video|teaser|trailer|shorts?|lyrics?|performance|ver\.?|feat\.?|ft\.?)\b", " ", t, flags=re.I)
    t = re.sub(r"[|“”\"'’‘()\[\]【】]", " ", t)
    words = [w for w in t.split() if w not in "-–—x&"][:6]
    q = " ".join(words).strip()
    return (q or None), top["title"]


def channel_profile(vids, hits, channel_title):
    """채널의 주제 묶음: 태그 · 제목 해시태그 · 제목 단어 (잘 된 영상은 가중치 2)"""
    own = tokens(channel_title) | {norm(channel_title)}
    bp = boilerplate(vids)  # 거의 모든 영상에 붙는 태그: 주제가 넓어서 가중치를 2로 고정
    own |= bp
    hit_ids = {v["id"] for v in hits}
    w, show = Counter(), {}
    for v in vids:
        k = 2 if v["id"] in hit_ids else 1
        keys = {norm(t): t for t in v["tags"]}
        keys.update({h: h for h in hashtags(v["title"])})
        for nk, disp in keys.items():
            if nk and nk not in own:
                w[nk] += k
                show.setdefault(nk, disp)
        for t in tokens(v["title"]):
            if t not in own:
                w["w:" + t] += 0.5 * k
                show.setdefault("w:" + t, t)
    for v in vids:
        for t in v["tags"]:
            if norm(t) in bp and norm(t) not in w:
                w[norm(t)] = 2
                show[norm(t)] = t
    return w, show, bp


def overlap(vids, hits, trends, profile):
    if not trends:
        return {"tags": [], "in_lists": []}
    w, show, _ = profile
    hit_ids = {v["id"] for v in hits}
    out = []
    for k, e in trends["tags"].items():
        mine = [v for v in vids if k in {norm(t) for t in v["tags"]} or k in hashtags(v["title"])
                or (len(k) >= 4 and k in norm(v["title"]))]
        if not mine:
            continue
        out.append({"tag": e["tag"], "where": sorted(e["where"], key=lambda x: x["rank"])[:4], "meme": e["meme"], "new": e["new"],
                    "n_videos": len(mine), "n_hits": sum(v["id"] in hit_ids for v in mine),
                    "best_rank": min(x["rank"] for x in e["where"])})
    out.sort(key=lambda x: (-x["n_hits"], x["best_rank"], -x["n_videos"]))
    in_lists = []
    for v in vids:
        h = trends["history"].get(v["id"])
        if h:
            best = min(h, key=lambda x: x["rank"])
            in_lists.append({"id": v["id"], "title": v["title"], "days": len({x["date"] for x in h}),
                             "best": best, "regions": sorted({x["region"] for x in h})})
    return {"tags": out[:15], "in_lists": in_lists}


def recommend(trends, profile, channel_id, own_ids):
    if not trends:
        return []
    w, show, _ = profile
    out = []
    for vid, v in trends["videos"].items():
        if vid in own_ids or v.get("channel_id") == channel_id:
            continue
        keys = {norm(t) for t in v.get("tags", [])} | hashtags(v["title"])
        why, score = [], 0.0
        for k in keys:
            if k in w and len(k) >= 2:
                score += min(w[k], 6)
                why.append(show.get(k, k))
        for t in tokens(v["title"]):
            if "w:" + t in w:
                score += min(w["w:" + t], 3) * 0.5
                why.append(t)
        if score < 2 or not why:
            continue
        out.append({"id": vid, "title": v["title"], "url": v["url"], "channel": v.get("channel"), "views": v.get("views"),
                    "thumb": v.get("thumb"), "published": v.get("published"), "score": round(score, 1),
                    "why": list(dict.fromkeys(why))[:4], "source": "trend",
                    "where": sorted(v["where"], key=lambda x: x["rank"])[:3]})
    out.sort(key=lambda x: -x["score"])
    return out[:6]


def top_keywords(profile, n=2):
    w, show, bp = profile
    cands = [(k, s) for k, s in w.most_common(40) if not k.startswith("w:") and len(k) >= 3 and k not in bp]
    if len(cands) < n:
        cands += [(k, s) for k, s in w.most_common(40) if k.startswith("w:") and (k, s) not in cands]
    return [show.get(k, k) for k, _ in cands[:n]]


def channel_rows(conn, cid, limit=50):
    rows = conn.execute("""SELECT v.video_id, v.title, v.published, v.duration_s, v.is_short, v.tags, v.thumb,
            d.views, d.likes, d.comments, d.date
        FROM videos v JOIN video_daily d ON d.video_id = v.video_id
        WHERE v.channel_id=? AND d.date = (SELECT MAX(date) FROM video_daily WHERE video_id = v.video_id)
          AND v.live = 0
        ORDER BY v.published DESC LIMIT ?""", (cid, limit)).fetchall()
    out = []
    for r in rows:
        snaps = conn.execute("SELECT date, at, views FROM video_daily WHERE video_id=? AND views IS NOT NULL ORDER BY date",
                             (r[0],)).fetchall()
        gain = None
        prev = [x for x in snaps if x[0] < r[10]]
        if prev and r[7] is not None:
            dd = max(1, days_between(prev[-1][0], r[10]))
            gain = round((r[7] - prev[-1][2]) / dd)
        out.append({"id": r[0], "title": r[1], "published": r[2], "duration": r[3], "is_short": bool(r[4]),
                    "tags": json.loads(r[5] or "[]"), "thumb": r[6], "views": r[7], "likes": r[8], "comments": r[9],
                    "gain_per_day": gain, "url": f"https://www.youtube.com/{'shorts/' if r[4] else 'watch?v='}{r[0]}",
                    "_snaps": [(x[1] or x[0] + "T12:00:00+09:00", x[2]) for x in snaps]})
    return out


# ------------------------------------------------------------------ 같은 나이 비교 (1 · 3 · 7일째 조회수)
AGES = (1, 3, 7)
AGE_TOL = {1: 0.5, 3: 1.0, 7: 1.5}  # 그 나이 ± 이만큼 안에 잰 기록이 있으면 씀
BRACKET_MAX = 3.0                    # 앞뒤 기록 사이가 이 일수 안이면 둘 사이를 이어서(선형) 추정


def views_at(v, k):
    pub = parse_time(v["published"])
    pts = sorted(((datetime.fromisoformat(at) - pub).total_seconds() / 86400, views) for at, views in v["_snaps"])
    before = [p for p in pts if p[0] <= k]
    after = [p for p in pts if p[0] >= k]
    if before and after:
        (a, va), (b, vb) = before[-1], after[0]
        if b == a:
            return va
        if b - a <= BRACKET_MAX:
            return round(va + (vb - va) * (k - a) / (b - a))
    near = min(pts, key=lambda p: abs(p[0] - k), default=None)
    if near and abs(near[0] - k) <= AGE_TOL[k]:
        return near[1]
    return None


def same_age(vids):
    by = {k: defaultdict(list) for k in AGES}
    for v in vids:
        v["age_views"] = {}
        for k in AGES:
            x = views_at(v, k)
            if x is not None:
                v["age_views"][k] = x
                by[k][v["fmt"]].append(x)
    summary = {}
    for k in AGES:
        summary[k] = {"n": sum(len(x) for x in by[k].values()),
                      "by_fmt": {f: {"n": len(xs), "median": round(statistics.median(xs))} for f, xs in by[k].items() if xs}}
    for v in vids:
        v["age_mult"] = {}
        for k, x in v["age_views"].items():
            g = summary[k]["by_fmt"].get(v["fmt"])
            if g and g["n"] >= 3 and g["median"]:
                v["age_mult"][k] = round(x / g["median"], 2)
    return summary


def fmt_num(n):  # 한국식 줄임(근거 문장용)
    if n is None:
        return "-"
    if n >= 1e8:
        return f"{n / 1e8:.1f}".rstrip("0").rstrip(".") + "억"
    if n >= 1e4:
        return f"{round(n / 1e4):,}만"
    return f"{n:,}"


def dmd(date):  # '2026-12-07' → '12/7'
    _, m, d = date[:10].split("-")
    return f"{int(m)}/{int(d)}"


def md(iso):
    d = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(KST)
    return f"{d.month}/{d.day}"


REC_N, REC_PER_CH, REC_PERS = 30, 4, 6  # 12/16: 한 채널 4개까지 · 개인 릴스 고정 자리(REC_PERS)는 이 순위에서 안 씀
REC_MIN_STAR = 2  # 12/16 사용자 승인: ★2 이상만 · 30개가 안 되면 그만큼만
REC_LOG = True     # 12/16: 조회수 · 시간당 몫을 백분위 대신 로그 크기로(억 단위가 묻히지 않게)


def _rank_vals(r, now):
    """순위 재료: _v 조회수(IG 좋아요+댓글 · 도우인 좋아요는 ×20 환산) · _vph 시간당(조회수 ÷ max(올린 뒤 시간, 6)) · _age 올린 지 일수 · _sim 닮은 정도 0~1"""
    v = r.get("total") or r.get("gain") or 0
    if r.get("metric") not in (None, "views") or r.get("platform") == "douyin":
        v *= 20
    try:
        d = datetime.fromisoformat(str(r.get("published")).replace("Z", "+00:00").replace("+0000", "+00:00"))
        d = d if d.tzinfo else d.replace(tzinfo=timezone.utc)
        h = max((now - d).total_seconds() / 3600, 0)
    except (TypeError, ValueError):
        h = None
    r["_v"] = v
    r["_vph"] = v / max(h, 6) if h is not None else None
    if r.get("total") is None:
        r["total"] = r.get("gain")
    if h is not None and r.get("total"):  # 대시보드 '시간당 조회' 정렬용(원래 단위 · 12/16 · 모든 줄 같은 뜻 = 누적 ÷ 올린 뒤 시간(최소 6))
        r["per_hour"] = round(r["total"] / max(h, 6))
    r["_age"] = h / 24 if h is not None else None
    r["_sim"] = 0.6 * min(r.get("stars") or 0, 3) / 3 + 0.4 * min(r.get("like_us_lv") or 0, 3) / 3


def _pctile(vals):
    """값마다 그 목록 안 백분위(0~1 · 같은 값은 같은 몫 · 값 없음은 0)"""
    import bisect
    xs = sorted(x for x in vals if x is not None)
    n = len(xs)
    out = []
    for x in vals:
        if x is None or n <= 1:
            out.append(0.0 if x is None else 1.0)
            continue
        lo, hi = bisect.bisect_left(xs, x), bisect.bisect_right(xs, x)
        out.append((lo + (hi - lo - 1) / 2) / (n - 1))
    return out


def _rank_score(rows, use_log=None):
    """점수 = 50 × (조회수 몫 + 시간당 몫)/2 + 30 × (1 − 올린 지 일수/30) + 20 × 닮은 정도 → 큰 순으로 정렬
    몫 = 로그 크기(REC_LOG · 12/16) 또는 백분위"""
    lg = REC_LOG if use_log is None else use_log
    pv, ph = (_logpart([r["_v"] for r in rows]), _logpart([r["_vph"] for r in rows])) if lg else (_pctile([r["_v"] for r in rows]), _pctile([r["_vph"] for r in rows]))
    for r, a, b in zip(rows, pv, ph):
        rec = r["_rec"] if r.get("_rec") is not None else (max(0.0, 1 - r["_age"] / 30) if r["_age"] is not None else 0.0)  # _rec = 기간 안 최근성(recs_periods)
        r["_sc"] = 50 * (a + b) / 2 + 30 * rec + 20 * r["_sim"]
        r["score"] = round(r["_sc"], 1)
    rows.sort(key=lambda r: -r["_sc"])


RANK_MODE = {}


def _rank_best(rows, tag=""):
    """12/16 총괄 '나아질 때만': 로그 크기 · 백분위 둘 다 매겨 보고, 채널 4개 상한 뒤 위 10개 조회수 중앙이 큰 쪽을 씀(같으면 로그)"""
    import statistics
    def top_med():
        per, got = {}, []
        for r in rows:
            k = r.get("channel_id") or r.get("channel")
            if per.get(k, 0) >= REC_PER_CH:
                continue
            per[k] = per.get(k, 0) + 1
            got.append(r["_v"] or 0)
            if len(got) >= 10:
                break
        return statistics.median(got) if got else 0
    _rank_score(rows, use_log=False)
    m_pct = top_med()
    _rank_score(rows, use_log=True)
    m_log = top_med()
    if m_pct > m_log:
        _rank_score(rows, use_log=False)
    if tag:
        RANK_MODE[tag] = "log" if m_log >= m_pct else "pctile"


_LAST_CAND = {}
PERIOD_MONTHS = 6       # 기간 키: 지난 달부터 6달(예: 2026-11 … 2026-06)
ALL_SINCE = "2024-01-01"


def _pdt(x):
    try:
        d = datetime.fromisoformat(str(x).replace("Z", "+00:00").replace("+0000", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def _gain24(conn, plat, ids, now):
    """최근 24시간 늘어난 수(vph_obs · 마지막 기록과 20~48시간 전 기록 차이를 24시간으로 맞춤) → {id: (값, 추정?)}"""
    out = {}
    ids = list(ids)
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        obs = {}
        for vid, at, v, lk, cm in conn.execute(f"SELECT video_id, at, views, likes, comments FROM vph_obs WHERE platform=? AND video_id IN ({','.join('?' * len(part))}) ORDER BY at",
                                               (plat, *part)):
            val = v if v is not None else ((lk or 0) + (cm or 0)) * 20 if plat == "instagram" else None
            t = _pdt(at)
            if val is not None and t:
                obs.setdefault(vid, []).append((t, val))
        for vid, pts in obs.items():
            t1, v1 = pts[-1]
            for t0, v0 in reversed(pts[:-1]):
                h = (t1 - t0).total_seconds() / 3600
                if h >= 20:
                    if h <= 48 and v1 >= v0:
                        out[vid] = (round((v1 - v0) * 24 / h), False)
                    break
    return out


def _ig_rows(conn, sc, lu, own_ids, ads, since):
    """Instagram 추적 계정 게시물(ig_media · 마지막 숫자) + 해시태그 게시물(ig_tag_media · 릴스만) → ★2↑ 줄(recs 와 같은 칸) · 호출 0"""
    import taste as _t
    import thumbs as _th
    p = "instagram"
    out = []
    lastd = {mid: (v, l, cm) for mid, v, l, cm in conn.execute(
        "SELECT d.media_id, d.views, d.likes, d.comments FROM ig_media_daily d JOIN (SELECT media_id, MAX(date) m FROM ig_media_daily GROUP BY media_id) x ON x.media_id=d.media_id AND x.m=d.date")}
    src2 = [(mid, h, cap, pubd, typ, url, th, tf, lastd.get(mid), "tracked") for mid, h, cap, pubd, typ, url, th, tf in conn.execute(
        "SELECT media_id, handle, caption, published, media_type, url, thumb, thumb_file FROM ig_media WHERE published>=?", (since,))]
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name='ig_tag_media'").fetchone():
        src2 += [(mid, None, cap, pubd, typ, url, th, tf, (None, lk, cm), "wide") for mid, cap, typ, url, pubd, th, tf, lk, cm in conn.execute(
            "SELECT media_id, caption, media_type, url, published, thumb, thumb_file, likes_max, comments_max FROM ig_tag_media WHERE published>=?", (since,))
            if typ == "VIDEO" or "/reel/" in (url or "")]
    seen = set()
    for mid, h, cap, pubd, typ, url, th, tf, nums, src in src2:
        mid = str(mid)
        if mid in seen or (p, mid) in ads or not nums:
            continue
        seen.add(mid)
        h = str(h or "").lstrip("@").lower()
        if h and ("ig:" + h in own_ids or h in _t.OWN_IG):
            continue
        v, lk, cm = nums
        metric, tot = ("views", v) if v is not None else ("likes_comments", (lk or 0) + (cm or 0))
        if not tot:
            continue
        try:
            tv, st, hit = sc.score(p, cap or "", None, h or None, None)
        except Exception:  # noqa: BLE001
            continue
        if (st or 0) < REC_MIN_STAR:
            continue
        tl = tf if tf and _th.path_of(tf) and _th.path_of(tf).is_file() else None
        r = {"id": mid, "title": (cap or "").strip().splitlines()[0][:120] if (cap or "").strip() else "(글 없음)",
             "url": url if (url or "").startswith("https://") else None, "thumb": th if (th or "").startswith("https://") else None, "thumb_local": tl,
             "published": pubd, "gain": tot, "total": tot, "metric": metric, "in_month": True, "vertical": typ in ("VIDEO", "REELS"),
             "channel": ("@" + h) if h else "", "channel_id": ("ig:" + h) if h else "ig:#" + mid, "own": False, "taste": tv, "stars": st,
             "taste_hit": hit or [], "duration": None, "platform": p, "src": src}
        lu(r, p, cap or "", False, None)
        out.append(r)
    return out


def _recs_periods(out, chans, conn, sc, lu):
    """③ 기간별 목록(12/16 · 사용자 요청 '우리 취향 영상에도 기간'): recs_periods[플랫폼][키] = recs 와 같은 줄(최대 30)
    키 = today(7일 안 · 최근 24시간 증가) · week(7일 안에 올린 것) · month(= recs 그대로) · all(2024 이후 전부) · YYYY-MM(그 달에 올린 것 · 지난 6달)
    점수 · 문턱은 recs 와 같음(★2↑ · 한 채널 4개 · 광고 · 우리 팀 제외) · 최근성 30점은 그 기간 안에서 · 맥 자료만(API 0)"""
    import json as _json
    import adflag
    import taste as _t
    import vph as _vph
    now = datetime.now(timezone.utc)
    kst = timezone(timedelta(hours=9))
    ym = now.astimezone(kst).strftime("%Y-%m")
    y, m = map(int, ym.split("-"))
    months = []
    for _ in range(PERIOD_MONTHS):
        m -= 1
        if not m:
            y, m = y - 1, 12
        months.append(f"{y}-{m:02d}")
    try:
        ads = adflag.applied(conn)
    except Exception:  # noqa: BLE001
        ads = set()
    own_ids = {str(c["id"]).lower() for c in chans if c.get("own")} | {"tt:" + h for h in _t.OWN_TT} | {"ig:" + h for h in _t.OWN_IG}
    try:
        allv = _vph.compute(conn)
    except Exception:  # noqa: BLE001
        allv = {}
    since = _pdt(ALL_SINCE + "T00:00:00+09:00")
    res = {}
    M = (out.get("monthly") or {}).get("data") or {}
    for p in ("youtube", "tiktok", "instagram"):
        pool = {}

        def add(r):
            vid = str(r.get("id") or "")
            if not vid or r.get("own") or (p, vid) in ads or str(r.get("channel_id") or "").lower() in own_ids:
                return
            d = _pdt(r.get("published"))
            if not d or d < since:
                return
            old = pool.get(vid)
            if old:
                old["total"] = max(old.get("total") or 0, r.get("total") or 0) or old.get("total")
                return
            r["_d"] = d
            pool[vid] = r
        for r in _LAST_CAND.get(p, []):
            add(dict(r))
        for mo, rows in (M.get(p) or {}).items():
            for r in rows or []:
                if not r.get("stale"):
                    add({**r, "platform": p, "src": "tracked"})
        q = """SELECT video_id, channel_id, channel, title, url, thumb, thumb_local, published, duration_s, COALESCE(views, views_ext), likes, comments, tags, anime_game
               FROM at_videos WHERE platform=? AND own=0 AND published>=?"""
        for vid, cid, ch, title, url, thumb, tl, pubd, dur, views, likes, cm, tags, ag in conn.execute(q, (p, ALL_SINCE)):
            vid = str(vid)
            if vid in pool or (p, vid) in ads or not cid:
                continue
            key = cid if p == "youtube" else ("tt:@" + str(cid).lstrip("@").lower() if p == "tiktok" else "ig:" + str(cid).lower())
            if key.lower() in own_ids:
                continue
            metric, tot = ("views", views) if views is not None else ("likes_comments", (likes or 0) + (cm or 0))
            if not tot:
                continue
            try:
                tg = _json.loads(tags) if tags else None
            except ValueError:
                tg = None
            au = cid if p == "youtube" else ("@" + str(cid).lstrip("@").lower() if p == "tiktok" else str(cid).lower())
            try:
                tv, st, hit = sc.score(p, title or "", tg, au, dur, genre=ag)
            except Exception:  # noqa: BLE001
                continue
            if (st or 0) < REC_MIN_STAR:
                continue
            r = {"id": vid, "title": title or "", "url": url if (url or "").startswith("https://") else None,
                 "thumb": thumb if (thumb or "").startswith("https://") else None, "thumb_local": tl, "published": pubd, "gain": tot, "total": tot,
                 "metric": metric, "vertical": True if p != "youtube" else (bool(dur) and dur <= 180), "channel": ch or "", "channel_id": key, "own": False,
                 "taste": tv, "stars": st, "taste_hit": hit or [], "duration": dur, "platform": p, "src": "alltime"}
            lu(r, p, title or "", False, tg)
            add(r)
        if p == "instagram":  # 12/16: 추적 계정 게시물(ig_media · 모든 달) + 해시태그 게시물(ig_tag_media) — 이번 달 TOP 은 일별 기록이 있는 달만이라 지난 달이 비었음
            for r in _ig_rows(conn, sc, lu, own_ids, ads, ALL_SINCE):
                if r["id"] not in pool:
                    add(r)
        rows_all = [r for r in pool.values() if (r.get("stars") or 0) >= REC_MIN_STAR]
        gains = _gain24(conn, p, [r["id"] for r in rows_all if (now - r["_d"]).days < 7], now)
        per_key = {"month": list((out.get("recs") or {}).get(p) or [])}
        wins = [("today", now - timedelta(days=7), now), ("week", now - timedelta(days=7), now), ("month", now - timedelta(days=30), now), ("all", since, now)]
        by_views, by_vph = {}, {}
        for mo in months:
            yy, mm = map(int, mo.split("-"))
            a = datetime(yy, mm, 1, tzinfo=kst)
            b = datetime(yy + (mm == 12), mm % 12 + 1, 1, tzinfo=kst)
            wins.append((mo, a, b))
        for k, a, b in wins:
            rows = []
            for r0 in rows_all:
                if not (a <= r0["_d"] < b):
                    continue
                r = dict(r0)
                _rank_vals(r, now)
                span = (b - a).total_seconds()
                r["_rec"] = max(0.0, min(1.0, (r0["_d"] - a).total_seconds() / span)) if k not in ("today", "week") else max(0.0, 1 - (r["_age"] or 0) / 7)
                if k == "today":
                    g = gains.get(r["id"])
                    age_h = (r["_age"] or 0) * 24
                    if age_h < 24:
                        g24, est = (r["_v"], False)
                    elif g:
                        g24, est = g
                    else:
                        v = (allv.get(p) or {}).get(r["id"]) or {}
                        rate = v.get("vph") or (r["_vph"] or 0)
                        g24, est = (round(rate * 24) if rate else None), True
                    if not g24:
                        continue
                    r["gain_24h"], r["gain_est"] = g24, est
                    r["_v"] = g24
                    r["_vph"] = ((allv.get(p) or {}).get(r["id"]) or {}).get("vph") or r["_vph"]
                rows.append(r)
            by_views[k], by_vph[k] = _top_by(rows, "total"), _top_by(rows, "per_hour")
            if k == "month":  # month 순위 = recs(그대로) · 여기서는 누적 · 시간당 목록만
                continue
            if k in ("today", "week"):
                _rank_best(rows, f"{p}.{k}")
            else:
                _closed_score(rows)
            pick, per = [], {}
            for r in rows:
                kk = r.get("channel_id") or r.get("channel")
                if per.get(kk, 0) >= REC_PER_CH:
                    continue
                per[kk] = per.get(kk, 0) + 1
                pick.append(r)
                if len(pick) >= REC_N:
                    break
            for i, r in enumerate(pick):
                r["why"] = _rank_why(r)
            per_key[k] = [{**{k2: v for k2, v in r.items() if not k2.startswith("_") and k2 not in ("tags", "learned")}, "rank": i + 1} for i, r in enumerate(pick)]
        res[p] = {k: per_key.get(k, []) for k in ["today", "week", "month", "all"] + months}
        chk = {}  # 12/16 자기 점검: 후보 안 조회수 위 10개(한 채널 4개 상한 적용) 중 순위 목록에 든 수
        for k in ["all"] + months[:1]:
            per, top = {}, []
            for r in by_views.get(k) or []:
                kk = r.get("channel_id") or r.get("channel")
                if per.get(kk, 0) >= REC_PER_CH:
                    continue
                per[kk] = per.get(kk, 0) + 1
                top.append(r["id"])
                if len(top) >= 10:
                    break
            ids = {r["id"] for r in per_key.get(k) or []}
            chk[k] = sum(1 for i in top if i in ids)
            if top and chk[k] < min(10, len(top)):
                import sys
                print(f"[{datetime.now(KST).strftime('%Y-%m-%d %H:%M:%S')}] ⚠ ③ 기간 목록 점검: {p} {k} 후보 조회수 위 10개 중 {chk[k]}개만 순위에 듦", file=sys.stderr)
        res.setdefault("_check", {})[p] = chk
        res.setdefault("_views", {})[p] = by_views
        res.setdefault("_vph", {})[p] = by_vph
    # 빌리 · 도우인: 읽은 채널 영상(값이 있는 키만)
    cn = []
    for c in chans:
        if c.get("platform") not in ("bilibili", "douyin") or c.get("own"):
            continue
        for v in c.get("videos") or []:
            d = _pdt(v.get("published"))
            n = v.get("views") or v.get("likes")
            if not d or not n:
                continue
            cn.append({"id": v.get("id"), "title": v.get("title") or "", "ko_title": v.get("ko_title"), "url": v.get("url"), "thumb": v.get("thumb"),
                       "thumb_local": v.get("thumb_local"), "published": v.get("published"), "views": v.get("views") if c["platform"] == "bilibili" else None,
                       "likes": v.get("likes") if c["platform"] == "douyin" else None, "gain": n, "total": n, "metric": v.get("metric") or "views",
                       "channel": c.get("title") or c.get("handle"), "channel_id": c.get("id"), "own": False, "platform": c["platform"],
                       "taste": v.get("taste"), "stars": v.get("stars"), "taste_hit": v.get("taste_hit") or [], "like_us": v.get("like_us"),
                       "like_us_lv": v.get("like_us_lv"), "like_us_why": v.get("like_us_why") or [], "_d": d})
    china = {}
    cwins = [("week", now - timedelta(days=7), now), ("month", now - timedelta(days=30), now), ("all", since, now)]
    for mo in months:
        yy, mm = map(int, mo.split("-"))
        cwins.append((mo, datetime(yy, mm, 1, tzinfo=kst), datetime(yy + (mm == 12), mm % 12 + 1, 1, tzinfo=kst)))
    for k, a, b in cwins:
        rows = []
        for r0 in cn:
            if a <= r0["_d"] < b:
                r = dict(r0)
                _rank_vals(r, now)
                r["_rec"] = max(0.0, min(1.0, (r0["_d"] - a).total_seconds() / (b - a).total_seconds())) if k != "month" else None
                rows.append(r)
        if not rows:
            continue
        res.setdefault("_views", {}).setdefault("china", {})[k] = _top_by(rows, "total")
        res.setdefault("_vph", {}).setdefault("china", {})[k] = _top_by(rows, "per_hour")
        if k in ("week", "month"):
            _rank_best(rows, f"china.{k}")
        else:
            _closed_score(rows)
        pick, per = [], {}
        for r in rows:
            if per.get(r["channel_id"], 0) >= REC_PER_CH:
                continue
            per[r["channel_id"]] = per.get(r["channel_id"], 0) + 1
            r["why"] = _rank_why(r)
            pick.append(r)
            if len(pick) >= REC_N:
                break
        china[k] = [{**{k2: v for k2, v in r.items() if not k2.startswith("_")}, "rank": i + 1} for i, r in enumerate(pick)]
    if china:
        res["china"] = china
    res["keys"] = ["today", "week", "month", "all"] + months
    res["rule"] = ("recs 와 같은 점수(★2↑ · 조회수 · 시간당 백분위 50 + 기간 안 최근성 30 + 닮음 20 · 한 채널 4개 · 광고 · 우리 팀 제외) · "
                   "today = 7일 안 · 최근 24시간 늘어난 수(기록이 없으면 시간당 × 24 추정) · week = 7일 안에 올린 것 · month = recs · all = 2024 이후 모은 것 전부 · "
                   "YYYY-MM = 그 달에 올린 것 · all · YYYY-MM(닫힌 기간)은 80 × 조회수 로그 크기(100만 = 0 · 그 기간 최대 = 1) + 20 × 닮은 정도(최근성 · 시간당 안 씀 · 12/16) · 모자라면 그만큼만 · 맥 자료만(API 0)")
    return res


def _yt_vertical_fill(out, conn):
    """12/16 사용자 지시 '같은 쇼츠는 다 같은 규격으로': YouTube 줄의 vertical 이 비면 맥 자료로 채움(API 0)
    순서 = videos 표(shorts 주소 확인 · is_short) → 주소가 /shorts/ → 길이 3분 이하 → 제목 #shorts → 못 정함(None) · 반환 (채움, 못 정함)"""
    known = {vid: (su if su is not None else sh) for vid, sh, su in conn.execute("SELECT video_id, is_short, shorts_url FROM videos")}
    dur = dict(conn.execute("SELECT video_id, duration_s FROM at_videos WHERE platform='youtube' AND duration_s IS NOT NULL"))
    rows = []
    for k in ("recs",):
        rows += list((out.get(k) or {}).get("youtube") or [])
    for v in ((out.get("recs_periods") or {}).get("youtube") or {}).values():
        rows += v if isinstance(v, list) else []
    for v in (((out.get("monthly") or {}).get("data") or {}).get("youtube") or {}).values():
        rows += v if isinstance(v, list) else []
    filled = left = 0
    for r in rows:
        if r.get("vertical") is not None:
            continue
        vid, u = str(r.get("id") or ""), str(r.get("url") or "")
        d = r.get("duration") if r.get("duration") is not None else dur.get(vid)
        if known.get(vid) is not None:
            val = bool(known[vid])
        elif "/shorts/" in u:
            val = True
        elif d:
            val = d <= 180
        elif "#shorts" in str(r.get("title") or "").lower():
            val = True
        else:
            left += 1
            continue
        r["vertical"] = val
        filled += 1
    return filled, left


def _logpart(vals, floor=None):
    """조회수 크기를 로그로 0~1(12/16 · 백분위는 3천만과 1.7억을 거의 같게 만들어서 바꿈)
    floor(기본 = 100만 · 최대가 1천만 미만이면 최대의 1/1000) 아래는 0 · 최대는 1"""
    import math
    xs = [x for x in vals if x]
    if not xs:
        return [0.0 for _ in vals]
    hi = math.log10(max(xs))
    lo = floor if floor is not None else (6.0 if hi >= 7 else hi - 3)
    span = max(hi - lo, 1e-9)
    return [max(0.0, min(1.0, (math.log10(x) - lo) / span)) if x else 0.0 for x in vals]


def _top_by(rows, key, n=REC_N if "REC_N" in globals() else 30):
    """후보 전체에서 key(total · per_hour) 큰 순 n개 · 채널 상한 없음(12/16 · '누적 조회' · '시간당 조회' 버튼용)"""
    got = sorted((r for r in rows if r.get(key)), key=lambda r: -(r.get(key) or 0))[:n]
    out = []
    for i, r in enumerate(got):
        w = _rank_why(r)
        out.append({**{k2: v for k2, v in r.items() if not k2.startswith("_") and k2 not in ("tags", "learned", "why", "rank", "score")}, "why": w, "rank": i + 1})
    return out


def _closed_score(rows):
    """닫힌 기간(all · 지난 달) 점수 = 80 × 조회수 로그 크기 + 20 × 닮은 정도 · 최근성 · 시간당은 안 씀(12/16 사용자 '억 단위가 없다')"""
    pv = _logpart([r["_v"] for r in rows])
    for r, a in zip(rows, pv):
        r["_sc"] = 80 * a + 20 * r["_sim"]
        r["score"] = round(r["_sc"], 1)
    rows.sort(key=lambda r: (-r["_sc"], -(r["_v"] or 0)))


def _rank_why(r):
    """12/16 사용자 지시: ③ 줄 글은 '올린 지 N일'만(조회수 · 시간당 · ★ 은 다른 칸에 그대로) · 올린 날을 모르면 빈 글"""
    if r.get("_age") is None:
        return ""
    return "오늘 올림" if r["_age"] < 1 else f"올린 지 {int(r['_age'])}일"


REC_RULE = ("이번 달(또는 최근 30일) 올린 남의 영상 · 추적 · 학습 · 자동 추천 채널 + 넓게 모음 + 비슷한 추천 · 우리 취향 ★2 이상만(30개가 안 되면 그만큼만) · "
            "점수 = 50 × (조회수 백분위 + 시간당 조회수 백분위)/2 + 30 × (1 − 올린 지 일수/30) + 20 × 닮은 정도(★ 0.6 + 🎯 0.4) · "
            "백분위는 그 플랫폼 후보 안 · 시간당 = 조회수 ÷ max(올린 뒤 시간, 6) · Instagram 조회수가 없으면 좋아요+댓글 ×20 · 한 채널 4개까지 · 플랫폼별 30개 · 우리 팀 제외 (12/16 사용자 지시)")


def _rec_why(r, mult):
    w = []
    if mult and mult >= 1.5:
        w.append(f"평소의 {round(mult):,}배" if mult >= 10 else f"평소의 {round(mult, 1):g}배")
    elif r.get("gain_day"):
        w.append(f"하루 +{_short_num(r['gain_day'])}")
    elif r.get("gain"):
        w.append(f"이번 달 +{_short_num(r['gain'])}" + ("" if r.get("metric") in (None, "views") else "(좋아요+댓글)"))
    if r.get("personal"):
        if mult and mult >= 1.5 and r.get("gain_day"):
            w.append(f"하루 +{_short_num(r['gain_day'])}")
        fd = r.get("found_days")
        w.append("개인 계정 · " + ("오늘 발견" if fd == 0 else f"발견 {fd}일" if isinstance(fd, int) else "발견일 모름"))
    if r.get("stars"):
        w.append("★" * int(r["stars"]))
    if r.get("like_us_lv"):
        why = (r.get("like_us_why") or [None])[0]
        w.append("🎯" + (" " + str(why) if why else ""))
    elif r.get("taste_hit"):
        w.append("#" + str(r["taste_hit"][0]))
    if r.get("src") == "wide":
        w.append("넓게 모음")
    elif r.get("learned"):
        w.append("학습 채널")
    return " · ".join(w)


def _ig_code(url):
    m = re.search(r"/(?:reel|p)/([0-9A-Za-z_-]{5,40})/", url or "")
    return m.group(1) if m else "x"


def _short_num(n):
    n = n or 0
    return f"{n / 1e8:.1f}억".replace(".0억", "억") if n >= 1e8 else f"{n / 1e4:.0f}만" if n >= 1e4 else f"{n:,}"


def _recs(out, chans, conn=None, sc=None, lu=None):
    """플랫폼마다 이번 달 추천 30개(우리 팀 이번 달 줄과 같은 칸 + why · platform · src). 이미 모은 자료만 씀"""
    import math
    now = datetime.now(timezone.utc)
    t0 = now - timedelta(days=30)
    ym = now.astimezone(timezone(timedelta(hours=9))).strftime("%Y-%m")
    import taste as _t
    own_ids = {str(c["id"]).lower() for c in chans if c.get("own")} | {"tt:" + h for h in _t.OWN_TT} | {"ig:" + h for h in _t.OWN_IG}
    learned = {c["id"] for c in chans if c.get("learned")}
    vinfo = {}
    for c in chans:
        for v in c.get("videos") or []:
            if v.get("id"):
                vinfo[v["id"]] = (v.get("mult") if not v.get("young") else None, v.get("duration"), v.get("is_short"))

    def pub(x):
        try:
            return datetime.fromisoformat(str(x).replace("Z", "+00:00").replace("+0000", "+00:00"))
        except (TypeError, ValueError):
            return None

    res = {"rule": REC_RULE, "month": ym}
    M = ((out.get("monthly") or {}).get("data") or {})
    W = ((out.get("wide") or {}).get("data") or {})
    for p in ("youtube", "tiktok", "instagram"):
        cand = {}
        for r in (M.get(p) or {}).get(ym) or []:
            d = pub(r.get("published"))
            if not r.get("id") or r.get("own") or str(r.get("channel_id") or "").lower() in own_ids or not d or d < t0 or not r.get("gain"):
                continue
            if r.get("stale"):  # 굳은 값(최근 N개 밖 · 삭제 · 수집 늦음)은 추천에서 빼요(12/8)
                continue
            cand[r.get("id")] = {**r, "platform": p, "src": "tracked", "learned": r.get("channel_id") in learned}
        for r in (W.get(p) or {}).get(ym) or []:
            d = pub(r.get("published"))
            if not r.get("id") or r.get("own") or str(r.get("channel_id") or "").lower() in own_ids or not d or d < t0 or r.get("id") in cand:
                continue
            if p == "instagram":
                if r.get("type") != "VIDEO" and "/reel/" not in (r.get("url") or ""):
                    continue
                g, metric = r.get("score") or ((r.get("likes") or 0) + (r.get("comments") or 0)), "likes_comments"
            else:
                g, metric = r.get("views"), "views"
            if not g:
                continue
            au = str(r.get("author") or "").lstrip("@").lower()
            cid = ("tt:@" + au) if p == "tiktok" and au else ("ig:" + au) if p == "instagram" and au else None
            if cid in own_ids or ("@" + au) in _t.OWN_TT or au in _t.OWN_IG:
                continue
            cand[r.get("id")] = {"id": r.get("id"), "title": r.get("title") or "", "url": r.get("url"), "thumb": r.get("thumb"), "thumb_local": r.get("thumb_local"),
                                 "published": r.get("published"), "gain": g, "total": g, "metric": metric, "in_month": True,
                                 "vertical": True if p != "youtube" else None, "channel": ("@" + au) if au else (r.get("channel") or ""), "channel_id": cid,
                                 "own": False, "taste": r.get("taste"), "stars": r.get("stars"), "taste_hit": r.get("taste_hit") or [],
                                 "like_us": r.get("like_us"), "like_us_lv": r.get("like_us_lv"), "like_us_why": r.get("like_us_why") or [],
                                 "duration": r.get("duration"), "platform": p, "src": "wide"}
        if p == "instagram" and conn is not None and sc is not None:  # 12/16: 추적 계정 게시물 · 해시태그 릴스 중 30일 안(이번 달 TOP 은 이번 달 줄만이라 지난달 말이 빠졌음)
            try:
                import adflag as _ad
                _ads = _ad.applied(conn)
            except Exception:  # noqa: BLE001
                _ads = set()
            for r in _ig_rows(conn, sc, lu, own_ids, _ads, t0.strftime("%Y-%m-%dT%H:%M:%S")):
                if r["id"] not in cand and (pub(r.get("published")) or t0) >= t0:
                    cand[r["id"]] = r
        S = ((out.get("similar") or {}).get("data") or {}).get(p) or {}
        for r in S.get("pool") or []:  # ③ 비슷한 추천(12/16): 맥에 있는 인기 영상 중 ★2↑ · 🎯2↑ — 보는 계정과 같은 점수로 경쟁
            if r.get("id") and r["id"] not in cand and r.get("gain"):
                cand[r["id"]] = {k: v for k, v in r.items() if k not in ("author", "from", "views")}
                cand[r["id"]]["similar_from"] = r.get("from")
        for r in cand.values():  # 넓게 모음(해시태그) 줄도 문턱을 넘으면 '비슷한 추천' 표시
            if r.get("src") == "wide" and ((r.get("stars") or 0) >= 2 or (r.get("like_us_lv") or 0) >= 2) and not r.get("similar"):
                import similar as _sim
                r["similar"], r["similar_why"] = True, _sim.why_ko(list(r.get("like_us_why") or []) + list(r.get("taste_hit") or []))
        if p == "instagram":  # 개인 계정 릴스(학습 · 비서 부계정 읽기 · 12/8): 두 회차 사이 하루 늘어난 수 · 평소의 N배 · 회차 하나면 '비교 기다림'이라 안 넣음
            for c in chans:
                if not c.get("personal") or c.get("own") or str(c.get("id") or "").lower() in own_ids:
                    continue
                h = str(c.get("handle") or c.get("id") or "").lstrip("@").replace("ig:", "").lower()
                if h in _t.OWN_IG:
                    continue
                for rl in c.get("reels") or []:
                    gd = rl.get("gain_day")
                    if rl.get("cmp") != "ok" or rl.get("small") or rl.get("pinned") or rl.get("stale") or not isinstance(gd, int) or gd <= 0 or not rl.get("url"):  # small = 반올림보다 작은 변화(12/8)
                        continue
                    if (rl.get("found_days") is not None and rl["found_days"] > 30) or (rl.get("last_days") or 0) > 7:
                        continue
                    rid = "p_" + _ig_code(rl["url"])
                    if rid in cand:
                        continue
                    cand[rid] = {"id": rid, "title": f"@{h} 릴스", "url": rl["url"], "thumb": None, "thumb_local": rl.get("thumb_local"), "published": None,
                                 "gain": gd, "gain_day": gd, "total": rl.get("views"), "metric": "views", "in_month": True, "vertical": True,
                                 "channel": "@" + h, "channel_id": "ig:" + h, "own": False, "taste": None, "stars": None, "taste_hit": [],
                                 "like_us": None, "like_us_lv": None, "like_us_why": [], "duration": None, "platform": p, "src": "personal",
                                 "personal": True, "learned": bool(c.get("learned")), "found": rl.get("found"), "found_days": rl.get("found_days"),
                                 "usual": rl.get("usual"), "_mult": rl.get("mult")}
        _LAST_CAND[p] = [dict(r) for r in cand.values() if not r.get("personal")]  # 기간별 목록(recs_periods)이 같은 풀을 씀
        rows = []
        for r in cand.values():  # 12/16 사용자 지시: ★2 이상만 · 점수 = 조회수 · 시간당(50) + 올린 날 가까움(30) + 닮은 정도(20)
            if (r.get("stars") or 0) < REC_MIN_STAR or r.get("personal"):
                continue
            mult = vinfo.get(r.get("id"), (None,))[0]
            _rank_vals(r, now)
            r["mult"] = mult
            rows.append(r)
        _rank_best(rows, f"{p}.month")
        pick, per = [], {}
        for r in rows:
            k = r.get("channel_id") or r.get("channel")
            if per.get(k, 0) >= REC_PER_CH:
                continue
            per[k] = per.get(k, 0) + 1
            pick.append(r)
            if len(pick) >= REC_N:
                break
        for r in pick:
            r["why"] = _rank_why(r)
        pick = [{k2: v for k2, v in r.items() if not k2.startswith("_") and k2 not in ("tags", "learned")} for r in pick]
        for i, r in enumerate(pick):
            r["rank"] = i + 1
        res[p] = pick
    cn = []  # 빌리 · 도우인(학습 · 읽은 채널 영상 · 빌리 = 재생 · 도우인 = 좋아요)
    for c in chans:
        if c.get("platform") not in ("bilibili", "douyin") or c.get("own"):
            continue
        for v in c.get("videos") or []:
            d = pub(v.get("published"))
            n = v.get("views") or v.get("likes")
            if not d or d < t0 or not n:
                continue
            r = {"id": v.get("id"), "title": v.get("title") or "", "ko_title": v.get("ko_title"), "url": v.get("url"), "thumb": v.get("thumb"),
                 "thumb_local": v.get("thumb_local"), "published": v.get("published"), "views": v.get("views") if c["platform"] == "bilibili" else None,
                 "likes": v.get("likes") if c["platform"] == "douyin" else None, "gain": n, "metric": v.get("metric") or "views",
                 "channel": c.get("title") or c.get("handle"), "channel_id": c.get("id"), "own": False, "platform": c["platform"],
                 "taste": v.get("taste"), "stars": v.get("stars"), "taste_hit": v.get("taste_hit") or [], "like_us": v.get("like_us"),
                 "like_us_lv": v.get("like_us_lv"), "like_us_why": v.get("like_us_why") or [], "src": "learned" if c.get("learned") else "read"}
            r["total"] = n
            _rank_vals(r, now)
            cn.append(r)
    _rank_best(cn, "china.recs")  # 12/16: 같은 순서(값이 있는 만큼 · 빌리 = 재생 · 도우인 = 좋아요 ×20)
    for r in cn:
        r["why"] = _rank_why(r)
    pick, per = [], {}
    for r in cn:
        if per.get(r["channel_id"], 0) >= REC_PER_CH:
            continue
        per[r["channel_id"]] = per.get(r["channel_id"], 0) + 1
        pick.append({k: v for k, v in r.items() if not k.startswith("_")})
        if len(pick) >= REC_N:
            break
    for i, r in enumerate(pick):
        r["rank"] = i + 1
    res["china"] = pick
    return res


def build(conn, trends, now=None):
    now = now or datetime.now(timezone.utc)
    try:  # 광고 추정 '뺀 수'는 회차마다 새로 셈(12/16)
        import adflag
        adflag.COUNT.clear(); RANK_MODE.clear()
        adflag._CACHE.clear()
    except Exception:
        pass
    if trends:
        for vid, meta in conn.execute("SELECT video_id, meta FROM trend_meta"):
            if vid in trends["videos"]:
                m = json.loads(meta)
                trends["videos"][vid].update({"tags": m.get("tags", []), "channel_id": m.get("channel_id"), "category": m.get("category")})
    hook_rows = {r[0]: {"lang": r[1], "kind": r[2], "text": r[3], "at": r[4], "error": r[5]}
                 for r in conn.execute("SELECT video_id, lang, kind, first5, fetched_at, error FROM hooks")}
    rec_dates = [r[0] for r in conn.execute("SELECT DISTINCT date FROM video_daily ORDER BY date")]
    chans, feed, hook_all = [], [], []
    refs = ref_types()
    try:
        import ig_ref
        ig_refs = ig_ref.ref_handles(conn)
    except Exception:
        ig_refs = set()
    try:
        auto_why = {r[0]: (r[1], r[2]) for r in conn.execute("SELECT channel_id, why, score FROM auto_recs WHERE state='on'")}
    except sqlite3.OperationalError:
        auto_why = {}
    targets = [(*r, "youtube", None) for r in conn.execute(
        "SELECT channel_id, entry, title, handle, thumb, country, status, error, updated_at, own FROM channels WHERE active=1 ORDER BY own DESC, entry LIKE 'auto:%', sort").fetchall()]
    try:  # TikTok 계정(yt-dlp 수집 · tiktok.py) — 직접 넣은 YouTube 채널 뒤, 자동 추천 앞
        tt_rows = [("tt:" + h, e, t or h, h, th, None, st or "wait", er, up, o, "tiktok", lt)
                   for h, e, t, th, st, er, up, o, lt in conn.execute(
                       "SELECT handle, entry, title, thumb, status, error, updated_at, own, last_try FROM tt_accounts WHERE active=1 ORDER BY own DESC, sort")]
    except sqlite3.OperationalError:
        tt_rows = []
    try:  # Instagram 개인 계정(학습 칸 · 비서가 부계정으로 읽은 파일 · ig_personal.py · 12/8) — 새 파일만 받기
        import ig_personal
        ig_personal.ingest(conn)
        ig_pers = ig_personal.rows(conn)
    except Exception:
        ig_pers = {}
    try:  # Instagram 계정(Meta Graph API · instagram.py) — TikTok 뒤
        ig_rows = [("ig:" + h, e, t or h, h, th, None, st or "wait", er, up, o, "instagram", lt)
                   for h, e, t, th, st, er, up, o, lt in conn.execute(
                       "SELECT handle, entry, title, thumb, status, error, updated_at, own, last_try FROM ig_accounts WHERE active=1 ORDER BY own DESC, sort")]
    except sqlite3.OperationalError:
        ig_rows = []
    try:  # 내 계정 목록 주 1회(my_lists.py · 12/15 · 비서2 수요일 · 새 파일만 · 없으면 건너뜀) — 아래 취향 지문보다 먼저
        import my_lists
        my_lists.ingest(conn)
    except Exception:
        pass
    try:  # 음악 팀용 팀 음악 재생목록 파일(12/15 · 하루 1번 확인 · 곡이 바뀐 날만 새로 씀 · 맥 안에서만)
        import yt_saved
        yt_saved.write_playlists(conn)
    except Exception:
        pass
    try:  # 빌리빌리 · 도우인 학습 채널(비서가 내장 브라우저로 읽은 파일 · china.py · API 안 씀 · 12/8) — 새 파일만 받기
        import china
        china.ingest(conn)
        cn_rows = china.targets(conn)
    except Exception:
        cn_rows = []
    n_manual = sum(1 for t in targets if not (t[1] or "").startswith("auto:"))
    targets = targets[:n_manual] + tt_rows + ig_rows + cn_rows + targets[n_manual:]
    for cid, entry, title, handle, thumb, country, status, err, updated, own, plat, last_try in targets:
        is_tt, is_ig, is_cn = plat == "tiktok", plat == "instagram", plat in ("bilibili", "douyin")
        hist = [] if is_tt else instagram.history(conn, handle) if is_ig else china.history(conn, cid) if is_cn else [{"date": d, "subs": s, "views": v, "videos": n} for d, s, v, n in conn.execute(
            "SELECT date, subs, views, videos FROM channel_daily WHERE channel_id=? ORDER BY date", (cid,))]
        rows = (tiktok.channel_rows(conn, handle) if is_tt else instagram.channel_rows(conn, handle) if is_ig
                else china.channel_rows(conn, cid) if is_cn else channel_rows(conn, cid))
        thumb_local = None
        if is_tt and not thumb and rows:
            thumb = next((r["thumb"] for r in rows if r["thumb"]), None)  # 계정 사진이 안 나와서 최근 영상 표지로
            thumb_local = next((r.get("thumb_local") for r in rows if r["thumb"]), None)  # 그 표지의 맥 사본(서명 만료 대비)
        if is_tt:
            url, vids_url = entry, entry
            src = f"{tiktok.SOURCE_NOTE}" + (f" · {dmd(last_try)} 수집" if last_try else "")
        elif is_ig:
            url, vids_url = entry, entry
            src = f"{instagram.SOURCE_NOTE}" + (f" · {dmd(last_try)} 수집" if last_try else "")
        elif is_cn:
            url, vids_url = entry, entry
            src = china.SRC[plat] + (f" · {dmd(last_try)} 읽음" if last_try else "")
            thumb_local = china.avatar_local(conn, cid)
        else:
            url = f"https://www.youtube.com/{handle}" if handle else f"https://www.youtube.com/channel/{cid}"
            vids_url = url + "/videos"
            src = f"YouTube Data API · {dmd(hist[-1]['date'])} 수집" if hist else "YouTube Data API"
        auto = (entry or "").startswith("auto:")
        soft = is_tt and status in tiktok.SOFT  # TikTok 잠깐 막힘 · 비공개 · 영상 0개 → 빨간 오류가 아니라 안내(2026-12-07)
        if soft:
            err, status = None, "ok"
        if (is_tt or is_ig) and status == "error":
            err = f"수집 실패 · {dmd(last_try)}: {err}" if last_try else err
        if is_ig and status == "notpro":
            err = "프로페셔널(비즈니스 · 크리에이터) 계정이 아니라 못 모음 — 개인 · 나이 제한 계정은 Meta 공식 API 로 볼 수 없어요"
        title = sources.clean_name(title) or (handle if handle else None) or title  # 보이지 않는 글자뿐인 이름 → @핸들(12/8)
        c = {"id": cid, "entry": entry, "title": title, "handle": handle, "thumb": thumb, "thumb_local": thumb_local, "country": country, "url": url, "own": bool(own),
             "auto": auto, "auto_why": auto_why.get(cid, (None,))[0] if auto else None, "platform": plat, "source_note": src if (is_tt or is_ig or is_cn) else None,
             "history": hist[-60:], "error": err if status not in ("ok", "wait") else None, "stale": status not in ("ok", "wait"),
             "stats": hist[-1] if hist else None}
        pers = ig_pers.get((handle or "").lower()) if is_ig and not rows else None
        if pers:  # 개인 계정: 공식 도구 대신 부계정으로 읽은 공개 릴스(올린 날짜가 없어 N배 · 나이 분석은 안 함 · reels 로만)
            rl = pers.get("reels") or []
            top = max((r.get("views") or 0 for r in rl), default=0)
            c.update(error=None, stale=False, personal=True, reels=rl[:12],
                     source_note=f"{ig_personal.SRC} · {dmd(pers['date'])} 읽음",
                     empty_note=("비공개 계정이라 부계정으로도 못 읽어요(팔로우 요청은 하지 않아요)." if pers.get("private") else
                                 f"개인 계정이라 공식 도구 대신 부계정으로 공개 릴스 화면을 읽어요 · {dmd(pers['date'])} · 릴스 {len(rl)}개"
                                 + (f" · 최고 {top:,}회" if top else "")
                                 + (" · 올린 날짜가 안 보여서 처음 본 날(발견일)과 두 회차 사이 하루 늘어난 수로 '평소의 N배'를 재요."
                                    if any(r.get("cmp") == "ok" for r in rl) else
                                    " · 올린 날짜가 안 보여서 다음 회차가 오면 늘어난 조회수로 비교해요(지금은 비교 기다림).")))
            if c.get("stats") is not None and rl:
                c["stats"] = {**c["stats"], "views": sum(r.get("views") or 0 for r in rl)}
        own_cat = channel_cat(title, rows)
        ref_cat = (refs.get(cid) or refs.get((handle or "").lower())) if plat == "youtube" else None  # 월별 탭 분류가 있으면 그것(YouTube 만 · TikTok 은 최근 영상 제목 · 해시태그로)
        c["cat"], c["cat_src"] = (ref_cat, "monthly") if ref_cat else (own_cat, "own")
        if is_ig and (handle or "").lower().lstrip("@") in ig_refs:  # 인스타 저장 레퍼런스 묶음(장르 밖) — 로블록스 · 애니 분류와 섞지 않음
            c["cat"], c["cat_src"] = "ref", "ig_ref"
        c["cat_own"] = own_cat
        c["cat_label"] = CAT_LABEL[c["cat"]]
        c["ev_stats"] = evid(f"{dmd(hist[0]['date'])}~{dmd(hist[-1]['date'])} 기록 {len(hist)}일" if hist else "-",
                             len(hist), "채널 공개 숫자(구독자는 YouTube 가 반올림해 보여 줌)", src, url)
        c["ev_stats"]["thin"] = False  # 공개 숫자 그대로라 표본 개념이 없음
        if is_ig:
            mc = instagram.media_counts(conn, handle)
            c["ev_stats"] = evid(f"{dmd(hist[0]['date'])}~{dmd(hist[-1]['date'])} 기록 {len(hist)}일" if hist else "-", len(hist),
                                 "계정 공개 숫자(팔로워 · 게시물 수)", src, url)
            c["ev_stats"]["thin"] = False
            c["ig_note"] = (f"최근 게시물 {sum(mc.values())}개 중 조회수가 있는 릴스 · 영상 {len(rows)}개로 N배를 재요"
                            f"(사진 · 묶음 {sum(v for k, v in mc.items() if k != 'VIDEO')}개는 조회수가 안 나와서 빼요)") if mc else None
        if plat == "youtube" and not auto:  # 직접 넣은 채널: 유아 대상이면 막지 않고 경고만(사용자 지시 2026-12-07)
            try:
                c["kids_warn"] = discover.kids_reason(conn, cid, title, [f"{r['title']} {' '.join(r.get('tags') or [])}" for r in rows[:30]])
            except sqlite3.OperationalError:
                c["kids_warn"] = None
        if is_cn:  # 빌리 · 도우인: 팔로워(읽은 날) + 모은 영상 기준 숫자(빌리 = 재생 · 도우인 = 좋아요)
            c["stats"] = {"subs": hist[-1]["subs"] if hist else None, "videos": len(rows), "views": sum(r["views"] or 0 for r in rows)} if (rows or hist) else None
            c["ev_stats"] = evid(f"최근 영상 {len(rows)}개", len(rows), "공개 화면 숫자(빌리빌리 = 재생 수 · 도우인 = 좋아요)", src, url)
            c["ev_stats"]["thin"] = False
            c["metric"] = "likes" if plat == "douyin" else "views"
            nd = china.undated(conn, cid)
            if nd:
                c["cn_note"] = f"올린 날짜가 안 보이는 영상 {nd}개는 N배 계산에서 빼요"
        if is_tt:  # TikTok 은 팔로워 수가 안 나와요(yt-dlp 목록 모드) → 모은 영상 기준 숫자
            c["stats"] = {"subs": None, "videos": len(rows), "views": sum(r["views"] or 0 for r in rows),
                          "likes": sum(r["likes"] or 0 for r in rows)} if rows else None
            c["ev_stats"] = evid(f"최근 영상 {len(rows)}개", len(rows), "영상별 공개 숫자(팔로워 수는 이 도구로는 안 보여요)", src, url)
            c["ev_stats"]["thin"] = False
        if len(hist) >= 2:
            a, b = hist[-2], hist[-1]
            c["delta"] = {k: (b[k] - a[k]) if (a[k] is not None and b[k] is not None) else None for k in ("subs", "views", "videos")}
            c["delta"]["since"] = a["date"]
        if soft:
            c["empty_note"] = tiktok.status_of(conn, handle) + (" — 이전에 모은 기록은 그대로 보여 줘요." if rows else "")
        if not rows:
            c["empty_note"] = c.get("empty_note") or ("아직 읽은 영상이 없어요(비서가 내장 브라우저로 읽는 중 · 빌리빌리 매일 9시 · 도우인 월 · 목 9시)." if is_cn else
                               "아직 모은 게시물이 없어요(첫 수집 대기 · 하루 1회 · Meta 공식 API)." if is_ig and status in ("wait", None) else
                               "프로페셔널 계정이 아니라 못 모음." if is_ig and status == "notpro" else
                               f"Instagram 계정은 {instagram.IG_MAX_ACCOUNTS}개까지만 모아요." if is_ig and status == "over" else
                               "최근 게시물에 조회수가 나오는 릴스 · 영상이 없어요(사진만 올리는 계정은 N배를 못 재요)." if is_ig else
                               "아직 모은 영상이 없어요(첫 수집 대기 · 하루 1회 · yt-dlp)." if is_tt and status in ("wait", None) else
                               f"TikTok 계정은 {tiktok.TT_MAX_ACCOUNTS}개까지만 모아요." if is_tt and status == "over" else
                               "공개된 영상이 없어요. 주소가 맞는지(같은 이름의 다른 채널이 아닌지) 확인해 주세요.")
            chans.append(c)
            continue
        vids, groups = score_videos(rows, now)
        hits, rest, note = pick_hits(vids)
        # 쇼츠 중심: 쇼츠가 절반 이상이고 10개 이상이면 '잘 된 까닭'은 쇼츠끼리만 비교
        n_short = sum(1 for v in vids if v["fmt"] == "short" and not v["young"])
        focus_short = n_short >= 10 and n_short >= 0.5 * sum(1 for v in vids if not v["young"])
        r_hits = [v for v in hits if v["fmt"] == "short"] if focus_short else hits
        r_rest = [v for v in rest if v["fmt"] == "short"] if focus_short else rest
        if focus_short and len(r_hits) < 2:
            r_hits, r_rest, focus_short = hits, rest, False
        sa = same_age(vids)
        profile = channel_profile(vids, hits, title or "")
        ov = overlap(vids, hits, trends, profile)
        trend_ids = {x["id"] for x in ov["in_lists"]}
        trend_tag_by_vid = defaultdict(list)
        if trends:
            for v in vids:
                vt = {norm(t) for t in v["tags"]} | hashtags(v["title"])
                trend_tag_by_vid[v["id"]] = [trends["tags"][k]["tag"] for k in vt if k in trends["tags"]][:3]
        for v in vids:
            v["trend_tags"] = trend_tag_by_vid.get(v["id"], [])
            v["in_trend"] = v["id"] in trend_ids
            v.pop("adj", None)
            v["gain_per_day"], v["per_hour"] = speed.calc(v.get("_snaps") or [], v.get("views"), v.get("published"))  # 뜨는 속도(공통 계산)
            if v.get("_snaps"):
                v["read_at"] = v["_snaps"][-1][0]  # 마지막으로 읽은 시각(시각 맞추기 · 12/8)
            v.pop("_snaps", None)
            v["is_hit"] = v in hits
            if v["id"] in hook_rows:
                v["hook"] = hook_rows[v["id"]]
        recs = recommend(trends, profile, cid, {v["id"] for v in vids})
        n_trend_recs = len(recs)
        cache = conn.execute("""SELECT date, query, results FROM search_cache WHERE channel_id=? ORDER BY date DESC LIMIT 1""", (cid,)).fetchone()
        search = None
        if cache:
            res = json.loads(cache[2])
            have = {r["id"] for r in recs}
            add = [r for r in res if r["id"] not in have][: max(0, 6 - len(recs))]
            recs += add
            search = {"date": cache[0], "query": cache[1], "n": len(res)} if add else None  # 화면에 검색 결과가 실제로 나올 때만
        scored = [v for v in vids if not v["young"]]
        period = f"{md(min(v['published'] for v in vids))}~{md(max(v['published'] for v in vids))} 올린 최근 {len(vids)}개"
        rs = reasons(r_hits, r_rest, [v for v in r_hits if v["id"] in trend_ids])
        rs["focus"] = "쇼츠끼리 비교" if focus_short else "모든 형식"
        sg, common_labels = series_groups(vids)
        series = series_stats(vids, sg)
        buckets = length_buckets(vids)
        hooks_cmp = None
        hk_hit = [hook_rows[v["id"]] for v in vids if v["id"] in hook_rows and v["is_hit"] and hook_rows[v["id"]]["kind"] != "error"]
        hk_norm = [hook_rows[v["id"]] for v in vids if v["id"] in hook_rows and not v["is_hit"] and hook_rows[v["id"]]["kind"] != "error"]
        if len(hk_hit) >= 3 and len(hk_norm) >= 3:
            best = None
            for label, rule in HOOK_RULES:
                a = pct(sum(rule((h["text"] or "").strip()) for h in hk_hit), len(hk_hit))
                b = pct(sum(rule((h["text"] or "").strip()) for h in hk_norm), len(hk_norm))
                if abs(a - b) >= 30 and (best is None or abs(a - b) > best[0]):
                    best = (abs(a - b), label, a, b)
            if best:
                hooks_cmp = (1 + best[0] / 100, f"첫 5초가 '{best[1]}'인 비율이 잘 된 영상 {best[2]}% · 보통 영상 {best[3]}%예요.", min(len(hk_hit), len(hk_norm)))
        # 쇼츠 중심: 쇼츠가 5개 이상이면 쇼츠 기준값을 대표로
        main = groups["short"] if groups.get("short", {}).get("n_videos", 0) >= 5 else max(groups.values(), key=lambda g: g["n_videos"])
        tracked = sum(1 for k in AGES for _ in [0] if sa[k]["n"])
        hooks_here = [{"id": v["id"], "title": v["title"], "url": v["url"], "mult": v["mult"], "views": v.get("views"), "channel": title, "own": bool(own),
                       "hit": v["is_hit"], **v["hook"]} for v in vids if v.get("hook")]
        hook_all += hooks_here
        c.update({
            "cadence": cadence(vids, now),
            "hits": sorted([v for v in vids if v["is_hit"]], key=lambda v: -(v.get("views") or 0)),
            "videos": vids,
            "hit_note": note,
            "reasons": rs,
            "overlap": ov,
            "recs": recs,
            "search": search,
            "keywords": top_keywords(profile, 3),
            "search_q": search_query(hits, vids),
            "same_age": sa,
            "groups": groups,
            "main_group": main,
            "series": series,
            "common_labels": common_labels,
            "buckets": buckets,
            "diagnosis": diagnose(vids, series, buckets, hooks_cmp, rs, "쇼츠" if focus_short else "영상"),
            "ev_series": evid(period, len(vids), "제목 꼬리표(' - 시리즈 | …') · 반복 이름 · 이름 태그로 묶고, 묶음 중앙값 N배 vs 나머지", src, vids_url),
            "ev_diag": evid(period, len(scored), "같은 채널 안에서 묶음끼리 비교(시리즈 · 쇼츠 길이 · 첫 5초 · 제목 첫머리)", src, vids_url),
            "hooks": hooks_here,
            "ev_mult": evid(period, len(scored), "같은 형식 본인 중앙값(급상승 제외) · 일반 범위 25~75% · 올린 지 며칠인지 보정", src, vids_url),
            "ev_reasons": evid(period, len(r_hits), f"잘 된 {len(r_hits)}개 vs 나머지 {len(r_rest)}개 · {rs['focus']} · 규칙 비교", src, vids_url),
            "ev_same_age": evid(f"조회수 기록 {dmd(rec_dates[0])}~{dmd(rec_dates[-1])} · {len(rec_dates)}일" if rec_dates else "-",
                                max((sa[k]["n"] for k in AGES), default=0), "같은 형식 · 같은 나이(1 · 3 · 7일째) 본인 중앙값", src, vids_url),
            "ev_trend": evid(f"대시보드 {dmd(trends['date'])} 수집" if trends else "-", len(trends["tags"]) if trends else 0,
                             "YouTube 인기 영상 태그 · 5개 나라 · 범용 태그 제외", "대시보드 data/trends.db (읽기만)") if trends else None,
            "ev_recs": evid((f"대시보드 인기 영상 {dmd(trends['video_date'])}" if trends else "") +
                            (f" + 검색 최근 7일({dmd(search['date'])})" if search else ""),
                            (len(trends["videos"]) if trends else 0) + (search["n"] if search else 0),
                            f"태그 · 제목 단어 겹침 {n_trend_recs}개" + (f" + 검색 '{search['query']}' 조회수 순" if search else ""),
                            "YouTube 검색 결과" if search else "대시보드 data/trends.db",
                            ("https://www.youtube.com/results?search_query=" + urllib.parse.quote(search["query"])) if search else None),
        })
        chans.append(c)
        for v in vids:
            if v["is_hit"]:  # (옛 영감 피드 자료 · 화면은 이제 채널별 videos 에서 조회수 순으로 바로 고름)
                why = [f"본인 평소의 {v['mult']}배", f"올린 지 {max(1, int(v['age_days']))}일",
                       f"일반 범위({fmt_num(v['range'][0])}~{fmt_num(v['range'][1])}) 위" + (" · 급상승" if v.get("spike") else "")]
                best_age = max(v.get("age_mult", {}).items(), key=lambda kv: kv[1], default=None)
                if best_age:
                    why.append(f"{best_age[0]}일째끼리도 {best_age[1]}배")
                if v["in_trend"]:
                    why.append("인기 영상 목록에 오름")
                feed.append({**{k: v[k] for k in ("id", "title", "url", "thumb", "published", "views", "mult", "fmt", "basis", "basis_n",
                                                   "basis_med", "age_days", "trend_tags", "in_trend", "age_mult", "duration")},
                             "thumb_local": v.get("thumb_local"),
                             "why": " · ".join(why), "own": bool(own), "auto": auto, "platform": plat, "spike": v.get("spike", False),
                             "channel": title, "channel_id": cid, "channel_thumb": thumb, "channel_url": url,
                             "hook": (v.get("hook") or {}).get("text") if (v.get("hook") or {}).get("kind") not in (None, "error") else None})
    pats = hook_patterns([h for h in hook_all if h.get("hit")])
    try:  # 추적 채널 소개글에서 찾은 TikTok · Instagram 주소(추천 후보로만 · social.py)
        import social
        tt_on = {r[0].lower() for r in conn.execute("SELECT handle FROM tt_accounts WHERE active=1")} if _has(conn, "tt_accounts") else set()
        ig_on = {r[0].lower() for r in conn.execute("SELECT handle FROM ig_accounts WHERE active=1")} if _has(conn, "ig_accounts") else set()
        social_cands = social.payload(conn, tt_on, ig_on, {c["id"] for c in chans})
    except Exception as e:
        social_cands = {"tiktok": [], "instagram": [], "note": f"후보를 못 만들었어요: {str(e)[:80]}"}
    try:  # ★ 우리 취향 점수(taste.py · 12/8 · 총괄 · 사용자 지시 · 지문은 맥에만) — 태그를 빼기 전에 계산
        import taste
        _prof = taste.build_profile(conn)
        taste.save_profile(_prof)
        _sc = taste.Scorer(_prof)
    except Exception:
        _sc = None
    _AK, _scb = set(), None
    try:  # 자동 학습(12/21): 자동 출처 채널은 '자동 몫을 뺀 취향'으로도 ★ 를 매겨(stars_base) 판정에 씀 — 통과한 곳이 자기 점수를 올리지 않게
        import autolearn
        _AK = autolearn.auto_keys(conn)
        if _sc and _AK and (_prof.get("sources") or {}).get("auto_learned"):
            _scb = taste.Scorer(taste.build_profile(conn, auto=False))
    except Exception:
        _AK, _scb = set(), None
    def _lu(v, pl, txt, own, tg=None):
        """🎯 우리 채널과 닮음(12/8 · ★ 와 따로 · 우리 팀 영상은 null)"""
        if own:
            v["like_us"], v["like_us_lv"], v["like_us_why"] = None, None, []
            return
        try:
            v["like_us"], v["like_us_lv"], v["like_us_why"] = _sc.like_us(pl, txt, tg if tg is not None else v.get("tags"), v.get("duration"))
        except Exception:
            v["like_us"], v["like_us_lv"], v["like_us_why"] = None, None, []

    if _sc:
        try:  # 빌리 · 도우인 영상은 한국어 풀이(ko_title)도 같이 봐요(12/8)
            import ko_title
            ko_title.attach(conn, [c for c in chans if c.get("platform") in ("bilibili", "douyin")])
        except Exception:
            pass
        try:  # 애니 · 게임 영상 표시(at_videos.anime_game · 우리 분야 IP 와 같이 맞으면 ★2 이상 · 12/16)
            _AG = {(pf, str(vid)): ag for pf, vid, ag in conn.execute("SELECT platform, video_id, anime_game FROM at_videos WHERE anime_game=1")}
        except Exception:  # noqa: BLE001
            _AG = {}
        for c in chans:
            pl = c.get("platform") or "youtube"
            cn = pl in ("bilibili", "douyin")
            au = (c.get("entry") or c.get("url") or "").lower() if cn else c.get("handle") if pl != "youtube" else c.get("id")  # YouTube 는 채널 id · 빌리 · 도우인은 주소(학습 채널 가중치 · 12/8)
            for key in ("videos", "hits"):
                for v in c.get(key) or []:
                    txt = ((v.get("ko_title") or "") + " " + (v.get("title") or "")).strip() if cn else v.get("title") or ""
                    tg = (list(v.get("tags") or []) + sorted(taste.topic_words(txt))) if cn else v.get("tags")  # 빌리 · 도우인: 【주제어】 · IP 이름도 태그로
                    try:
                        v["taste"], v["stars"], v["taste_hit"] = _sc.score(pl, txt, tg, au, v.get("duration"), genre=_AG.get((pl, str(v.get("id") or ""))))
                    except Exception:
                        v["taste"], v["stars"], v["taste_hit"] = None, 0, []
                    if _scb is not None and (pl, str(au or "").lstrip("@").lower()) in _AK:
                        try:
                            v["stars_base"] = _scb.score(pl, txt, tg, au, v.get("duration"), genre=_AG.get((pl, str(v.get("id") or ""))))[1]
                        except Exception:
                            pass
                    _lu(v, pl, txt, c.get("own"), tg)
    for c in chans:  # 화면에 안 쓰는 영상 태그는 저장 파일에서 뺌(계산은 위에서 이미 씀 · 채널 260곳이 되며 보고서가 15MB 가까이 커져서 · 2026-12-07)
        for key in ("videos", "hits"):
            for v in c.get(key) or []:
                v.pop("tags", None)
    out = {"channels": chans,
            "social": social_cands,
            "ig_ref": _ig_ref_payload(conn),
            "buzz": _buzz(conn),
            "tt_status": tiktok.status_summary(conn) if _has(conn, "tt_accounts") else None,
            "monthly": _monthly(conn, chans),
            "wide": _wide(conn),
            "feed": [],  # 영감 피드는 화면이 channels[].videos 로 직접 만들어요(2026-12-07 조회수 기준) — 옛 목록은 보내지 않음
            "hooks": {"items": sorted(hook_all, key=lambda h: -(h.get("views") or 0)), "patterns": pats,
                      "ev": evid("채널마다 조회수 상위 영상(우리 팀 먼저 · 채널마다 돌아가며)", len([h for h in hook_all if h["kind"] != "error" and h.get("hit")]),
                                 "자막(자동 포함) 첫 5초 · 규칙 분류", "yt-dlp 자막 정보(영상 파일은 받지 않음)")},
            "trends": {"date": trends["date"], "prev_date": trends["prev_date"], "fresh": trends["fresh"],
                       "video_date": trends["video_date"], "n_tags": len(trends["tags"]), "n_videos": len(trends["videos"])} if trends else None}
    if _sc:  # 이번 달 TOP(추적 · 넓게 모음)에도 같은 점수(같은 영상은 위 값 그대로)
        try:
            _AG2 = {(pf, str(vid)): 1 for pf, vid in conn.execute("SELECT platform, video_id FROM at_videos WHERE anime_game=1")}
        except Exception:  # noqa: BLE001
            _AG2 = {}
        known, known_lu = {}, {}
        for c in chans:
            for v in c.get("videos") or []:
                if v.get("id") and v.get("taste") is not None:
                    known[v["id"]] = (v["taste"], v["stars"], v["taste_hit"])
                if v.get("id") and "like_us" in v and not c.get("own"):
                    known_lu[v["id"]] = (v["like_us"], v["like_us_lv"], v["like_us_why"])
        for src in ((out.get("monthly") or {}).get("data") or {}, (out.get("wide") or {}).get("data") or {}):
            for pl, months in src.items():
                for rows in months.values():
                    for r in rows:
                        k = known.get(r.get("id"))
                        if not k:
                            au = r.get("author") or (r.get("channel") if pl != "youtube" else None)
                            k = _sc.score(pl, r.get("title") or "", r.get("tags"), au, r.get("duration"), genre=_AG2.get((pl, str(r.get("id") or ""))))
                        r["taste"], r["stars"], r["taste_hit"] = k
                        if "like_us" not in r:
                            kl = known_lu.get(r.get("id"))
                            if kl:
                                r["like_us"], r["like_us_lv"], r["like_us_why"] = kl
                            else:
                                _lu(r, pl, r.get("title") or "", r.get("own"))
    if _sc:  # ③ 우리 취향 '비슷한 추천'(12/16 · similar.py · 맥에 있는 인기 영상 + 추천 피드 · ★2↑ 또는 🎯2↑ · 새 호출 0)
        try:
            import similar
            _own = {str(c["id"]).lower() for c in chans if c.get("own")} | {"tt:" + h for h in taste.OWN_TT} | {"ig:" + h for h in taste.OWN_IG}
            out["similar"] = similar.build(conn, _sc, _lu, _own, log=print)
        except Exception as e:
            out["similar"] = {"data": {}, "error": f"{type(e).__name__}: {str(e)[:80]}"}
    try:  # 광고 추정 영상(12/16 · adflag.py) — 이번 달 TOP · 비슷한 추천에서 이미 뺐고, 채널별 '대표 영상'(hits) 순위에서도 뺌
        import adflag
        _ads = adflag.applied(conn)
        for c in chans:
            if c.get("own"):
                continue
            pl = c.get("platform") or "youtube"
            hs, n = adflag.drop(c.get("hits") or [], pl, _ads)
            if n:
                c["hits"] = hs
                adflag.note("hits", n)
            for v in c.get("videos") or []:  # 채널 화면에는 남기고 표시만(영감 피드 · 조회수 순위는 화면이 뺌)
                if adflag.flagged(pl, v, _ads):
                    v["ad_suspect"] = True
                    adflag.note("feed", 1)
    except Exception:
        pass
    try:  # 이번 달 추천 영상(12/8 · 총괄 · 사용자 지시 '넓게 찾아 스토밍할 영상 · 우리 팀 이번 달과 같은 모양' · 호출 0)
        out["recs"] = _recs(out, chans, conn, _sc, _lu if _sc else None)
    except Exception as e:
        out["recs"] = {"rule": f"추천을 못 만들었어요({type(e).__name__})"}
    if _sc:
        try:  # ③ 기간별 목록(12/16 · recs_periods)
            out["recs_periods"] = _recs_periods(out, chans, conn, _sc, _lu)
            out["recs_periods"]["mode"] = dict(RANK_MODE)
            out["recs_periods_views"] = out["recs_periods"].pop("_views", {})  # 12/16: 후보 전체에서 누적 조회 큰 순 30(채널 상한 없음)
            out["recs_periods_vph"] = out["recs_periods"].pop("_vph", {})      # 12/16: 후보 전체에서 시간당 조회 큰 순 30
            out["recs_periods_check"] = {"rule": "후보 안 조회수 위 10개(한 채널 4개 상한) 중 순위 목록(all · 지난 달)에 든 수 · 10 미만이면 로그 경고",
                                         **out["recs_periods"].pop("_check", {})}  # 열린 기간(today · week · month)마다 로그 · 백분위 중 고른 것
        except Exception as e:
            out["recs_periods"] = {"rule": f"기간별 목록을 못 만들었어요({type(e).__name__}: {str(e)[:80]})"}
    try:  # 12/16 재발 방지(총괄): 추천 · 기간 목록을 못 만든 회차는 직전 정상값을 그대로 둠(빈 목록으로 덮지 않음)
        bad = [k for k, ok in (("recs", isinstance((out.get("recs") or {}).get("youtube"), list)),
                               ("recs_periods", isinstance((out.get("recs_periods") or {}).get("youtube"), dict))) if not ok]
        if bad:
            import sys
            from pathlib import Path as _P
            prev = json.loads((_P(__file__).resolve().parent / "web" / "report.json").read_text(encoding="utf-8"))
            why = {k: (out.get(k) or {}).get("rule") for k in bad}
            keys = ["recs"] if bad == ["recs"] else ["recs", "recs_periods", "recs_periods_views", "recs_periods_vph", "recs_periods_check"]
            for k in keys:
                if prev.get(k) is not None:
                    out[k] = prev[k]
            out["recs_kept"] = {"at": prev.get("generated_at"), "why": why}
            print(f"⚠ ③ 추천 목록을 못 만들어 직전 값을 그대로 둠: {why}", file=sys.stderr)
    except Exception as e:  # noqa: BLE001
        out["recs_kept"] = {"error": type(e).__name__}
    try:  # YouTube 쇼츠 여부 채우기(12/16)
        out["yt_vertical"] = dict(zip(("filled", "left"), _yt_vertical_fill(out, conn)))
    except Exception as e:  # noqa: BLE001
        out["yt_vertical"] = {"error": type(e).__name__}
    try:  # 비슷한 채널 '추천 후보'(12/8 · 총괄 · suggest.py · market_ext/candidates 합치기 · 자동으로 넣지 않음)
        import suggest
        out["suggest"] = suggest.build(conn, out, chans, _sc)
        suggest.mark_merged(conn)
    except Exception as e:
        out["suggest"] = {"items": [], "rule": f"후보를 못 만들었어요({type(e).__name__}: {str(e)[:80]})"}
    if isinstance(out.get("similar"), dict):  # 풀 줄은 recs · 후보 계산에만 쓰고 보고서에는 숫자만(크기)
        out["similar"] = {k: v for k, v in out["similar"].items() if k != "data"}
    try:
        import adflag
        out["ad_drop"] = adflag.summary(conn)
    except Exception as e:
        out["ad_drop"] = {"error": type(e).__name__}
    try:  # 분야 놓침률(12/8 · 총괄 승인 ⑤ · missrate.py · data/field_miss.json · 놓친 채널 → tracker_miss 후보 파일)
        import missrate
        out["field_miss"] = missrate.build(conn, out, chans, _sc)
    except Exception as e:
        out["field_miss"] = {"error": type(e).__name__}
    try:  # 👍 우리 취향 켠 영상(화면 표시용 · 맥 서버에서만 누름)
        import taste
        out["taste_votes"] = taste.voted(conn)
    except Exception:
        out["taste_votes"] = []
    try:  # 우리 팀 위치(teampos.py · 플랫폼 탭 보완 D · 2026-12-08 · 호출 0 · 팀 자료라 사본 안에서만)
        import teampos
        out["team_pos"] = teampos.build(out)
    except Exception as e:
        out["team_pos"] = {"rule": f"못 만들었어요: {str(e)[:80]}"}
    try:  # 최근 학습한 채널(화면에서 넣은 주소 · 최근 10 · 이름 · 플랫폼 · 날짜 · 상태 · 2026-12-08)
        import learnlog
        out["learned"] = learnlog.recent(conn, 10)
        # 빌리 · 도우인 학습 줄은 따로 최대 30(12/8 · 총괄 · 대시보드 🏠 '내가 넣은 빌리 · 도우인 채널') — 최근 10 의 빌리 · 도우인 줄은 이것으로 바꿔 끼움
        cn_l = learnlog.recent_cn(conn, 30)
        other = learnlog.recent_other(conn, 30)  # YouTube · TikTok · Instagram 도 주소마다 한 줄 · 30까지(12/8 · 모든 플랫폼 같은 흐름)
        byk = {}
        for c in chans:
            pl = c.get("platform") or "youtube"
            if pl in ("youtube", "tiktok", "instagram"):
                byk[(pl, ((c.get("id") or "") if pl == "youtube" else (c.get("handle") or "")).lower())] = c
        for x in other:
            c = byk.get((x["platform"], x.pop("key").lower()))
            if c:  # 채널 줄에서 진짜 이름 · 모은 영상 수
                x["name"], x["videos_n"] = c.get("title") or x["name"], len(c.get("videos") or [])
                x["id"] = c.get("id") if x["platform"] == "youtube" else c.get("handle") or x["id"]
        out["learned"] = sorted(other + cn_l, key=lambda x: x.get("at") or "", reverse=True)
        out["learn_gain"] = learnlog.learn_gain(conn, 7)  # 🏠 '+N'(학습 뒤 새로 ★★ 이상이 된 영상 수 · 최근 7일)
        try:  # 자동 추가 · 7일 시험(12/8 · 총괄 · 사용자 '자동으로 올려 줘' · suggest.trial) → 채널 줄 trial{state, since, until}
            import suggest as _sg
            tm = _sg.trial_map(conn)
            for c in chans:
                pl = c.get("platform") or "youtube"
                k = c.get("id") if pl == "youtube" else str(c.get("handle") or "").lstrip("@").lower()
                if (pl, k) in tm:
                    c["trial"] = tm[(pl, k)]
            for x in out["learned"]:
                if x.get("state") in ("trial", "trial_out"):
                    x["auto_trial"] = True
        except Exception:
            pass
        try:  # 자동 학습(12/21): 채널 줄에 auto_learned · 🏠 요약 auto_learn(지금 학습 중 · 시험 중 · 지난 7일 통과 · 탈락 · 취향 몫)
            import autolearn
            LA = learnlog.learned_auto(conn)
            for c in chans:
                pl = c.get("platform") or "youtube"
                k = c.get("id") if pl == "youtube" else str(c.get("handle") or "").lstrip("@")
                if str(k or "").lower() in LA.get(pl, set()):
                    c["auto_learned"] = True
            out["auto_learn"] = autolearn.summary(conn, _prof if _sc else None)
        except Exception:
            pass
        la = learnlog.learned_at(conn)  # ③ 계정 목록: 학습 칸으로 넣은 채널에 learned:true + 날짜
        for c in chans:
            pl = c.get("platform") or "youtube"
            k = (c.get("id") or "") if pl == "youtube" else (c.get("handle") or "")
            d = la.get((pl, k.lower()), la.get((pl, k)))  # 도우인 id 는 대소문자 구분
            if d is not None:
                c["learned"], c["learned_at"] = True, d
    except Exception:
        out["learned"] = []
    try:  # 취향 학습에 실제로 쓰는 채널 전부(12/8 · 총괄 · 사용자 '학습 칸에 전부' · tastelist.py · 기준 · 학습 · 👍 · 시험 · 우리 팀 · 추적)
        import tastelist
        out["taste_channels"] = tastelist.build(conn, out, chans)
    except Exception as e:
        out["taste_channels"] = {"items": [], "rule": f"목록을 못 만들었어요({type(e).__name__})"}
    try:  # 12/21 설명란 통일: 채널 · 계정 설명(chan_explain.py · 이미 모은 제목 · 숫자 · 댓글만 · API 0)
        import chan_explain
        _cm = chan_explain.comments_map(conn)
        _ex = {}
        for c in out.get("channels") or []:
            e = chan_explain.build(c, _cm)
            if e:
                c["explain"] = e
                _ex[c.get("id")] = e
        for it in (out.get("taste_channels") or {}).get("items") or []:
            if it.get("id") in _ex:
                it["explain"] = _ex[it["id"]]
        for it in (out.get("suggest") or {}).get("items") or []:
            e = chan_explain.build_suggest(it)
            if e:
                it["explain"] = e
    except Exception as e:  # noqa: BLE001
        print(f"  · 채널 설명 만들기 실패({type(e).__name__}) — 화면은 그대로")
    try:  # ★★ 이상 TikTok 영상의 음원 → data/taste_audio.json(맥 안 · 음악 팀 씨앗 · 12/8 총괄)
        import taste_audio
        out["taste_audio_counts"] = taste_audio.build(conn, out)
    except Exception:
        pass
    try:  # 외국어 제목 → 한국어(ko_title.py · 미리보기 창 · 이미 옮긴 것만 · 12/8)
        import ko_title
        ko_title.attach(conn, out)
    except Exception:
        pass
    try:  # 설명글이 빈 TikTok 영상(원래 빈 값 · oEmbed · yt-dlp 둘 다) → 대체 제목 '채널명 · 12/4 영상'(12/8 · 총괄 · '(제목 없음)' 방지)
        _title_fallback(out)
    except Exception:
        pass
    try:  # 시간당 조회수 v2(vph.py · 12/8 총괄): 영상 줄마다 vph · vph_avg · age_x · vph_at + 보기 사본 묶음(data/vph_export.json)
        import vph
        vph.ensure(conn)
        out["vph_cover"] = vph.attach(out, conn)
        vph.export(conn)
    except Exception as e:  # noqa: BLE001
        out["vph_cover"] = {"error": type(e).__name__}
    return out


def _title_fallback(out):
    def fb(r, name):
        try:
            _fb(r, name)
        except Exception:
            pass

    def _fb(r, name):
        if not isinstance(r, dict) or (str(r.get("title") or "")).strip():
            return
        d = str(r.get("published") or r.get("first") or "")[:10]
        md = f"{int(d[5:7])}/{int(d[8:10])}" if len(d) == 10 and d[4] == "-" else ""
        nm = (name or "").strip() or "TikTok"
        r["title_fallback"] = f"{nm} · {md} 영상" if md else f"{nm} 영상"
    for c in out.get("channels") or []:
        if c.get("platform") == "tiktok":
            for v in c.get("videos") or []:
                fb(v, c.get("title") or c.get("handle"))
    for blk in ("monthly", "wide"):
        for p, months in (((out.get(blk) or {}).get("data")) or {}).items():
            if p != "tiktok":
                continue
            for rows in (months or {}).values():
                for r in rows or []:
                    if isinstance(r, dict):
                        fb(r, r.get("channel") or (("@" + str(r["author"]).lstrip("@")) if r.get("author") else None))
    rt = (out.get("recs") or {}).get("tiktok")
    for r in rt if isinstance(rt, list) else []:
        if isinstance(r, dict):
            fb(r, r.get("channel"))
