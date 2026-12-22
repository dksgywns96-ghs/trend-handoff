#!/usr/bin/env python3
"""X(트위터) 2주 시험 평가(총괄 지시 · 사용자 승인 2026-12-08) → ops_check/개선제안/X시험_평가.md

회차(market_ext/x_YYYY-MM-DD.json · 없으면 data/market 사본)마다:
- 검색 수 · 저장 수 · fit 상/중/하 비율 · 출처(brief · keyword · ip · tracker · china · core)별 '상' 비율
- 먼저 뜸: X 항목의 IP · 밈 · 태그 이름이 X 날짜 앞 14일 동안은 우리 목록에 없다가
  뒤 7일 안에 TikTok · YouTube · IG 목록(trends.db · data/market · 키워드 랭킹 기록)에 처음 나타난 것 · 며칠 먼저였는지
판정: 저장 중 '상+중' 50% 이상 그리고 '먼저 뜸'이 주 평균 3개 이상 → 계속 추천 · 아니면 접기 추천.
12/22 오전 총괄 예약 작업이 부른다(손으로: python3 keyword_rank/x_pilot_eval.py). 비용 0 · 읽기만.
"""
import json
import re
import sqlite3
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
EXT = ROOT / "market_ext"
REPO = Path.home() / "trend-explain-repo"
MARKET = REPO / "data" / "market"
OUT = ROOT / "ops_check" / "개선제안" / "X시험_평가.md"
X_RE = re.compile(r"x_(\d{4}-\d\d-\d\d)\.json")
BEFORE, AFTER = 14, 7
STOP = {"roblox", "minecraft", "anime", "animation", "meme", "memes", "game", "games", "fyp", "viral", "funny", "edit",
        "art", "music", "video", "shorts", "tiktok", "youtube", "instagram", "story", "etc", "sound"}


def jload(p, default=None):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return default


def norm(t):
    return re.sub(r"[^0-9a-z぀-ヿ一-鿿가-힣]", "", str(t or "").lower())


def rounds():
    fs = {}
    for d in (MARKET, EXT):  # 맥 원본이 있으면 그것을(뒤에 덮음)
        for f in d.glob("x_*.json"):
            m = X_RE.fullmatch(f.name)
            if m:
                fs[m[1]] = f
    out = []
    for day, f in sorted(fs.items()):
        doc = jload(f, {}) or {}
        if isinstance(doc.get("items"), list):
            out.append((day, doc))
    return out


def day_texts():
    """날짜 → 그날 우리 목록(TikTok · YouTube · IG)에 나온 글자 모음(정규화)."""
    by = defaultdict(list)
    db = REPO / "data" / "trends.db"
    if db.exists():
        c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        for d, t, e in c.execute("select date, title, extra from items where platform in ('tiktok','youtube','instagram') "
                                 "and date>=date('now','-90 day')"):
            by[d].append(f"{t} {(e or '')[:400]}")
        c.close()
    for f in MARKET.glob("*.json"):
        m = re.search(r"_(\d{4}-\d\d-\d\d)\.json$", f.name)
        if not m or not f.name.startswith(("vosscore_", "buzzlytics_", "spytrend_", "hypeauditor_")):
            continue
        by[m[1]].append(json.dumps(jload(f, {}), ensure_ascii=False))
    h = jload(REPO / "data" / "keyword_rank" / "history.json", {}) or {}
    for snap in (h.get("snapshots") or []) + (h.get("ip") or []):
        d = str(snap.get("at") or "")[:10]
        if d:
            by[d].append(json.dumps(snap.get("lists") or {}, ensure_ascii=False))
    return {d: norm(" ".join(v)) for d, v in by.items()}


def names_of(it):
    out = []
    for n in re.split(r"[/·,]", str(it.get("ip") or "")):
        out.append(n.strip())
    out += re.findall(r"#([^\s#]+)", str(it.get("text_ko") or ""))
    return [n for n in dict.fromkeys(out) if len(norm(n)) >= 4 and norm(n) not in STOP]


def first_seen(name, xday, texts):
    k = norm(name)
    x = date.fromisoformat(xday)
    before = [d for d in texts if x - timedelta(days=BEFORE) <= date.fromisoformat(d) <= x]
    if any(k in texts[d] for d in before):
        return None  # 이미 우리 목록에 있었음
    after = sorted(d for d in texts if x < date.fromisoformat(d) <= x + timedelta(days=AFTER) and k in texts[d])
    return (date.fromisoformat(after[0]) - x).days if after else None


def brief_names(xday):
    """X 날짜에 쓰이던 이번 주 브리프의 IP · 밈 이름(그 날짜 이전 가장 최근 브리프)."""
    fs = [f for f in MARKET.glob("brief_2*.json") if f.stem.split("_")[-1] <= xday]
    if not fs:
        return []
    b = jload(max(fs), {}) or {}
    out = []
    for s in b.get("sections") or []:
        if s.get("key") not in ("ip", "memes"):
            continue
        for p in s.get("platforms") or []:
            for it in p.get("items") or []:
                for t in (it.get("title"), it.get("title_orig")):
                    t = re.sub(r"\s*\([^)]*\)\s*$", "", str(t or "")).split(" / ")[0].lstrip("#").strip()
                    if len(norm(t)) >= 4 and norm(t) not in STOP:
                        out.append((s["key"], t))
    return list(dict.fromkeys(out))


def pct(a, b):
    return f"{round(100 * a / b)}%" if b else "—"


