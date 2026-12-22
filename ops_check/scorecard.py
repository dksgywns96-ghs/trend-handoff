#!/usr/bin/env python3
"""플랫폼 점수표(2026-12-14 · 총괄) — 여섯 플랫폼의 '표본 수 · 신뢰도'를 같은 잣대로 비교해요.
API 호출 0 · 이미 만든 자료 파일만 읽어요. 실행: python3 ops_check/scorecard.py  (--json 이면 표 대신 JSON)
기록: ops_check/기록/scorecard_latest.json · scorecard_YYYY-MM-DD.md (오래된 것은 건드리지 않음)
같은 잣대 5가지(유튜브가 이미 갖춘 것 = 기준점):
  ① 직접 읽은 값 비율  ② 바깥 큰 것 대조 표본 수  ③ 대조 일치율  ④ 값 정확도(실제와 ±20% 안)  ⑤ 읽은 지 며칠
목표(2026-12-14 제안): ① 70%↑ ② 30개↑ ③ 80%↑ ④ 80%↑ ⑤ 1일 이내
"""
import json, re, sqlite3, sys, datetime as dt
from pathlib import Path

B = Path(__file__).resolve().parent.parent
TODAY = dt.date.today().isoformat()


def J(p, d=None):
    try:
        return json.loads((B / p).read_text(encoding="utf-8"))
    except Exception:
        return d


def db_rows(platform):
    try:
        c = sqlite3.connect(f"file:{B/'data/trends.db'}?mode=ro", uri=True)
        n = 0
        for (k,) in c.execute("select distinct kind from items where platform=?", (platform,)):
            n += c.execute(
                "select count(*) from items where platform=? and kind=? and date=(select max(date) from items where platform=? and kind=?)",
                (platform, k, platform, k)).fetchone()[0]
        return n
    except Exception:
        return None


def month_rows(p):
    d = J(f"data/market/month_{p}_{TODAY[:7]}.json", {})
    v = d.get("videos")
    return len(v) if isinstance(v, (list, dict)) else (v if isinstance(v, int) else None)


vc = J("data/view_coverage.json", {}).get("platforms", {})
rc = J(f"ops_check/기록/recall_{TODAY}.json", {})
oth = rc.get("other_platforms", {})
hl = J("ops_check/기록/health_latest.json", {})
_hm = sorted((B / "ops_check/기록").glob("health_20*.md"))
htxt = " ".join(str(x) for x in (hl.get("warn", []) + hl.get("bad", []))) + (" " + _hm[-1].read_text(encoding="utf-8") if _hm else "")
m = re.search(r"⑳ 조회수 정확도\*\*: 화면 기준[^\n]*?±20% 안 (\d+)%", htxt) or re.search(r"±20% 안 (\d+)%", htxt)
yt_acc = int(m.group(1)) if m else None
m = re.search(r"해시태그 TikTok ([\d.]+)% · IG ([\d.]+)%", htxt)
tag_tt, tag_ig = (float(m.group(1)), float(m.group(2))) if m else (None, None)
m = re.search(r"월별 TOP 100.*?최대 (\d+)%", htxt)

x = J(f"market_ext/x_{TODAY}.json", {}) or {}
bi = J(f"data/market/bilibili_{TODAY}.json", {}) or {}
dy = J(f"data/market/douyin_{TODAY}.json", {}) or {}
ab = J("data/market/alltime_bilibili.json", {}) or {}
dy_list_rows = 0
for l in (dy.get("lists") if isinstance(dy.get("lists"), list) else []):
    dy_list_rows += l.get("count", 0) if isinstance(l, dict) else 0
dy_direct = sum(len(dy.get(k, [])) for k in ("hot_videos", "videos", "topics", "creators") if isinstance(dy.get(k), list))


def gr(p):
    g = vc.get(p, {}).get("grades") or {}
    return (g.get("direct"), g.get("rows")) if g.get("rows") else (None, None)


