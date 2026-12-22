#!/usr/bin/env python3
"""같은 영상 조회수 교차 확인(조회수 신뢰도 제안 1 · 총괄 12/8) · 맥 전용 · 비용 0 · API 0

같은 영상이 두 출처 이상에 있으면 값을 견줘 `data/market/views_check_YYYY-MM-DD.json` 을 쓴다.
- 출처: Vosscore · Buzzlytics(파일 fetched_at) · ChartsList 나라별 쇼츠(data_through = 사이트가 YouTube API 로 받은 시각) · tt_reread(계정 추적 yt-dlp 다시 읽기 · 줄마다 read_at) · Spytrend 릴스(data_through) · 대시보드 trends.db(runs.finished_at) ·
  빌리빌리 · 도우인(줄 · 목록의 read_at → 없으면 파일 collected_at/fetched_at) · 계정 추적 tracker.db 일별 값(at).
- **날짜가 아니라 읽은 시각으로 맞춘다**(총괄 12/8: 5시간 차이로 88% 가 난 일). 계정 추적 값은 상대 출처의 읽은 시각에
  가장 가까운 것을 고른다. 두 값의 읽은 시각 차이가 SAME_H(3시간) 안이면 '같은 때' · 그 쌍의 차이가 FLAG_PCT(20%) 넘으면 flag.
  시각이 다르면 차이를 적기만 하고 flag 하지 않는다(늦게 읽은 쪽 = older). 다만 누적 값은 줄지 않으므로
  먼저 읽은 값이 나중 값보다 REVERSE_PCT(5%) 넘게 크면 reversed(세는 방식이 다르거나 잘못 읽음 신호).
- 못 읽은 값(null · 0)은 견주지 않는다(0 으로 보지 않음).
- 우리 팀 영상은 넣지 않는다(own 표시 · @ghs… 계정 · 계정 추적 own 채널/계정). 계정 추적 값은 이미 공개 순위에 나온 영상만 씀.
형식: 루트 `자료형식_data_market.md` 의 views_check 절.
"""
import json
import re
import sqlite3
import statistics
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = Path.home() / "trend-explain-repo"
TRACKER = HERE.parent / "account_tracker" / "data" / "tracker.db"
KST = timezone(timedelta(hours=9))
SAME_H = 3
FLAG_PCT = 20
REVERSE_PCT = 5
# 누적이지만 '그 사이트가 값을 받은 시각'을 모르는 출처(12/14 정의 확인): 사이트가 목록을 새로 고친 때 값이라 우리가 읽은 시각(fetched_at)보다 오래됐을 수 있음.
#  - Vosscore: 기간(오늘 · 7일 · 30일) 안에 올라온 영상의 누적 조회수(playCount). 기간 증가분이 아님.
#  - Buzzlytics: '이번 주 새로 올라온 글' 중 많이 본 순("N일 동안 M 조회" = 그 글의 누적 · 사이트가 잡은 시각 기준 · 반올림). 기간 증가분이 아님.
STALE_SRC = ("vosscore", "buzzlytics")
TEAM_RE = re.compile(r"^@?ghs", re.I)


def ts(s):
    """'2026-12-08T16:15:11+09:00' · '…Z' · '2026-12-08 09:10' · '2026-12-08' → aware datetime(KST) 또는 None."""
    s = str(s or "").strip()
    if not s or re.fullmatch(r"\d{4}-\d\d-\d\d", s):
        return None  # 날짜만 있으면 시각을 지어내지 않음(읽은 시각 모름)
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00").replace(" ", "T"))
    except ValueError:
        return None
    return (d if d.tzinfo else d.replace(tzinfo=KST)).astimezone(KST)


