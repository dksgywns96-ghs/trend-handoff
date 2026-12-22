#!/usr/bin/env python3
"""놓친 영상 점검(recall · 2026-12-14 · 사용자 요청 '왜 이 영상이 집계에 없나 · 재발 방지').
읽기만 하는 도구(API 호출 0 · 비용 0). 두 가지를 봐요.
 ① 씨앗(seeds): 사용자가 알려 준 영상이 달마다 TOP · 전체 기간 목록에 들어 있나 + 없으면 원인 갈래.
 ② 바깥 상위 대조(자동): 바깥 순위(vosscore 월간 · chartslist · buzzlytics)의 큰 영상이 우리 월별 목록(올린 달)에 있나.
원인 갈래: old_format_list(그 달 '전체' 목록이 옛 형식 · 50개 · pool 없음) · channel_untracked(계정 추적 채널이 아님) ·
          long_form(4분 넘는 영상 — 쇼츠 위주 검색에 안 걸림) · search_gap(위 셋이 아닌데도 없음).
출력: ops_check/기록/recall_YYYY-MM-DD.json · 화면 한 줄 요약. 건강 검진 ⑳ㄱ 이 import 해서 씀."""
import glob, json, os, re, sys
from datetime import datetime, timezone, timedelta
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KST = timezone(timedelta(hours=9))
PLAIN = os.path.join(ROOT, "youtube_monthly", "plain")


def month_cut(month):
    """그 달 '전체' 목록의 꼴찌 조회수(이보다 큰 영상은 들어 있어야 함)."""
    cut = None
    # 12/22: 옛 로컬 사본(plain/data)이 꼴찌를 낮게 잡아 대조율이 70%로 잘못 나왔어요 → archive 가 있으면 archive 만 봐요
    subs = ("archive",) if os.path.exists(os.path.join(PLAIN, "archive", f"{month}_ALL.json")) else ("data", "archive")
    for sub in subs:
        f = os.path.join(PLAIN, sub, f"{month}_ALL.json")
        if os.path.exists(f):
            try:
                v = [x.get("views") or 0 for x in json.load(open(f, encoding="utf-8")).get("items", [])]
                if v:
                    c = min(v)
                    cut = c if cut is None else min(cut, c)
            except Exception:
                pass
    return cut


def month_ids(month):
    ids, fmt = set(), {}
    subs = ("archive",) if glob.glob(os.path.join(PLAIN, "archive", f"{month}_*.json")) else ("data", "archive")
    for sub in subs:
        for f in glob.glob(os.path.join(PLAIN, sub, f"{month}_*.json")):
            try:
                d = json.load(open(f, encoding="utf-8"))
            except Exception:
                continue
            for it in d.get("items", []):
                if it.get("id"):
                    ids.add(it["id"])
            if os.path.basename(f).startswith(f"{month}_ALL") and "_g" not in os.path.basename(f):
                fmt[sub] = ("pool" in d, len(d.get("items", [])))
    return ids, fmt


def tracker_state():
    ids, blob = set(), b""
    try:
        d = json.load(open(os.path.join(ROOT, "account_tracker", "data", "alltime_export.json"), encoding="utf-8"))
        def walk(x):
            if isinstance(x, dict):
                if x.get("id") and isinstance(x["id"], str): ids.add(x["id"])
                for v in x.values(): walk(v)
            elif isinstance(x, list):
                for v in x: walk(v)
        walk(d)
    except Exception:
        pass
    try:
        blob = open(os.path.join(ROOT, "account_tracker", "data", "tracker.db"), "rb").read()
    except Exception:
        pass
    return ids, blob


def cause(month, vid_info, fmts, trk_ids, trk_blob):
    c = []
    f = fmts.get(month, {})
    old = [k for k, v in f.items() if v and not v[0]]
    if old or not f:
        c.append("old_format_list")
    ch = vid_info.get("channelId") or ""
    if ch and ch.encode() not in trk_blob:
        c.append("channel_untracked")
    if (vid_info.get("duration") or 0) > 240:
        c.append("long_form")
    return c or ["search_gap"]


