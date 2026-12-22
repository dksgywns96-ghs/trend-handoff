"""🏠 '같이 뜨는 것' 개조 자료(총괄 12/14): 평소 대비 급상승 IP + 사전 밖 신규 후보. 비용 0 · API 0 · 파일 읽기만.
→ data/market/ip_surge.json (IP 별 이번 주 건수 · 기준선 · 급상승) · data/market/ip_new_candidates.json (주 1회)
기준선: 직전 BASE_WEEKS 주의 '표본 점유율' 평균(표본 총수가 MIN_TOTAL 미만인 주는 뺌) → 표본 크기가 달라도 견줄 수 있음.
YouTube = 추적 계정 업로드(올린 날 기준 · 한 출처라 주마다 견줌) · TikTok/Instagram = 우리 수집 목록(목록에 오른 날 기준)."""
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import weekly_brief as W  # noqa: E402

OUT = W.REPO / "data" / "market"
BASE_WEEKS = 4
MIN_TOTAL = 30


def jdump(p, o):
    """내용이 같으면(날짜 칸만 다르면) 쓰지 않음 → 하루 한 번씩 배포가 일어나지 않게. 바뀌어 썼으면 True."""
    try:
        old = json.loads(p.read_text(encoding="utf-8"))
        if {k: v for k, v in old.items() if k != "updated"} == {k: v for k, v in o.items() if k != "updated"}:
            return False
    except (OSError, ValueError):
        pass
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(o, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    tmp.replace(p)
    return True


def week_of(today, d):
    """날짜 문자열 → 0(이번 주 = 오늘 전 7일) · 1(지난주) …"""
    try:
        x = date.fromisoformat(str(d)[:10])
    except ValueError:
        return None
    k = (today - x).days // 7 if x <= today else None
    return k if k is not None and 0 <= k <= BASE_WEEKS else None


def sources(today):
    """플랫폼 → [(주 번호, id, [제목들])]"""
    since = today - timedelta(days=7 * (BASE_WEEKS + 1))
    out = {}
    yt = []
    for vid, ttl, own, pub in W.tracker_uploads(since):
        k = week_of(today, pub)
        if k is not None and not own:
            yt.append((k, "yt" + vid, [ttl]))
    out["youtube"] = yt
    tt = []
    trows = W.db_rows("tiktok", ["keyword", "video"], since)
    anchor = date.fromisoformat(max((r["date"] for r in trows), default=today.isoformat())[:10])  # TikTok 수집이 며칠 늦으면 마지막 수집일 기준
    for r in trows:
        k = week_of(anchor, r["date"])
        tops = [t.get("title") for t in (r["ex"].get("top_videos") or []) if isinstance(t, dict)]
        if k is not None:
            tt.append((k, r["kind"] + r["external_id"], [r["title"]] + tops))
    out["tiktok"] = tt
    return out


def dated_items(today, weeks=8):
    """플랫폼 → [(날짜, id, [제목])] — 월요일 기준 주별 건수(ip_counts.json)용."""
    since = today - timedelta(days=7 * weeks)
    out = {"youtube": [(str(pub)[:10], "yt" + vid, [ttl]) for vid, ttl, own, pub in W.tracker_uploads(since) if not own],
           "tiktok": [(r["date"], r["kind"] + r["external_id"], [r["title"]] + [t.get("title") for t in (r["ex"].get("top_videos") or []) if isinstance(t, dict)])
                      for r in W.db_rows("tiktok", ["keyword", "video"], since)]}
    return out


def ip_counts(today, weeks=5):
    """data/market/ip_counts.json = history/ip_counts.json 와 같은 모양 {weeks:{월요일:{플랫폼:{total, counts}}}}.
    한 주 = 그 월요일 앞 7일. 최근 weeks 개를 새로 계산해 덮고, 더 오래된 주는 지우지 않음. 되짚기 = 옛 DB · 추적 자료로 같은 방식."""
    find, _ = W.ip_finder()
    mon = today - timedelta(days=today.weekday())
    data = dated_items(today, weeks + 2)
    p = OUT / "ip_counts.json"
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        doc = {}
    wk = doc.setdefault("weeks", {})
    for k in range(weeks):
        m = mon - timedelta(days=7 * k)
        lo, hi = (m - timedelta(days=7)).isoformat(), m.isoformat()
        for plat, items in data.items():
            ids, cnt = set(), defaultdict(set)
            for d, i, titles in items:
                if lo <= d < hi:
                    ids.add(i)
                    for nm in find(*titles):
                        cnt[nm].add(i)
            if ids:
                wk.setdefault(m.isoformat(), {})[plat] = {"total": len(ids), "counts": {n: len(v) for n, v in sorted(cnt.items(), key=lambda kv: -len(kv[1]))}}
    doc["note"] = "주 = 그 날짜(월요일) 앞 7일 · 플랫폼별 {total(표본 수), counts{IP이름:줄 수}} · YouTube = 추적 계정 업로드(올린 날) · TikTok = 우리 수집 목록(수집일). 과거 주는 지우지 않아요."
    doc["updated"] = today.isoformat()
    return ["data/market/ip_counts.json"] if jdump(p, doc) else []


def surge(today):
    find, cat = W.ip_finder()
    res = {}
    src = sources(today)
    for plat, items in src.items():
        per = defaultdict(lambda: defaultdict(set))  # 주 → IP → ids
        tot = defaultdict(set)
        for k, i, titles in items:
            tot[k].add(i)
            for nm in find(*titles):
                per[k][nm].add(i)
        totals = {k: len(v) for k, v in tot.items()}
        base_weeks = [k for k in range(1, BASE_WEEKS + 1) if totals.get(k, 0) >= MIN_TOTAL]
        now_total = totals.get(0, 0)
        rows = []
        for nm, ids in per.get(0, {}).items():
            n = len(ids)
            shares = [100 * len(per[k].get(nm, ())) / totals[k] for k in base_weeks]
            base = round(sum(shares) / len(shares), 2) if shares else None
            share = round(100 * n / now_total, 2) if now_total else None
            exp = (base / 100 * now_total) if base is not None else None  # 평소 같으면 나왔을 건수
            rows.append({"name": nm, "cat": cat.get(nm), "n": n, "share": share, "base_share": base,
                         "expected_n": round(exp, 1) if exp is not None else None,
                         "delta_n": round(n - exp, 1) if exp is not None else None,
                         "ratio": round((n + 1) / (exp + 1), 2) if exp is not None else None,
                         "weeks_seen": sum(1 for k in base_weeks if per[k].get(nm)), "new": bool(base_weeks) and not any(per[k].get(nm) for k in base_weeks)})
        rows.sort(key=lambda r: (-(r["delta_n"] if r["delta_n"] is not None else -9999), -r["n"]))
        res[plat] = {"sample_total": now_total, "base_weeks": len(base_weeks), "base_total_avg": round(sum(totals[k] for k in base_weeks) / len(base_weeks)) if base_weeks else None,
                     "comparable": bool(base_weeks) and now_total >= MIN_TOTAL, "rows": rows[:40]}
    doc = {"updated": today.isoformat(), "kind": "ip_surge",
           "note": "급상승 = 이번 주 건수 − (직전 4주 평균 점유율 × 이번 주 표본 수). 표본 크기가 달라도 견주도록 점유율로 보정. comparable=false 면 기준선 주가 없거나 표본이 작아요. ratio=(n+1)/(평소 건수+1).",
           "platforms": res}
    doc["_wrote"] = jdump(OUT / "ip_surge.json", {k: v for k, v in doc.items()})
    return doc


STOP = set("""the and for with this that from your you are was were have has not but all new official video music trailer live full part
ep episode season shorts short viral fyp foryou foryoupage trending trend tiktok youtube instagram reels reel follow like share subscribe
how what why who when where best top most more very just about into over out one two
funny christmas comment comments made couple love december january art winter holiday holidays happy merry xmas gift gifts day days night
morning today tonight life family friends friend baby dog cat dogs cats food recipe cooking dance dancing song songs edit edits challenge
fashion beauty makeup outfit style fitness workout travel vlog story stories news breaking people world little big good great real true
then years year does never guess stars it’s it's open china japan usa korea usa hollywood idea easy diy gift box
please thank thanks sorry watch watching shop store sale link bio check page free win giveaway tutorial review reaction""".split())
CAP = re.compile(r"\b[A-Z][\w'’:.-]{2,}(?:\s+[A-Z][\w'’:.-]{2,}){0,2}\b")
TAG = re.compile(r"#([\w가-힣ぁ-んァ-ン一-龥]{3,30})")


def candidates(today):
    try:
        import build_v2
        STOP.update(t.lower() for t in (build_v2._load(build_v2.RULES / "generic_tags.json", {}) or {}).get("tags", []))
    except Exception:  # noqa: BLE001
        pass
    """사전 밖 낱말 후보: 해시태그 · 대문자로 시작하는 낱말(1~3개) 중 2개 이상 플랫폼에 같이 나온 것."""
    find, _ = W.ip_finder()
    since = today - timedelta(days=7)
    texts = defaultdict(list)  # 플랫폼 → [제목]
    for vid, ttl, own, pub in W.tracker_uploads(since):
        if not own:
            texts["youtube"].append(ttl)
    for plat, kinds in (("youtube", ["shorts", "video", "week", "keyword"]), ("tiktok", ["keyword", "video"])):
        for r in W.db_rows(plat, kinds, since):
            texts[plat] += [r["title"]] + [t.get("title") or "" for t in (r["ex"].get("top_videos") or []) if isinstance(t, dict)]
    for plat in ("instagram", "tiktok"):
        texts[plat] += [it.get("title") or "" for it in W.market_items(plat)]
    for src, plat in (("bilibili", "china"), ("douyin", "china")):
        d = W.latest(src) or {}
        for it in (d.get("items") or d.get("videos") or []):
            if isinstance(it, dict):
                texts[plat].append(it.get("title") or "")
    cnt = defaultdict(lambda: defaultdict(list))  # 낱말(소문자) → 플랫폼 → 제목들
    show = {}
    for plat, ts in texts.items():
        for t in ts:
            if not t:
                continue
            seen = set()
            for w in [m.group(0) for m in CAP.finditer(t)] + ["#" + m.group(1) for m in TAG.finditer(t)]:
                k = w.lower().strip(" .:-")
                if k in seen or len(k) < 4 or k.lstrip("#") in STOP or all(p in STOP for p in k.lstrip("#").split()):
                    continue
                seen.add(k)
                show.setdefault(k, w)
                cnt[k][plat].append(t)
    out = []
    for k, pl in cnt.items():
        n = sum(len(v) for v in pl.values())
        if len(pl) < 2 or n < 3 or find(show[k].lstrip("#")):
            continue
        out.append({"name": show[k], "platforms": sorted(pl), "n": n, "by_platform": {p: len(v) for p, v in pl.items()},
                    "plats": sorted(pl), "examples": [v[0][:80] for p, v in list(pl.items())[:3]]})
    out.sort(key=lambda r: (-len(r["platforms"]), -r["n"]))
    doc = {"updated": today.isoformat(), "date": today.isoformat(), "kind": "ip_new_candidates",
           "note": "IP 사전(별칭 포함)에 없는데 이번 주 2개 이상 플랫폼 제목 · 해시태그에 같이 나온 낱말 후보(사람이 보고 사전에 더할지 정함 · 잡음 있음).",
           "items": out[:60]}
    doc["_wrote"] = jdump(OUT / "ip_new_candidates.json", {k: v for k, v in doc.items()})
    return doc


def run(today):
    """올릴 파일 목록(저장소 기준) — 급상승은 매일 · 신규 후보는 월요일 또는 파일이 없을 때."""
    out = []
    out += ip_counts(today)
    if surge(today).pop("_wrote", False):
        out.append("data/market/ip_surge.json")
    if today.weekday() == 0 or not (OUT / "ip_new_candidates.json").exists():
        if candidates(today).pop("_wrote", False):
            out.append("data/market/ip_new_candidates.json")
    return out


if __name__ == "__main__":
    today = date.today()
    s = surge(today)
    print({p: (v["sample_total"], v["base_weeks"], v["comparable"], len(v["rows"])) for p, v in s["platforms"].items()})
    if "--cand" in sys.argv or today.weekday() == 0:
        c = candidates(today)
        print("후보", len(c["items"]), [(r["name"], r["n"]) for r in c["items"][:10]])