def vid(url):
    u = str(url or "")
    m = re.search(r"(?:youtube\.com/(?:watch\?v=|shorts/)|youtu\.be/)([\w-]{11})", u)
    if m:
        return "youtube", m[1]
    m = re.search(r"tiktok\.com/.*?/video/(\d+)", u)
    if m:
        return "tiktok", m[1]
    m = re.search(r"instagram\.com/(?:[^/]+/)?(?:p|reels?)/([\w-]+)", u)
    if m:
        return "instagram", m[1]
    m = re.search(r"bilibili\.com/video/(BV\w+)", u)
    if m:
        return "bilibili", m[1]
    m = re.search(r"douyin\.com/video/(\d+)", u)
    if m:
        return "douyin", m[1]
    return None


def good(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0


def latest(market, prefix):
    fs = sorted(market.glob(f"{prefix}_*.json"))
    try:
        return json.loads(fs[-1].read_text()) if fs else None
    except (OSError, ValueError):
        return None


def collect(repo=REPO):
    """{(플랫폼, id): [{src, views, read_at(datetime), url, title}]}"""
    market = repo / "data" / "market"
    obs = defaultdict(list)

    def add(src, url, views, when, title=None, account=None, own=False):
        k = vid(url)
        if not k or not good(views) or own or (account and TEAM_RE.search(str(account))):
            return
        obs[k].append({"src": src, "views": int(views), "read_at": ts(when), "url": url, "title": (title or "")[:80]})

    for plat in ("youtube", "tiktok", "instagram"):
        for name in (f"vosscore_{plat}_daily", f"vosscore_{plat}_weekly", f"vosscore_{plat}_monthly", f"buzzlytics_{plat}_weekly"):
            d = latest(market, name) or {}
            src = name.rsplit("_", 1)[0].replace(f"_{plat}", "") + ("" if "buzz" in name else "_" + name.rsplit("_", 1)[1])
            for it in d.get("items") or []:
                add(src, it.get("url"), it.get("views"), d.get("fetched_at"), it.get("title"), it.get("account"),
                    it.get("own"))
    for f in sorted(market.glob("chartslist_youtube_shorts_*_*.json")):  # 나라마다 가장 최근 것만(아래에서 같은 출처는 늦은 것 하나)
        try:
            d = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        cc = str(d.get("country") or "").lower()
        for it in d.get("items") or []:  # 숫자는 사이트가 YouTube API 로 받은 값 → 그 시각(data_through)으로 맞춤
            add(f"chartslist_{cc}", it.get("url"), it.get("views"), d.get("data_through") or d.get("read_at"),
                it.get("title"), it.get("channel"), it.get("own"))
    for rf in sorted(market.glob("tt_reread_2*.json")):  # 다시 읽은 파일 전부(날짜마다 · 12/14 표본 넓힘)
        try:
            rr = json.loads(rf.read_text())
        except (OSError, ValueError):
            continue
        rr_items = rr.get("items") or rr.get("videos") or []
        if isinstance(rr_items, dict):
            rr_items = list(rr_items.values())
        for it in rr_items:
            if isinstance(it, dict):
                u = it.get("url") or (f"https://www.tiktok.com/@x/video/{it['id']}" if str(it.get("id") or "").isdigit() else None)
                add("tt_reread", u, it.get("views"), it.get("read_at") or rr.get("read_at") or rr.get("fetched_at"),
                    it.get("title"), it.get("account") or it.get("author"), it.get("own"))
    for rf in sorted(market.glob("ig_reread_2*.json")):  # 계정 추적이 바깥 IG 릴스를 Graph business_discovery 로 다시 읽은 값(12/15 · 키 = shortcode · 팀 자료 아님)
        try:
            rr = json.loads(rf.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for sc, it in (rr.get("items") or {}).items():
            if isinstance(it, dict) and it.get("views") is not None and it.get("url"):
                add("ig_reread", it["url"], it.get("views"), it.get("read_at") or rr.get("read_at"), None, it.get("account"), False)
    for f in sorted((HERE.parent / "market_ext").glob("ig_views_check_2*.json")):  # 비서 2 가 IG 프로필 화면에서 바로 읽은 조회수(맥 전용 · account_used 는 읽지도 올리지도 않음 · 12/14)
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for it in d.get("items") or []:
            if isinstance(it, dict) and it.get("found") is not False and it.get("views") is not None:
                add("ig_profile_reels", it.get("url"), it.get("views"), it.get("read_at") or d.get("read_at"), None, None)
    sp = latest(market, "spytrend") or {}
    for k in ("reels", "reels_kr"):
        blk = sp.get(k) or {}
        if isinstance(blk, dict):
            for it in blk.get("items") or []:
                add("spytrend", it.get("url"), it.get("views"), blk.get("data_through"),
                    it.get("title") or it.get("card_title"), it.get("account"))
    db = repo / "data" / "trends.db"
    if db.exists():
        c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        try:
            day = c.execute("select max(date) from items").fetchone()[0]
            since = (datetime.fromisoformat(day) - timedelta(days=7)).date().isoformat() if day else "9999"
            for plat, kind, url, title, ex, fin in c.execute(
                    "select i.platform, i.kind, i.url, i.title, i.extra, r.finished_at from items i "
                    "left join runs r on r.id = i.run_id where i.date >= ? and i.kind in ('video','shorts','week')",
                    (since,)):
                try:
                    e = json.loads(ex or "{}")
                except ValueError:
                    e = {}
                add("dashboard", url, e.get("views"), fin, title, e.get("channel") or e.get("author"))
        finally:
            c.close()
    for pre in ("bilibili", "douyin"):
        d = latest(market, pre) or {}
        base = d.get("read_at") or d.get("collected_at") or d.get("fetched_at")

        def walk(x, when, where):
            if isinstance(x, dict):
                when = x.get("read_at") or when
                v = x.get("views") if pre == "bilibili" else x.get("plays")
                if x.get("url") and good(v):
                    add(f"{pre}:{where}", x["url"], v, when, x.get("title"), x.get("author"))
                for k2, v2 in x.items():
                    if isinstance(v2, (dict, list)):
                        walk(v2, when, where if where != "-" else k2)
            elif isinstance(x, list):
                for v2 in x:
                    walk(v2, when, where)
        for top, val in d.items():
            if isinstance(val, (dict, list)):
                walk(val, base, top)
    return obs


def add_tracker(obs):
    """이미 공개 순위에 나온 영상만 계정 추적 일별 값(읽은 시각 at)을 더한다. 팀 영상은 뺌."""
    if not TRACKER.exists():
        return
    c = sqlite3.connect(f"file:{TRACKER}?mode=ro", uri=True)
    try:
        own_yt = {r[0] for r in c.execute("select v.video_id from videos v join channels ch on ch.channel_id = v.channel_id "
                                          "where ch.own")}
        own_tt = {r[0] for r in c.execute("select t.video_id from tt_videos t join tt_accounts a on a.handle = t.handle "
                                          "where a.own")}
        q = {"youtube": "select views, at from video_daily where video_id = ?",
             "tiktok": "select views, at from tt_video_daily where video_id = ?"}
        for (plat, i), lst in obs.items():
            if plat not in q or i in (own_yt if plat == "youtube" else own_tt):
                continue
            rows = [(v, ts(a)) for v, a in c.execute(q[plat], (i,)) if good(v) and ts(a)]
            if rows:
                lst.append({"src": "tracker", "views": rows, "read_at": None, "url": lst[0]["url"], "title": lst[0]["title"]})
        ig_rows = c.execute("select m.url, d.views, d.at from ig_media_daily d join ig_media m using(media_id) "
                            "left join ig_accounts a on a.handle = m.handle where not coalesce(a.own, 0)").fetchall()
        ig = defaultdict(list)
        for url, v, a in ig_rows:
            k = vid(url)
            if k and k in obs and good(v) and ts(a):
                ig[k].append((v, ts(a)))
        for k, rows in ig.items():
            obs[k].append({"src": "tracker", "views": rows, "read_at": None, "url": obs[k][0]["url"],
                           "title": obs[k][0]["title"]})
    except sqlite3.Error:
        pass
    finally:
        c.close()


def fam(src):
    """출처 가족: vosscore_daily/weekly/monthly → vosscore · chartslist_kr → chartslist · bilibili:pages → bilibili."""
    return re.split(r"[_:]", src)[0]


def compare(obs):
    items = []
    for (plat, i), lst in obs.items():
        fixed = [r for r in lst if r["src"] != "tracker" and r["read_at"]]
        trk = [r for r in lst if r["src"] == "tracker"]
        # 같은 출처가 여러 번 나오면 가장 늦게 읽은 것 하나
        by = {}
        for r in fixed:
            if r["src"] not in by or r["read_at"] > by[r["src"]]["read_at"]:
                by[r["src"]] = r
        reads = list(by.values())
        if trk and reads:  # 계정 추적은 다른 출처들의 읽은 시각 가운데 가장 가까운 값 하나
            best = min(((abs((t - r["read_at"]).total_seconds()), v, t) for v, t in trk[0]["views"] for r in reads),
                       key=lambda x: x[0])
            reads.append({"src": "tracker", "views": best[1], "read_at": best[2], "url": trk[0]["url"]})
        if len({fam(r["src"]) for r in reads}) < 2:  # 같은 사이트의 일 · 주 · 월 목록끼리는 독립 확인이 아님
            continue
        pairs = []
        for a in range(len(reads)):
            for b in range(a + 1, len(reads)):
                x, y = reads[a], reads[b]
                gap = abs((x["read_at"] - y["read_at"]).total_seconds()) / 3600
                pct = abs(x["views"] - y["views"]) / max(x["views"], y["views"]) * 100
                old_, new_ = (x, y) if x["read_at"] <= y["read_at"] else (y, x)
                stale = x["src"].startswith(STALE_SRC) or y["src"].startswith(STALE_SRC)
                diff_big = pct > FLAG_PCT
                if stale:
                    reason = "site_snapshot"  # Vosscore · Buzzlytics 는 누적이지만 값을 받은 시각이 우리가 읽은 시각보다 오래됨
                elif gap > SAME_H:
                    reason = "read_time_gap"  # 읽은 시각이 달라서(먼저 읽은 쪽이 작은 게 정상)
                else:
                    reason = "same_time_unexplained"  # 같은 때 · 둘 다 바로 읽은 값인데 크게 다름 → 세는 방식 확인 필요
                pairs.append({"a": x["src"], "b": y["src"], "gap_h": round(gap, 1), "diff_pct": round(pct, 1),
                              "same_time": gap <= SAME_H and not stale, "stale": stale,
                              "reason": reason if diff_big else None,
                              "older": None if gap <= SAME_H else old_["src"],
                              # 누적 조회수는 줄지 않는다: 늦게 읽은 값이 REVERSE_PCT 넘게 작으면 세는 방식이 다르거나 잘못 읽음
                              "reversed": gap > SAME_H and old_["views"] > new_["views"] * (1 + REVERSE_PCT / 100)})
        same = [p for p in pairs if p["same_time"]]
        items.append({
            "platform": plat, "id": i, "url": reads[0]["url"], "title": next((r.get("title") for r in lst if r.get("title")), ""),
            "reads": [{"src": r["src"], "views": r["views"], "read_at": r["read_at"].isoformat(timespec="minutes")}
                      for r in sorted(reads, key=lambda r: r["read_at"])],
            "pairs": pairs,
            "max_diff_pct": max(p["diff_pct"] for p in pairs),
            "same_time_max_diff_pct": max((p["diff_pct"] for p in same), default=None),
            "flag": any(p["diff_pct"] > FLAG_PCT for p in same),
            "reversed": any(p["reversed"] for p in pairs),
            "reason": sorted({p["reason"] for p in pairs if p["reason"]}),
        })
    return sorted(items, key=lambda x: (not x["flag"], not x["reversed"], -x["max_diff_pct"]))


def summary(items):
    out = {}
    for plat in sorted({x["platform"] for x in items}):
        xs = [x for x in items if x["platform"] == plat]
        same = [x["same_time_max_diff_pct"] for x in xs if x["same_time_max_diff_pct"] is not None]
        out[plat] = {"videos": len(xs), "same_time": len(same), "flag": sum(x["flag"] for x in xs), "reversed": sum(x["reversed"] for x in xs),
                     "median_diff_pct": round(statistics.median([x["max_diff_pct"] for x in xs]), 1),
                     "same_time_median_diff_pct": round(statistics.median(same), 1) if same else None}
    return out


def source_bias(items):
    """Vosscore · Buzzlytics 값이 바로 읽은 출처(대시보드 · 추적 · 다시 읽기 · 차트)보다 평균 얼마나 작은지(부호 있는 % · 가운데값)."""
    acc = defaultdict(list)
    for x in items:
        fresh = [r for r in x["reads"] if not r["src"].startswith(STALE_SRC)]
        for r in x["reads"]:
            if r["src"].startswith(STALE_SRC) and fresh:
                f = max(fresh, key=lambda q: q["read_at"])  # 가장 늦게 읽은(가장 새) 값
                acc[(x["platform"], r["src"])].append((r["views"] - f["views"]) / f["views"] * 100)
    return {f"{p}:{src}": {"n": len(v), "median_pct": round(statistics.median(v), 1)} for (p, src), v in sorted(acc.items())}


def singles(obs):
    """한 출처에서만 읽힌 영상(견줄 수 없음) 수 · 플랫폼별."""
    out = {}
    for (plat, _i), lst in obs.items():
        fam_ = {fam(r["src"]) for r in lst}
        if len(fam_) < 2:
            o = out.setdefault(plat, {"single": 0, "by_source": {}})
            o["single"] += 1
            src = next(iter(fam_))
            o["by_source"][src] = o["by_source"].get(src, 0) + 1
    return out


def build(repo=REPO, today=None):
    """→ (상대 경로, 바뀌었는지). 내용이 같으면(만든 시각 빼고) 쓰지 않는다."""
    today = today or datetime.now(KST).date()
    obs = collect(repo)
    add_tracker(obs)
    items = compare(obs)
    doc = {"date": today.isoformat(), "generated": datetime.now(KST).isoformat(timespec="seconds"),
           "rule": f"읽은 시각 차이 {SAME_H}시간 안 = 같은 때 · 같은 때 차이 {FLAG_PCT}% 넘으면 flag · 먼저 읽은 값이 {REVERSE_PCT}% 넘게 크면 reversed · null/0 은 견주지 않음",
           "kinds": {"cumulative": "대시보드 · 계정 추적 · tt_reread · ChartsList · Spytrend · 빌리 · 도우인(바로 읽은 누적)",
                     "cumulative_stale": "Vosscore(기간 안에 올라온 영상의 누적 · 7일/30일) · Buzzlytics(이번 주 새 글의 누적 · 사이트 스냅샷) — 기간 증가분이 아니라 누적이지만 값 받은 시각이 오래돼 같은 때 비교 안 함"},
           "summary": summary(items), "single": singles(obs), "source_bias": source_bias(items), "items": items}
    rel = f"data/market/views_check_{today.isoformat()}.json"
    out = repo / rel
    try:
        old = json.loads(out.read_text())
    except (OSError, ValueError):
        old = {}
    if old.get("items") == json.loads(json.dumps(items, ensure_ascii=False)):
        return rel, False
    out.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n")
    return rel, True


if __name__ == "__main__":
    import sys
    if "--dry" in sys.argv:
        o = collect()
        add_tracker(o)
        it = compare(o)
        print(json.dumps(summary(it), ensure_ascii=False, indent=1))
        for x in it[:8]:
            print(x["platform"], x["id"], x["flag"], x["max_diff_pct"], [(r["src"], r["views"], r["read_at"]) for r in x["reads"]])
    else:
        print(build())