def run():
    today = datetime.now(KST).strftime("%Y-%m-%d")
    seeds = json.load(open(os.path.join(ROOT, "ops_check", "recall_seeds.json"), encoding="utf-8"))["seeds"]
    trk_ids, trk_blob = tracker_state()
    months, fmts = {}, {}
    def mi(m):
        if m not in months:
            months[m], fmts[m] = month_ids(m)
        return months[m]
    out = {"date": today, "seeds": [], "auto": {}}
    for s in seeds:
        m = s["published"][:7]
        in_month = s["id"] in mi(m)
        in_all = s["id"] in trk_ids
        miss = []
        if "monthly:%s:ALL" % m in s.get("must_be_in", []) and not in_month: miss.append("월별 %s 전체" % m)
        if "alltime" in s.get("must_be_in", []) and not in_all: miss.append("전체 기간")
        out["seeds"].append({"id": s["id"], "ok": not miss, "missing": miss,
                             "causes": cause(m, {"channelId": s.get("channelId"), "duration": 1710 if "롱폼" in s.get("title", "") else 0}, {m: fmts[m]}, trk_ids, trk_blob) if miss else []})
    # ② 바깥 상위 대조
    tot = hit = 0
    miss_list = []
    for pat in ("vosscore_youtube_monthly", "buzzlytics_youtube_weekly", "chartslist_youtube_shorts_global"):
        fs = sorted(glob.glob(os.path.join(ROOT, "data", "market", pat + "_*.json")))
        if not fs:
            continue
        for it in json.load(open(fs[-1], encoding="utf-8")).get("items", [])[:30]:
            vid, posted = it.get("id"), (it.get("posted") or "")[:7]
            if not vid or not re.match(r"\d{4}-\d{2}", posted):
                continue
            cut = month_cut(posted)
            if cut and (it.get("views") or 0) <= cut:
                continue  # 그 달 목록 꼴찌보다 작으면 없어도 정상
            tot += 1
            if vid in mi(posted) or vid in trk_ids:
                hit += 1
            else:
                miss_list.append({"id": vid, "views": it.get("views"), "posted": it.get("posted"), "src": pat})
    # TikTok · Instagram (12/14 확장): miss_rate.json(대시보드 collect.py) · view_coverage.json(빌드 뒤 커밋)에서 읽어 옴 · 읽기만
    other = {}
    try:
        mr = json.load(open(os.path.join(ROOT, "data", "miss_rate.json"), encoding="utf-8")).get("rows", [])
        for r in reversed(mr):
            if r.get("platform") == "tiktok" and "tiktok" not in other:
                other["tiktok"] = {k: r.get(k) for k in ("date", "outside_top", "missing", "in_db", "in_view", "missing_in_view") if k in r}
                other["tiktok"]["missing_ids"] = list(r.get("examples") or [])[:30]  # 계정 추적 TikTok 놓침 → 후보 길(12/14)
    except Exception:
        pass
    try:
        vc = json.load(open(os.path.join(ROOT, "data", "view_coverage.json"), encoding="utf-8")).get("platforms", {})
        for pf in ("tiktok", "instagram"):
            now = (vc.get(pf, {}).get("lists", {}) or {}).get("now")
            if now:
                other.setdefault(pf, {})["now_ratio"] = now.get("ratio")
                other[pf]["view_missing"] = (now.get("missing") or [])[:5]
    except Exception:
        pass
    out["other_platforms"] = other
    out["auto"] = {"checked": tot, "found": hit, "rate": round(hit / tot * 100) if tot else None, "missing": miss_list[:15]}
    json.dump(out, open(os.path.join(ROOT, "ops_check", "기록", f"recall_{today}.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return out


if __name__ == "__main__":
    o = run()
    for s in o["seeds"]:
        print(("✅" if s["ok"] else "⚠️"), "씨앗", s["id"], "빠진 곳:", ", ".join(s["missing"]) or "없음", "· 원인:", ", ".join(s["causes"]) or "-")
    a = o["auto"]
    for pf, v in (o.get("other_platforms") or {}).items():
        print(" ", pf, v)
    print("바깥 상위 대조:", f"{a['found']}/{a['checked']} ({a['rate']}%)" if a["checked"] else "자료 없음", "· 빠진 것", len(a["missing"]))
