#!/usr/bin/env python3
"""X(트위터) 시험 검색어 만들기(총괄 지시 · 사용자 승인 2026-12-08 · 2주 시험).

비서 1이 월 · 목 9시(놓치면 13시) X 검색에 쓸 검색어를 우리 자료에서 뽑아
루트 `market_ext/x_검색어_YYYY-MM-DD.json` 에 둔다(맥 전용 · 올리지 않음 · 읽는 법은 market_ext/x_읽는법.md).
- 출처(한 출처 최대 4개 · 섞어서 15~20개):
  brief = 이번 주 브리프 IP · 밈 · 음원 · 영상 주제 / keyword = 키워드 랭킹 TikTok · IG 상위 태그(일반 태그 빼기) /
  ip = 유행 IP US · JP / tracker = 계정 추적 학습 칸 · 취향 태그 · 적힌 X 주소(from:) /
  china = 빌리 · 도우인 AI 설명에 자주 나온 게임 · 애니 IP / core = 기본 축 2~3개(회차마다 돌려 씀)
- 지난 회차에 쓴 검색어는 뒤로 보낸다.
- market_upload.py 가 30분마다 부른다: 오늘 · 내일이 시험 날인데 파일이 없으면 만든다(할 일 없으면 바로 끝).
비용 0 · API 0(이 맥의 파일만 읽음).
"""
import json
import re
import sqlite3
import sys
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
EXT = ROOT / "market_ext"
REPO = Path.home() / "trend-explain-repo"
MARKET = REPO / "data" / "market"
TRACKER = ROOT / "account_tracker" / "data" / "tracker.db"
TASTE = ROOT / "account_tracker" / "taste_profile.json"
PILOT = {"2026-12-10", "2026-12-14", "2026-12-17", "2026-12-21"}
PER_SOURCE = 4
TOTAL = 18
CORE = ["roblox animation", "roblox meme", "ロブロックス", "ロブロックス アニメ", "minecraft animation", "roblox story"]
ORDER = ["brief", "keyword", "ip", "china", "tracker", "core"]
EXTRA_GENERIC = {"funny", "meme", "memes", "edit", "fyp", "viral", "foryou", "explore", "reels", "comedy", "love", "cute",
                 "christmas", "december", "wrapped", "spotifywrapped", "spotify", "tiktokshop", "animation", "anime", "cat",
                 "dog", "art", "drawing", "music", "dance", "trend", "challenge", "リミックス", "remix"}
sys.path.insert(0, str(HERE))
# 방향 닻(총괄 검토 12/8): core 가 아닌 검색어 뒤에 붙여 연예 · 뉴스 잡음을 줄임
ANCHOR_EN = "(animation OR animated OR roblox OR minecraft OR meme OR fanart OR animatic OR gameplay)"
ANCHOR_JP = "(アニメ OR ロブロックス OR マイクラ OR ミーム OR 手描き)"
# 빼기: 코인 · 토큰 / 리얼리티 · 연예 예능 / 계절 공예 · 생활 태그
BLOCK = re.compile(r"token|coin|crypto|nft|bitcoin|memecoin|love ?is ?blind|bachelor|survivor|realityshow|reality ?tv|"
                   r"kardashian|elfontheshelf|advent|holidayhaul|tiktokshop|lunchinmycity|thanksgiving|blackfriday|"
                   r"spotifywrapped|wrapped|vlogmas|giftguide|haul|recipe|outfit|grwm", re.I)
FIELD = re.compile(r"roblox|robux|anime|animat|cartoon|minecraft|brookhaven|blox|fnaf|poppy|playtime|digitalcircus|"
                   r"sonic|pokemon|mario|zelda|gameplay|game|gaming|fanart|oc\b|meme|animatic|3d|"
                   r"アニメ|ロブロックス|マイクラ|ゲーム|ミーム|手描き", re.I)
