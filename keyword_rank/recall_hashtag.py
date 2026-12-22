"""해시태그 놓침 대조(제안 3 · 총괄 승인 12/14) — 바깥 영상(Vosscore · Buzzlytics · tt_reread · 월 파일 TikTok · Instagram) 제목의 해시태그 중
자주 나오는 것이 우리 키워드 랭킹(가장 최근 수집 5개국 TikTok + Instagram 해시태그)에 있는지. 일반 태그(fyp 등)는 뺌. 비용 0 · 새 수집 0.
결과 data/market/recall_hashtag.json. python3 recall_hashtag.py"""
import json
import re
from collections import Counter
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = Path.home() / "trend-explain-repo"
M = REPO / "data" / "market"
GEN = HERE.parent / "rules" / "generic_tags.json"
TAG = re.compile(r"#([\w가-힣぀-ヿ一-鿿]{2,40})")


def norm(t):
    return re.sub(r"[^\w가-힣぀-ヿ一-鿿]", "", str(t).lower())


# 노출용 태그의 변형(12/16 검사 직원 제안): fyp… · goviral · viraltiktok 등. 태그 전체가 노출용 말로만 된 것만 거름 → viralcat · dance 같은 소재 태그는 남음
NOISE = re.compile(r"^(fyp.*|fy+p+.*|foryou(page)?.*|blowthisup.*|creatorsearchinsights?|parati.{0,4}|xyzbca.*"
                   r"|(go|get|make(this|it)?)?(viral|viraal|trending)(video|tiktok|tik|tok|shorts|short|reels|reel|post|content|trending|trend|viral|fyp|foryou(page)?|explore(page)?|now)*s?)$")


def noise(t):
    return bool(NOISE.match(re.sub(r"[シツッ\u3099\u309a\uff9e\uff9f_]", "", t)))


def ours():
    h = json.loads((REPO / "data" / "keyword_rank" / "history.json").read_text(encoding="utf-8"))
    snaps = h.get("snapshots") or []
    keys = set()
    for s in snaps[-4:]:  # 가장 최근 수집 몇 번(이틀에 한 번 · 5개국 + IG)
        for name, items in (s.get("lists") or {}).items():
            for it in items or []:
                keys.add(norm(it.get("key") or it.get("title")))
    return keys


def run():
    try:
        gen = {norm(g) for g in json.loads(GEN.read_text(encoding="utf-8")).get("tags", [])}
    except (OSError, ValueError):
        gen = set()
    mine = ours()
    cnt, views = Counter(), Counter()
    files = []
    for plat in ("tiktok", "instagram"):
        for pre in (f"vosscore_{plat}_weekly", f"vosscore_{plat}_monthly", f"vosscore_{plat}_daily", f"buzzlytics_{plat}_weekly"):
            fs = sorted(M.glob(f"{pre}_*.json"))
            if fs:
                files.append((plat, fs[-1]))
        for f in sorted(M.glob(f"month_{plat}_*.json"))[-1:]:
            files.append((plat, f))
    seen = set()
    for plat, f in files:
        d = json.loads(f.read_text(encoding="utf-8"))
        rows = d.get("items") or list((d.get("videos") or {}).values())
        for r in rows:
            u = r.get("url")
            if u in seen:
                continue
            seen.add(u)
            for t in {norm(x) for x in TAG.findall(str(r.get("title") or ""))}:
                if t and t not in gen and not t.isdigit() and not noise(t):
                    cnt[(plat, t)] += 1
                    views[(plat, t)] += r.get("views") or 0
    per = {}
    for (plat, t), n in cnt.items():
        o = per.setdefault(plat, [])
        o.append({"tag": t, "videos": n, "views": views[(plat, t)], "in_ours": t in mine})
    out = {"version": 1, "updated": datetime.now().isoformat(timespec="minutes"), "kind": "hashtag", "our_tags": len(mine),
           "note": "바깥 영상 제목의 해시태그(일반 태그 뺌) 중 2개 이상 영상에 나온 것 · in_ours = 우리 키워드 랭킹(최근 수집 5개국 TikTok + IG)에 있음"}
    for plat, rows in per.items():
        rows = [r for r in rows if r["videos"] >= 2]
        rows.sort(key=lambda r: (-r["videos"], -r["views"]))
        top = rows[:50]
        out[plat] = {"tags": len(rows), "top50_in_ours": sum(r["in_ours"] for r in top), "top50_total": len(top),
                     "recall_pct": round(100 * sum(r["in_ours"] for r in top) / len(top), 1) if top else None,
                     "missed_top": [r for r in top if not r["in_ours"]][:30]}
    p = M / "recall_hashtag.json"
    try:
        old = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old = {}
    if {k: v for k, v in old.items() if k != "updated"} != {k: v for k, v in out.items() if k != "updated"}:
        p.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        return ["data/market/recall_hashtag.json"], out
    return [], out


if __name__ == "__main__":
    ch, o = run()
    print(ch, o["our_tags"], {k: (v["tags"], v["recall_pct"]) for k, v in o.items() if isinstance(v, dict)})
    for k, v in o.items():
        if isinstance(v, dict):
            print(k, [(r["tag"], r["videos"]) for r in v["missed_top"][:10]])
