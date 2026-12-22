"""음원 놓침 대조(제안 2 · 총괄 승인 12/14) — 외부 인기 음원 차트 위 10 곡 중 우리 음원 목록(대시보드 TikTok · YouTube 음원 순위)에 있는 비율.
비용 0 · 새 수집 0. 결과 data/market/recall_music.json. python3 recall_music.py"""
import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path

REPO = Path.home() / "trend-explain-repo"
M = REPO / "data" / "market"
TOP = 10
OWN_SRC = {"tiktok_sounds"}  # 우리 자신의 Apify TikTok 음원 차트는 외부가 아님


def norm(t):
    t = re.split(r"\s[|｜]\s|\s-\s|\(|\[|feat\.?|ft\.?", str(t or "").lower())[0]
    return re.sub(r"[^a-z0-9가-힣぀-ヿ一-鿿]+", "", t)


def ours():
    db = REPO / "data" / "trends.db"
    out = {}
    c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    for plat in ("tiktok", "youtube"):
        d = c.execute("select max(date) from items where platform=? and kind='sound'", (plat,)).fetchone()[0]
        for title, ex in c.execute("select title, extra from items where platform=? and kind='sound' and date=?", (plat, d)):
            for t in {title, *(json.loads(ex or "{}").get("title_orig", "") and [json.loads(ex)["title_orig"]] or [])}:
                k = norm(t)
                if len(k) >= 3:
                    out[k] = plat
    c.close()
    return out


def run():
    mine = ours()
    d = json.loads((M / "music_charts.json").read_text(encoding="utf-8"))
    per, miss = {}, {}
    for ch in d["charts"]:
        if ch.get("src") in OWN_SRC:
            continue
        key = f"{ch.get('src')}:{ch.get('chart')}"
        for r in (ch.get("rows") or [])[:TOP]:
            k = norm(r.get("title"))
            if len(k) < 3:
                continue
            o = per.setdefault(key, {"total": 0, "in_ours": 0})
            o["total"] += 1
            if k in mine:
                o["in_ours"] += 1
            else:
                m = miss.setdefault(k, {"title": r.get("title"), "artist": r.get("artist"), "charts": 0, "best_rank": 99})
                m["charts"] += 1
                m["best_rank"] = min(m["best_rank"], r.get("rank") or 99)
    for o in per.values():
        o["recall_pct"] = round(100 * o["in_ours"] / o["total"], 1) if o["total"] else None
    tot = sum(o["total"] for o in per.values())
    hit = sum(o["in_ours"] for o in per.values())
    top_miss = sorted(miss.values(), key=lambda x: (-x["charts"], x["best_rank"]))[:40]
    out = {"version": 1, "updated": datetime.now().isoformat(timespec="minutes"), "kind": "music", "top_n": TOP,
           "our_songs": len(mine), "rows": tot, "in_ours": hit, "recall_pct": round(100 * hit / tot, 1) if tot else None,
           "by_chart": per, "missed_top": top_miss,
           "note": "외부 차트 위 10 곡 중 우리 음원 목록(대시보드 TikTok · YouTube 음원 순위)에 같은 곡 이름이 있는 비율 · 곡 이름은 소문자 · 기호 뺀 앞부분으로 맞춤"}
    p = M / "recall_music.json"
    try:
        old = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old = {}
    if {k: v for k, v in old.items() if k != "updated"} != {k: v for k, v in out.items() if k != "updated"}:
        p.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        return ["data/market/recall_music.json"], out
    return [], out


if __name__ == "__main__":
    ch, o = run()
    print(ch, o["our_songs"], o["rows"], o["in_ours"], o["recall_pct"])
    for k, v in o["by_chart"].items():
        print(" ", k, v)
    print([(m["title"], m["charts"]) for m in o["missed_top"][:8]])