def main():
    rs = rounds()
    texts = day_texts()
    lines = [f"# X(트위터) 2주 시험 평가", "",
             f"> 만든 때 {datetime.now():%Y-%m-%d %H:%M} · 키워드 세션 `keyword_rank/x_pilot_eval.py` · 회차 {len(rs)}개 · 비용 0", ""]
    tot = Counter()
    src_all = defaultdict(Counter)
    early_all = []
    weeks = defaultdict(int)
    lines += ["## 회차별", "", "| 날짜 | 칸 | 검색 | 저장 | 상 | 중 | 하 | 막힘 |", "|---|---|---|---|---|---|---|---|"]
    detail = []
    also = []  # X에서도 화제: 브리프 IP · 밈 이름이 X 항목(ip · 글 · 찾은 검색어)에 나온 것
    for day, doc in rs:
        for kind, nm in brief_names(day):
            k = norm(nm)
            hits = [it for it in doc.get("items") or []
                    if k in norm(f"{it.get('ip')} {it.get('text_ko')} {it.get('q')} {' '.join(it.get('also_q') or [])}")]
            if hits:
                also.append((day, "IP" if kind == "ip" else "밈", nm, len(hits)))
        items = doc.get("items") or []
        qs = doc.get("queries") or []
        fit = Counter(str(it.get("fit") or "").strip() for it in items)
        qfrom = {str(q.get("q") or "").split(" filter:")[0].strip().lower(): q.get("from") for q in qs}
        for it in items:
            src = qfrom.get(str(it.get("q") or "").split(" filter:")[0].strip().lower()) or "?"
            src_all[src]["n"] += 1
            src_all[src]["상"] += it.get("fit") == "상"
            for n in names_of(it):
                lead = first_seen(n, day, texts)
                if lead:
                    early_all.append((day, n, lead, it.get("url")))
                    weeks[date.fromisoformat(day).isocalendar()[1]] += 1
        tot["q"] += len(qs)
        tot["n"] += len(items)
        for k in ("상", "중", "하"):
            tot[k] += fit[k]
        bl = "있음" if doc.get("blocked") else "없음"
        lines.append(f"| {day} | {doc.get('slot', '')} | {len(qs)} | {len(items)} | {fit['상']} ({pct(fit['상'], len(items))}) | "
                     f"{fit['중']} ({pct(fit['중'], len(items))}) | {fit['하']} ({pct(fit['하'], len(items))}) | {bl} |")
    lines += ["", f"합계: 검색 {tot['q']} · 저장 {tot['n']} · 상 {tot['상']} · 중 {tot['중']} · 하 {tot['하']} · "
                  f"상+중 {pct(tot['상'] + tot['중'], tot['n'])}", ""]
    lines += ["## 출처별 '상' 비율 (어느 우리 자료가 X 에서 쓸모 있었나)", "", "| 출처 | 저장 | 상 | 비율 |", "|---|---|---|---|"]
    names = {"brief": "이번 주 브리프", "keyword": "키워드 랭킹 태그", "ip": "유행 IP", "tracker": "계정 추적",
             "china": "빌리 · 도우인 AI 설명", "core": "기본 축", "?": "알 수 없음"}
    for s, c in sorted(src_all.items(), key=lambda x: -x[1]["n"]):
        lines.append(f"| {names.get(s, s)} | {c['n']} | {c['상']} | {pct(c['상'], c['n'])} |")
    lines += ["", f"## 먼저 뜸 (X 날짜 앞 {BEFORE}일엔 우리 목록에 없다가 뒤 {AFTER}일 안에 처음 나타남)", ""]
    if early_all:
        lines += ["| X 날짜 | 이름 | 며칠 먼저 | X 글 |", "|---|---|---|---|"]
        lines += [f"| {d} | {n} | {l}일 | {u or ''} |" for d, n, l, u in early_all]
    else:
        lines.append("없음(또는 아직 7일이 지나지 않음)")
    lines += ["", "## X에서도 화제 (이번 주 브리프 IP · 밈 이름이 X 저장 항목에 나온 수)", ""]
    if also:
        lines += ["| X 날짜 | 종류 | 이름 | X 항목 수 |", "|---|---|---|---|"]
        lines += [f"| {d} | {k} | {n} | {c} |" for d, k, n, c in also]
        lines.append(f"\n합계 {len(also)}개 이름 · {sum(c for *_, c in also)}개 항목")
    else:
        lines.append("없음")
    nweeks = max(1, len({date.fromisoformat(d).isocalendar()[1] for d, _ in rs}))
    per_week = len(early_all) / nweeks
    good = tot["n"] and (tot["상"] + tot["중"]) / tot["n"] >= 0.5
    verdict = "계속 추천" if good and per_week >= 3 else "접기 추천"
    lines += ["", "## 판정", "",
              f"- 상+중 비율 {pct(tot['상'] + tot['중'], tot['n'])} (기준 50% 이상) → {'통과' if good else '미달'}",
              f"- 먼저 뜸 주 평균 {per_week:.1f}개 (기준 3개 이상 · {nweeks}주) → {'통과' if per_week >= 3 else '미달'}",
              f"- **{verdict}**", ""]
    if not rs:
        lines.insert(4, "> 아직 X 회차 파일이 없어요(market_ext/x_YYYY-MM-DD.json).\n")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{OUT} · 회차 {len(rs)} · 저장 {tot['n']} · 먼저 뜸 {len(early_all)} · {verdict}")
    _ = detail


if __name__ == "__main__":
    main()