GOOD_CATS = {"게임", "애니·만화", "캐릭터·완구"}


def jload(p, default=None):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return default


def generic():
    g = (jload(REPO / "rules" / "generic_tags.json", {}) or {}).get("tags", [])
    return {str(x).lower() for x in g} | EXTRA_GENERIC


def clean(t):
    t = re.sub(r"\s*\([^)]*\)\s*$", "", str(t or "")).strip()  # '100 days (100일 생존 시리즈)' → '100 days'
    t = t.split(" / ")[0].split(" — ")[0].strip()
    return t[:40]


def latin_or_jp(t):
    return bool(re.search(r"[A-Za-z぀-ヿ]", t or ""))


def src_brief():
    fs = sorted(MARKET.glob("brief_2*.json"))
    if not fs:
        return []
    b = jload(fs[-1], {}) or {}
    out = []
    try:
        import weekly_brief
        find = weekly_brief.ip_finder()[0]
    except Exception:  # noqa: BLE001
        find = None
    sec = {s.get("key"): s for s in b.get("sections") or []}
    groups = []
    for key, mf, why in (("ip", 1000, "이번 주 브리프 IP"), ("memes", 300, "이번 주 브리프 밈"),
                         ("sounds", 300, "이번 주 브리프 음원"), ("videos", 1000, "이번 주 브리프 영상 주제")):
        out = []
        groups.append(out)
        for p in (sec.get(key) or {}).get("platforms") or []:
            if p.get("platform") == "china" and key != "ip":
                continue  # 중국 밈 · 영상은 한국어로 옮긴 이름이라 X 검색에 안 맞음
            for it in p.get("items") or []:
                if key == "videos":
                    names = find(it.get("title")) if find else []
                    for n in names[:1]:
                        out.append((n, mf, why))
                    continue
                t = clean(it.get("title"))
                if not latin_or_jp(t) and str(it.get("title_orig") or "").startswith("#"):
                    t = clean(it["title_orig"])  # '약사의 혼잣말' → '#theapothecarydiaries'
                if key == "memes":
                    t = t.lstrip("#")
                if t and latin_or_jp(t):
                    out.append((t, mf, why))
    mixed = []  # IP · 밈 · 음원 · 영상을 돌아가며
    for i in range(max((len(g) for g in groups), default=0)):
        mixed += [g[i] for g in groups if i < len(g)]
    return mixed


def src_keyword(gen):
    h = jload(REPO / "data" / "keyword_rank" / "history.json", {}) or {}
    snaps = h.get("snapshots") or []
    if not snaps:
        return []
    best = {}
    for k, items in (snaps[-1].get("lists") or {}).items():
        for it in items:
            t = str(it.get("key") or it.get("title") or "").lstrip("#").lower()
            if t and t not in gen and not t.isdigit() and len(t) > 2:
                best[t] = min(best.get(t, 99), it.get("rank") or 99)
    # 우리 분야(취향 태그 · IP 사전에 걸리는 것)를 먼저, 그다음 순위 — 날씨 · 스포츠 같은 뉴스 태그는 뒤로
    taste = {str(k).lower() for k in ((jload(TASTE, {}) or {}).get("tags") or {})}
    try:
        import weekly_brief
        find = weekly_brief.ip_finder()[0]
    except Exception:  # noqa: BLE001
        find = lambda *a: []  # noqa: E731
    rel = lambda t: 0 if (t in taste or find(t)) else 1  # noqa: E731
    return [("#" + t, 300, "키워드 랭킹 상위 태그" + (" · 우리 분야" if not rel(t) else ""))
            for t, _ in sorted(best.items(), key=lambda x: (rel(x[0]), x[1]))]


