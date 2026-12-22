"""통합 사이트(📈 트렌드 랭킹) 시험판 v2 데이터 묶음 만들기 — 통합 2단계.

build.py 가 부른다. 암호화 키(SITE_PASSWORD)가 있을 때만 만든다(평문 데이터를 올리지 않기 위해).
결과: site/<ACCESS_PATH>/v2/index.html 과 site/<ACCESS_PATH>/data/v2.enc (gzip → AES-GCM, 키·salt 는 data/lock.json 과 같음)

묶음 내용
- meta      : 대시보드 meta(수집 상태 · 날짜 · 다음 TikTok 수집)
- lists     : YouTube 키워드·음원·영상, TikTok 음원·영상 — 날짜 × 국가(ALL 포함)별 순위(대시보드 trends() 그대로)
- snapshots : TikTok 해시태그 + Instagram — 키워드 랭킹 history.json 의 스냅샷 + 대시보드 DB 의 TikTok 해시태그를
              날짜마다 한 스냅샷으로 합침(같은 날 같은 나라는 더 긴 목록)
- ip        : 유행 IP(게임·엔터 7·30·90일) — history.json 그대로
- dict · filters : rules/ip_dict.json · rules/filters.json
- explain   : data/explain.json (맥이 만드는 AI 설명)
- generic   : rules/generic_tags.json (밈 · IP 판정에서 빼는 범용 태그 · 순위표에서는 '범용' 표시만)
- dict 별칭 : rules/ip_aliases.json (wiki_ip.py 가 위키데이터에서 찾은 여러 언어 이름)을 IP 사전 키에 더함
- wiki      : data/wiki_pageviews.json (IP 위키백과 최근 14일 조회수 · wiki_ip.py)
- crosscheck: data/crosscheck/*.json (키워드 랭킹 세션의 crosscheck.py · 공식 무료 출처) — 화면의 "✔ n곳 확인"
- ip_explain: data/ip_explain.json (유행 IP AI 분석 · 맥 설명 작업이 만듦 · 워크플로는 읽기만)
- roblox    : data/roblox_trend.json (Roblox 게임 등장 수 · 우리 자료만 · roblox_trend.py)
- ig_pred   : data/keyword_rank/ig_predictions.json ("곧 인스타로 올 유행" 예측 기록과 적중 · collect_kr.py)
키워드 랭킹 원본(keyword_rank/)은 읽기만 하고, 저장소에 복사한 data/keyword_rank/history.json 을 쓴다.
"""
import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent
KR_HISTORY = ROOT / "data" / "keyword_rank" / "history.json"
EXPLAIN = ROOT / "data" / "explain.json"
RULES = ROOT / "rules"
WIKI_VIEWS = ROOT / "data" / "wiki_pageviews.json"
LIST_KINDS = {"youtube": ["keyword", "sound", "video", "week", "shorts"], "tiktok": ["sound", "video"]}



def _tracker_at():
    """맥 설명 작업이 올리는 data/roblox_tracker_rows.json 의 fetched_at (화면의 "맥 자료 없음 · 오래됨" 표시용). 없으면 None."""
    d = _load(ROOT / "data" / "roblox_tracker_rows.json", None)
    if not isinstance(d, dict):
        return None
    return d.get("fetched_at") or "unknown"

def _num(v):
    """history.json 일부 값이 문자열("1")로 들어 있어 숫자로 바꾼다."""
    if v is None or v == "":
        return None
    try:
        f = float(v)
        return int(f) if f.is_integer() else f
    except (TypeError, ValueError):
        return None


