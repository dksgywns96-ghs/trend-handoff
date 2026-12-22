#!/usr/bin/env python3
"""출처마다 '언제 기준 자료인지' 장부(조회수 신뢰도 제안 2 · 총괄 12/8) · 맥 전용 · 비용 0

`data/market/sources_status.json` 하나에 모은다. 대시보드가 '자료 늦음 · 오늘 순위 없음'을 보여 주고,
건강 검진이 놓친 날 · 빠진 나라를 셀 수 있게.
- sources: 출처 이름마다 가장 최근 파일 · read_at(우리가 읽은 시각) · data_through(사이트 기준일) · count ·
  age_h · same_as(예: Vosscore 오늘 = 주간 · 사이트가 같은 목록을 줌) · null_values(못 읽은 숫자 칸 수 · 0 으로 보지 않음).
- days: 최근 14일 동안 파일이 있는 날 · 빠진 날(missed). 출처가 처음 생긴 날부터만 셈 · 오늘은 아직이면 pending.
  주기: Vosscore · Buzzlytics · 빌리빌리 · 도우인 = 매일 · Spytrend = 월 · 목 · HypeAuditor = 월.
- china: 빌리 outside(순위 밖인데 재생 50万 이상 = 놓침 신호) 수 · 도우인 목록별 site_updated_at.
- keyword: 키워드 랭킹 해시태그 마지막 수집 · 나라별 개수 · 빠진 목록(missing) · 다음 수집 예정일.
형식: 루트 `자료형식_data_market.md` 의 sources_status 절.
"""
import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

REPO = Path.home() / "trend-explain-repo"
KST = timezone(timedelta(hours=9))
REL = "data/market/sources_status.json"
DAILY = ("vosscore", "buzzlytics", "bilibili", "douyin", "chartslist", "tt_reread")
WEEKDAYS = {"spytrend": (0, 3), "hypeauditor": (0,), "hypeauditor_tiktok": (0,)}
NAME_RE = re.compile(r"^(?P<name>[a-z_]+?)_(?P<d>\d{4}-\d\d-\d\d)\.json$")
SKIP = ("brief", "hints", "views_check", "x")  # 우리가 만든 파일 · 시험 파일은 출처 아님


def ts(s):
    s = str(s or "").strip()
    if not s or re.fullmatch(r"\d{4}-\d\d-\d\d", s):
        return None  # 날짜만 있으면 시각을 지어내지 않음(읽은 시각 모름)
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00").replace(" ", "T"))
    except ValueError:
        return None
    return (d if d.tzinfo else d.replace(tzinfo=KST)).astimezone(KST)


def iso(d):
    return d.isoformat(timespec="minutes") if d else None


def rel_minutes(text):
    """'5分钟前' · '2小时前' · '刚刚' · '3天前' → 분(모르면 None)."""
    t = str(text or "")
    if "刚刚" in t:
        return 0
    m = re.search(r"(\d+)\s*(分钟|小时|天)前", t)
    return int(m[1]) * {"分钟": 1, "小时": 60, "天": 1440}[m[2]] if m else None


def read_at(obj):
    return ts(obj.get("read_at") or obj.get("fetched_at") or obj.get("collected_at"))


def count_nulls(x, keys=("views", "plays", "likes", "heat")):
    n = 0
    if isinstance(x, dict):
        for k in keys:
            if k in x and x[k] is None:
                n += 1
        for v in x.values():
            n += count_nulls(v, keys)
    elif isinstance(x, list):
        for v in x:
            n += count_nulls(v, keys)
    return n


def items_of(obj):
    if isinstance(obj.get("items"), list):
        return obj["items"]
    n = []
    for k in ("videos", "lists", "reels", "pages"):
        v = obj.get(k)
        if isinstance(v, list):
            n += v
        elif isinstance(v, dict):
            n += [v]
    return n


def data_through(name, obj):
    if name == "spytrend":
        ds = [(obj.get(k) or {}).get("data_through") for k in ("reels", "reels_kr", "hashtags") if isinstance(obj.get(k), dict)]
        ds = [d for d in ds if d]
        return min(ds) if ds else obj.get("data_through")
    return obj.get("data_through")


def douyin_updated(obj):
    """목록마다 사이트 갱신 시각: site_updated_at 이 있으면 그대로 · 없으면 read_at − 'N分钟前'."""
    base = read_at(obj)
    out = {}
    for lst in obj.get("lists") or []:
        if not isinstance(lst, dict):
            continue
        at = ts(lst.get("site_updated_at"))
        if not at:
            mins = rel_minutes(lst.get("site_updated"))
            when = ts(lst.get("read_at")) or base
            at = when - timedelta(minutes=mins) if when and mins is not None else None
        out[lst.get("key") or "?"] = iso(at)
    return out