def src_ip(gen):
    h = jload(REPO / "data" / "keyword_rank" / "history.json", {}) or {}
    ips = h.get("ip") or []
    if not ips:
        return []
    best = {}
    for k, items in (ips[-1].get("lists") or {}).items():
        for it in items:
            t = str(it.get("key") or it.get("title") or "").lstrip("#").lower()
            if t and t not in gen:  # 게임 목록을 먼저(순위 + 0 · 그 밖 + 50)
                best[t] = min(best.get(t, 999), (it.get("rank") or 99) + (0 if "Gaming" in k else 50))
    return [("#" + t, 1000, "유행 IP(US · JP)") for t, _ in sorted(best.items(), key=lambda x: x[1])]


def src_tracker(gen):
    out = []
    if TRACKER.exists():
        try:
            c = sqlite3.connect(f"file:{TRACKER}?mode=ro", uri=True)
            for (name, url, msg) in c.execute("select name, url, msg from learn_log where own=0 order by at desc limit 30"):
                for m in re.findall(r"(?:x|twitter)\.com/([A-Za-z0-9_]{2,15})\b", f"{url} {msg}"):
                    out.append((f"from:{m}", 100, "계정 추적 학습 칸 X 주소"))
                if name and latin_or_jp(name):
                    out.append((clean(name), 300, "계정 추적 학습 칸 계정"))
            c.close()
        except sqlite3.Error:
            pass
    t = jload(TASTE, {}) or {}
    for tag, _w in sorted((t.get("tags") or {}).items(), key=lambda x: -x[1]):
        tag = str(tag).lower()
        if tag in gen or not latin_or_jp(tag) or tag in {"roblox", "minecraft", "robloxanimation"}:
            continue
        out.append(("#" + tag, 300, "우리 취향(계정 추적 taste_profile)"))
    return out


def src_china():
    d = (jload(MARKET / "china_explain.json", {}) or {}).get("items") or {}
    try:
        import weekly_brief
        find, cats = weekly_brief.ip_finder()
    except Exception:  # noqa: BLE001
        return []
    cnt = Counter()
    for v in d.values():
        for n in find(v.get("ko_title"), v.get("what"), v.get("context")):
            if cats.get(n) in ("게임", "애니·만화", None):
                cnt[n] += 1
    return [(clean(n), 1000, f"빌리 · 도우인 AI 설명 {k}번") for n, k in cnt.most_common(12) if k >= 2 and latin_or_jp(clean(n))]


def src_core(day):
    i = day.toordinal() % len(CORE)
    picks = [CORE[i], CORE[(i + 2) % len(CORE)], CORE[(i + 4) % len(CORE)]]
    return [(t, 1000 if latin_or_jp(t) and not re.search(r"[぀-ヿ]", t) else 300, "기본 축") for t in picks]


def used_before(day):
    """지난 회차 검색어(검색어 파일 + 비서가 실제로 쓴 x_ 파일의 queries)."""
    used = set()
    for f in EXT.glob("x_*.json"):
        m = re.search(r"(\d{4}-\d\d-\d\d)", f.name)
        if not m or m[1] >= day.isoformat():
            continue
        d = jload(f, {}) or {}
        for q in d.get("queries") or []:
            used.add(str(q.get("term") or q.get("q") or "").split(" filter:")[0].strip().lower())
    return used


def norm(t):
    return re.sub(r"[^0-9a-z\u3040-\u30ff\u4e00-\u9fff]", "", str(t).lower())