tt_d, tt_n = gr("tiktok")
ig_d, ig_n = gr("instagram")
ytn = vc.get("youtube", {}).get("lists", {}).get("now", {})
_w = (J("youtube_monthly/history/recall_watch.json", {}) or {}).get("wide") or {}  # 월별 세션이 12/14 넓힌 대조(바깥 순위 전체 · 위 100개)
rows = {
    "YouTube": dict(표본=(db_rows("youtube") or 0) + (month_rows("youtube") or 0), 직접값=100, 대조표본=_w.get("sample") or rc.get("auto", {}).get("checked"),
                   대조일치=_w.get("rate") if _w.get("sample") else rc.get("auto", {}).get("rate"), 정확도=yt_acc, 읽은지=0,
                   보조=f"쇼츠 지금 대조 {ytn.get('outside_top')}개 · 화면 {round(ytn.get('ratio',0)*100)}%(엄격 {round(ytn.get('ratio_strict',0)*100)}%)"),
    "TikTok": dict(표본=(db_rows("tiktok") or 0) + (month_rows("tiktok") or 0), 직접값=round(100 * tt_d / tt_n) if tt_n else None,
                  대조표본=vc.get("tiktok", {}).get("outside_top"), 대조일치=round(100 * oth.get("tiktok", {}).get("now_ratio", 0)) if oth.get("tiktok") else None,
                  정확도=None, 읽은지=0, 보조=f"해시태그 대조율 {tag_tt}%"),
    "Instagram": dict(표본=month_rows("instagram"), 직접값=round(100 * ig_d / ig_n) if ig_n else None,
                     대조표본=vc.get("instagram", {}).get("outside_top"), 대조일치=round(100 * oth.get("instagram", {}).get("now_ratio", 0)) if oth.get("instagram") else None,
                     정확도=None, 읽은지=0, 보조=f"해시태그 대조율 {tag_ig}%"),
    "X(시험)": dict(표본=len(x["items"]) if isinstance(x.get("items"), list) else x.get("items"), 직접값=100 if x.get("items") else None, 대조표본=None, 대조일치=None, 정확도=None,
                   읽은지=0 if x.get("date") == TODAY else None, 보조=f"검색 {x.get('queries') if not isinstance(x.get('queries'), list) else len(x['queries'])}번 · 12/22 평가"),
    "빌리빌리": dict(표본=(ab.get("items") if isinstance(ab.get("items"), int) else len(ab.get("items") or [])) + (len(bi["videos"]) if isinstance(bi.get("videos"), list) else (bi.get("videos") or 0)), 직접값=100 if bi else None, 대조표본=len(bi["outside"]) if isinstance(bi.get("outside"), list) else bi.get("outside"), 대조일치=None,
                   정확도=None, 읽은지=0 if bi else None, 보조=f"막힘 {len(bi['blocked']) if isinstance(bi.get('blocked'), list) else bi.get('blocked')} · 접근 {bi.get('issue')}"),
    "도우인": dict(표본=dy_list_rows + dy_direct, 직접값=round(100 * dy_direct / (dy_list_rows + dy_direct)) if (dy_list_rows + dy_direct) else None,
                  대조표본=None, 대조일치=None, 정확도=None, 읽은지=0 if dy else None, 보조=f"모음 사이트 경유 {dy_list_rows}줄 · 원본 {dy_direct}줄 · 막힘 {len(dy['blocked']) if isinstance(dy.get('blocked'), list) else dy.get('blocked')}"),
}
GOAL = dict(직접값=70, 대조표본=30, 대조일치=80, 정확도=80, 읽은지=1)


NA = "NA"  # 해당 없음 = 외부 대조 사이트가 없어 대조를 하지 않기로 한 칸(사용자 결정 2026-12-14: X · 빌리빌리 · 도우인은 직접값 · 표본에 집중)
for _n in ("X(시험)", "빌리빌리", "도우인"):
    rows[_n]["대조표본"] = NA
    rows[_n]["대조일치"] = NA


def measured(r):  # (재고 있는 칸, 필요한 칸) — 해당 없음 칸은 필요한 칸에서 뺌
    ks = ("직접값", "대조표본", "대조일치", "정확도", "읽은지")
    need = [k for k in ks if r.get(k) != NA]
    return sum(1 for k in need if r.get(k) is not None), len(need)


for r in rows.values():
    _a, _b = measured(r)
    r["측정칸"] = f"{_a}/{_b}"
out = dict(date=TODAY, goal=GOAL, rows=rows)
(B / "ops_check/기록").mkdir(exist_ok=True)
(B / "ops_check/기록/scorecard_latest.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
if "--json" in sys.argv:
    print(json.dumps(out, ensure_ascii=False, indent=1))
    sys.exit(0)
f = lambda v, s="": "—(측정 없음)" if v is None else ("해당 없음" if v == NA else f"{v}{s}")
L = [f"# 플랫폼 점수표 {TODAY}", "", "| 플랫폼 | 표본(줄) | ①직접값 | ②대조 표본 | ③대조 일치 | ④정확도 | ⑤읽은 지 | 측정 | 보조 |", "|---|---|---|---|---|---|---|---|---|"]
for n, r in rows.items():
    L.append(f"| {n} | {f(r['표본'])} | {f(r['직접값'],'%')} | {f(r['대조표본'])} | {f(r['대조일치'],'%')} | {f(r['정확도'],'%')} | {f(r['읽은지'],'일')} | {r['측정칸']} | {r['보조']} |")
L += ["", f"목표: ①{GOAL['직접값']}%↑ ②{GOAL['대조표본']}개↑ ③{GOAL['대조일치']}%↑ ④{GOAL['정확도']}%↑ ⑤{GOAL['읽은지']}일 이내"]
txt = "\n".join(L)
(B / f"ops_check/기록/scorecard_{TODAY}.md").write_text(txt, encoding="utf-8")
print(txt)
