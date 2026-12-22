#!/usr/bin/env python3
"""건강 검진 ㉗ 막힌 읽기 (총괄 · 2026-12-16 · 사용자 지시 '막히는 경우를 대비' · 읽기만 · 비용 0 · API 0)

파일은 생겼는데 안은 막힌 경우를 찾아요(㉔ 는 파일이 있는지만 봄).
  · 소스마다 가장 최근 market_ext/이름_날짜.json 의 blocked · stopped 칸이 비어 있지 않음
  · 가장 최근 파일이 앞선 파일들(최대 7개) 크기 중앙값의 15% 미만 — 줄 0 인 채 저장된 것 의심
대응 순서는 market_ext/막혔을_때.md. 직접 실행: python3 ops_check/blocked.py
"""
import datetime, json, re, statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAME = "㉗ 막힌 읽기"
SOURCES = ("bilibili", "douyin", "ytcharts", "instagram_personal", "my_lists", "x", "tracker_blocked", "feed_recs")


def scan(today=None):
    today = today or datetime.date.today()
    found = []
    for src in SOURCES:
        files = sorted(p for p in (ROOT / "market_ext").glob(f"{src}_*.json")
                       if re.fullmatch(rf"{re.escape(src)}_\d{{4}}-\d{{2}}-\d{{2}}\.json", p.name))
        if not files:
            continue
        f = files[-1]
        day = datetime.date.fromisoformat(f.stem[-10:])
        if (today - day).days > (8 if src in ("my_lists", "x") else 2):
            continue
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            found.append(f"{f.name} 열 수 없음")
            continue
        if isinstance(d, dict):
            for k in ("blocked", "stopped"):
                v = d.get(k)
                if v:
                    txt = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
                    found.append(f"{f.name} {k}: {txt[:140]}")
        prev = [p.stat().st_size for p in files[-8:-1]]
        if len(prev) >= 3 and src not in ("my_lists", "x", "tracker_blocked") and f.stat().st_size < 0.15 * statistics.median(prev):
            found.append(f"{f.name} 평소보다 아주 작음({f.stat().st_size // 1024}KB / 평소 {int(statistics.median(prev)) // 1024}KB)")
    return found


def check(add, ideas, now):
    found = scan(now.date() if hasattr(now, "date") else None)
    add("warn" if found else "ok", NAME, " · ".join(found) + " → market_ext/막혔을_때.md" if found else "최근 읽기 파일에 막힘 없음")


if __name__ == "__main__":
    for line in scan() or ["막힘 없음"]:
        print(line)