def is_jp(t):
    return bool(re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", t)) and not re.search(r"[A-Za-z]{3}", t)


def prio(term, cats_of):
    """0 = 우리 분야(로블록스 · 애니 · 게임 · 캐릭터 IP) · 1 = 그 밖."""
    t = term.lstrip("#")
    if FIELD.search(t):
        return 0
    return 0 if any(c in GOOD_CATS for c in cats_of(t)) else 1


def make(day):
    gen = generic()
    try:
        import weekly_brief
        find, cats = weekly_brief.ip_finder()
        cats_of = lambda t: [cats.get(n) for n in find(t)]  # noqa: E731
    except Exception:  # noqa: BLE001
        cats_of = lambda t: []  # noqa: E731
    since = (day - timedelta(days=7)).isoformat()
    srcs = {"brief": src_brief(), "keyword": src_keyword(gen), "ip": src_ip(gen), "china": src_china(),
            "tracker": src_tracker(gen), "core": src_core(day)}
    for k in ORDER:  # 빼기 규칙 → 우리 분야 먼저(같은 출처 안에서 원래 순서 유지)
        if k == "core":
            continue
        lst = [x for x in srcs[k] if not BLOCK.search(x[0].replace(" ", "")) and not BLOCK.search(x[0])]
        srcs[k] = sorted(lst, key=lambda x: prio(x[0], cats_of))
        if k in ("keyword", "tracker"):  # 태그 출처는 우리 분야만(날씨 · 스포츠 · 뉴스 태그 빼기)
            srcs[k] = [x for x in srcs[k] if prio(x[0], cats_of) == 0]
    used = used_before(day)
    seen, picked = set(), {k: [] for k in ORDER}
    for k in ORDER:
        fresh = [x for x in srcs[k] if x[0].lower() not in used]
        old = [x for x in srcs[k] if x[0].lower() in used]
        for term, mf, why in fresh + old:
            key = norm(term)
            if key in seen or len(picked[k]) >= (3 if k == "core" else PER_SOURCE):
                continue
            seen.add(key)
            picked[k].append((term, mf, why, term.lower() in used))
    rows = []
    for i in range(PER_SOURCE):  # 출처를 돌아가며 섞기
        for k in ORDER:
            if i < len(picked[k]):
                rows.append((k, *picked[k][i]))
    rows.sort(key=lambda r: r[4])  # 지난 회차에 쓴 것은 뒤로(안정 정렬)
    rows = rows[:TOTAL]
    out = []
    from urllib.parse import quote
    for n, (k, term, mf, why, was) in enumerate(rows, 1):
        mf = 100 if term.startswith("from:") else mf
        anchor = "" if k == "core" or term.startswith("from:") else (" " + (ANCHOR_JP if is_jp(term) else ANCHOR_EN))
        q = f"{term}{anchor} filter:media -filter:replies since:{since} min_faves:{mf}"
        out.append({"rank": n, "q": q, "term": term, "from": k, "min_faves": mf, "why": why, "used_before": was,
                    "url": "https://x.com/search?q=" + quote(q) + "&f=top"})
    return {"date": day.isoformat(), "made_at": datetime.now().isoformat(timespec="seconds"),
            "note": "키워드 세션 x_queries.py · q 를 그대로 검색(방향 닻 포함) · 위에서부터 쓰기 · 한 회차 최대 15번 검색 · 읽는 법 market_ext/x_읽는법.md",
            "counts": {k: len(srcs[k]) for k in ORDER}, "queries": out}


def write(day, force=False):
    out = EXT / f"x_검색어_{day.isoformat()}.json"
    if out.exists() and not force:
        return None
    doc = make(day)
    tmp = out.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(out)
    return out


def due(log=print):
    """오늘 · 내일이 시험 날(월 · 목)이고 파일이 없으면 만든다(market_upload 가 30분마다 부름)."""
    made = []
    for d in (date.today(), date.today() + timedelta(days=1)):
        if d.isoformat() in PILOT:
            p = write(d)
            if p:
                made.append(p.name)
    if made:
        log(f"X 검색어 만듦: {', '.join(made)}")
    return made


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", help="YYYY-MM-DD(기본: 다음 시험 날)")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    d = date.fromisoformat(a.date) if a.date else min((date.fromisoformat(x) for x in PILOT if x >= date.today().isoformat()),
                                                       default=date.today())
    if a.dry:
        print(json.dumps(make(d), ensure_ascii=False, indent=1))
    else:
        print(write(d, force=a.force) or "이미 있음(--force 로 다시)")