def keyword_status(repo, today):
    h_path = repo / "data" / "keyword_rank" / "history.json"
    src = (repo / "collect_kr.py").read_text() if (repo / "collect_kr.py").exists() else ""
    m = re.search(r"REGION_TOP\s*=\s*(\{[^}]*\})", src)
    regions = list(json.loads(m[1].replace("'", '"'))) if m else []
    expected = [f"tiktok:{r}" for r in regions] + ["instagram:GLOBAL"]
    ref = re.search(r"REF_DAY\s*=\s*date\((\d+),\s*(\d+),\s*(\d+)\)", src)
    every = re.search(r"EVERY_DAYS\s*=\s*(\d+)", src)
    nxt = None
    if ref and every:
        r0, e = date(*map(int, ref.groups())), int(every[1])
        k = max(0, -(-(today - r0).days // e))
        nxt = (r0 + timedelta(days=k * e)).isoformat()
    try:
        h = json.loads(h_path.read_text())
    except (OSError, ValueError):
        return {"expected": expected, "next_due": nxt, "error": "history 없음"}
    snaps = h.get("snapshots") or []
    last = snaps[-1] if snaps else {}
    got = {k: len(v) for k, v in (last.get("lists") or {}).items()}
    last_seen = {}
    for s in snaps:
        for k, v in (s.get("lists") or {}).items():
            if v:
                last_seen[k] = s.get("at", "")[:10]
    return {"last_at": last.get("at"), "lists": got, "expected": expected,
            "missing": [k for k in expected if k not in got], "marked_missing": last.get("missing") or [],
            "last_seen": {k: last_seen.get(k) for k in expected}, "next_due": nxt}


def fetch_errors():
    """맥에서 직접 읽는 출처의 마지막 실패(지금은 chartslist · 지난 파일은 그대로 둠). 실패가 성공보다 늦을 때만."""
    p = Path(__file__).resolve().parent / "history" / "chartslist_status.json"
    try:
        st = json.loads(p.read_text())
    except (OSError, ValueError):
        return {}
    return {k: {"error": v.get("error"), "error_at": v.get("error_at"), "last_ok": v.get("ok_at")}
            for k, v in st.items() if v.get("error")}


def build(repo=REPO, now=None):
    """→ (상대 경로, 바뀌었는지). 만든 시각 · age 만 바뀐 것은 쓰지 않는다."""
    now = now or datetime.now(KST)
    today = now.date()
    market = repo / "data" / "market"
    files = {}
    for f in market.glob("*_*.json"):
        m = NAME_RE.match(f.name)
        if m and not m["name"].startswith(SKIP) and not m["name"].startswith("month"):
            files.setdefault(m["name"], []).append((m["d"], f))
    sources, days = {}, {}
    for name, lst in sorted(files.items()):
        lst.sort()
        d, f = lst[-1]
        try:
            obj = json.loads(f.read_text())
        except (OSError, ValueError):
            sources[name] = {"file": f.name, "error": "읽기 실패"}
            continue
        ra = read_at(obj)
        raw = obj.get("read_at") or obj.get("fetched_at") or obj.get("collected_at")
        ent = {"file": f.name, "date": d, "read_at": iso(ra), "data_through": data_through(name, obj),
               "count": len(items_of(obj)), "age_h": round((now - ra).total_seconds() / 3600, 1) if ra else None,
               "null_values": count_nulls(obj)}
        if raw and not ra:
            ent["read_at_note"] = "파일에 날짜만 있어 읽은 시각 모름"
        if name.startswith("vosscore_") and name.endswith("_daily"):
            wk = sorted(market.glob(name.replace("_daily", "_weekly") + f"_{d}.json"))
            try:
                w = json.loads(wk[-1].read_text()) if wk else {}
            except (OSError, ValueError):
                w = {}
            ids = lambda o: [x.get("id") for x in o.get("items") or []]  # noqa: E731
            if w and set(ids(obj)) <= set(ids(w)) and ids(obj):
                ent["same_as"] = name.replace("_daily", "_weekly")
        if name == "bilibili":
            ent["outside"] = len(obj.get("outside") or [])  # 순위 밖 놓침 신호(12/9~)
        if name == "douyin":
            ent["site_updated_at"] = douyin_updated(obj)
        sources[name] = ent
        # 놓친 날
        base = name.split("_")[0]
        wd = WEEKDAYS.get(name) or WEEKDAYS.get(base)
        if base in DAILY or wd:
            have = {x[0] for x in lst}
            first = date.fromisoformat(lst[0][0])
            exp = [first + timedelta(days=i) for i in range((today - first).days + 1)]
            exp = [x for x in exp if (wd is None or x.weekday() in wd) and x >= today - timedelta(days=13)]
            missed = [x.isoformat() for x in exp if x.isoformat() not in have and x != today]
            days[name] = {"have": sorted(h for h in have if h >= (today - timedelta(days=13)).isoformat()),
                          "missed": missed,
                          "today": "ok" if today.isoformat() in have else ("pending" if today in exp else "not_due")}
    doc = {"generated": now.isoformat(timespec="seconds"), "sources": sources, "days": days,
           "keyword": keyword_status(repo, today), "fetch_errors": fetch_errors()}
    out = repo / REL
    try:
        old = json.loads(out.read_text())
    except (OSError, ValueError):
        old = {}

    def strip(o):
        o = json.loads(json.dumps(o, ensure_ascii=False))
        o.pop("generated", None)
        for v in (o.get("sources") or {}).values():
            v.pop("age_h", None)
        return o
    if strip(old) == strip(doc):
        return REL, False
    out.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n")
    return REL, True


if __name__ == "__main__":
    import sys
    if "--dry" in sys.argv:
        o = REPO / REL
        b = o.read_text() if o.exists() else None
        print(build())
        print(o.read_text()[:3000])
        if b is None:
            o.unlink()
        else:
            o.write_text(b)
    else:
        print(build())