def _load(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def _clean_rows(rows):
    out = []
    for i, r in enumerate(sorted(rows, key=lambda r: _num(r.get("rank")) or 999), 1):
        r = dict(r)
        r["rank"] = i  # 순번이 빠진 적이 있어 1부터 다시 매김(키워드 랭킹과 같음)
        for k in ("posts", "views"):
            if k in r:
                r[k] = _num(r[k])
        out.append(r)
    return out


def _db_hashtag_lists(conn):
    """대시보드 DB 의 TikTok 해시태그를 키워드 랭킹 줄 형식으로: {date: {"tiktok:US": rows}}"""
    out = {}
    for r in conn.execute(
            "SELECT date, region, rank, title, url, extra FROM items WHERE platform='tiktok' AND kind='keyword'"
            " ORDER BY date, region, rank"):
        e = json.loads(r["extra"] or "{}")
        title = r["title"] if r["title"].startswith("#") else "#" + r["title"]
        row = {"rank": r["rank"], "key": title.lstrip("#").lower(), "title": title, "url": r["url"],
               "posts": _num(e.get("posts")), "views": _num(e.get("views"))}
        for k in ("spark", "stage", "industry", "creators"):
            if e.get(k):
                row[k] = e[k]
        out.setdefault(r["date"], {}).setdefault(f"tiktok:{r['region']}", []).append(row)
    return out


def merged_snapshots(conn, history):
    """날짜마다 스냅샷 하나. 키워드 랭킹 스냅샷이 기본이고, 대시보드 목록은 없거나 더 길 때 넣는다."""
    by_day = {}
    for s in sorted(history.get("snapshots", []), key=lambda s: s["at"]):
        d = s["at"][:10]
        cur = by_day.setdefault(d, {"at": s["at"], "lists": {}, "src": {}})
        cur["at"] = s["at"]
        for name, rows in (s.get("lists") or {}).items():
            cur["lists"][name] = _clean_rows(rows)
            cur["src"][name] = "keyword_rank"
        if s.get("missing"):
            cur["missing"] = s["missing"]
    for d, lists in _db_hashtag_lists(conn).items():
        cur = by_day.setdefault(d, {"at": f"{d}T09:15:00+09:00", "lists": {}, "src": {}})
        for name, rows in lists.items():
            if len(rows) > len(cur["lists"].get(name, [])):
                cur["lists"][name] = rows
                cur["src"][name] = "dashboard"
    return [by_day[d] for d in sorted(by_day)]


def _norm(s):  # 화면(v2.html)의 norm 과 같게: 소문자 · 띄어쓰기와 기호 # _ - : ' ’ . 빼기
    return re.sub(r"[#\s_\-:'’.]", "", str(s).lower())


def with_aliases(dictionary, aliases, generic):
    """위키데이터 별칭을 IP 사전 키에 더한다. 잘못 걸리기 쉬운 것은 뺀다:
    영문 4자 이하(Sky · DQ · ROV 등) · 두 IP 에 함께 있는 별칭 · 범용 태그 · 사전 다른 IP 의 키와 겹치는 것."""
    gen = {_norm(g) for g in generic}
    own = {d["name"]: {_norm(k.lstrip("=")) for k in d["keys"]} for d in dictionary}
    cand = {}
    for d in dictionary:
        e = aliases.get(d["name"]) or {}
        if not e.get("qid"):
            continue
        skip = {_norm(n) for n in e.get("skip") or []}  # 사람이 직접 뺀 별칭 (ip_aliases.json 의 "skip")
        cand[d["name"]] = {_norm(n) for n in e.get("names") or [] if _norm(n) and _norm(n) not in skip}
    count = Counter(a for names in cand.values() for a in names)
    out = []
    for d in dictionary:
        others = set().union(*(v for k, v in own.items() if k != d["name"]))
        add = sorted(a for a in cand.get(d["name"], ()) if count[a] == 1 and a not in gen and a not in others
                     and a not in own[d["name"]] and (len(a) >= 5 or re.search(r"[^\x00-\x7f]", a)))
        out.append({**d, "keys": d["keys"] + add, "alias": add} if add else d)
    return out


def bundle(conn, meta, trends):
    history = _load(KR_HISTORY, {"snapshots": [], "ip": []})
    gen_file = _load(RULES / "generic_tags.json", {})
    generic = gen_file.get("tags", [])
    lists = {}
    for p, kinds in LIST_KINDS.items():
        for k in kinds:
            dates = [r[0] for r in conn.execute(
                "SELECT DISTINCT date FROM items WHERE platform=? AND kind=? ORDER BY date DESC", (p, k))]
            for d in dates:
                regions = [r[0] for r in conn.execute(
                    "SELECT DISTINCT region FROM items WHERE platform=? AND kind=? AND date=? ORDER BY region", (p, k, d))]
                for region in ["ALL"] + regions:
                    lists.setdefault(p, {}).setdefault(k, {}).setdefault(d, {})[region] = trends(conn, p, k, d, region)
    ip = []
    for e in history.get("ip", []):
        ip.append({"at": e["at"], "period": str(e["period"]),
                   "lists": {n: _clean_rows(rows) for n, rows in (e.get("lists") or {}).items()}})
    return {
        "meta": meta,
        "lists": lists,
        "snapshots": merged_snapshots(conn, history),
        "ip": ip,
        "dict": with_aliases(_load(RULES / "ip_dict.json", []), _load(RULES / "ip_aliases.json", {}), generic),
        "generic": generic,
        "generic_patterns": gen_file.get("patterns", []),
        "wiki": _load(WIKI_VIEWS, {}),
        "crosscheck": [_load(p, {}) for p in sorted((ROOT / "data" / "crosscheck").glob("*.json"))],
        "roblox": _load(ROOT / "data" / "roblox_trend.json", {}),
        "ip_explain": _load(ROOT / "data" / "ip_explain.json", {}),
        "roblox_tracker_at": _tracker_at(),
        "ig_pred": _load(ROOT / "data" / "keyword_rank" / "ig_predictions.json", {}).get("predictions", []),
        "filters": _load(RULES / "filters.json", {}),
        "explain": _load(EXPLAIN, {}),
    }
