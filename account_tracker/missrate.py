"""분야 놓침률 — 대시보드 인기 순위 중 '우리 분야' 영상의 채널을 계정 추적이 갖고 있나(12/8 · 총괄 승인 ⑤)

- 읽는 곳: 대시보드 trends.db(맥 사본 cache/trends.db 또는 ../data/trends.db 중 최신) 가장 최근 날짜의
  YouTube 쇼츠 순위(shorts) · 인기 영상(video) · TikTok 인기 영상(video) — 5개국 · 같은 영상은 한 번만.
- 우리 분야: taste ★1 이상 또는 🎯1 이상(제목 · 태그만 봄 · 계정 가산점은 빼서 이미 추적한 곳에 유리하지 않게)
  또는 제목 · 태그에 게임 · Roblox · 애니 낱말(discover.GAME_RE · ROBLOX_RE · ANIME_RE) · 어린이용 낱말(KIDS_RE)은 빼요.
- 나눔: tracked(추적 중) · candidate(추천 후보에 이미 있음 · tracker_miss 출처 빼고) · wide(TikTok 넓게 모음에서 본 작성자) · missed(나머지).
- 놓친 채널은 market_ext/candidates/tracker_miss_날짜.json 후보로 넘겨요(→ suggest.build '추천 후보' · 자동 추가 아님).
- 결과: data/field_miss.json(건강 검진 ⑧ 이 읽음 · 대시보드 data/miss_rate.json 과 다른 것 — 저쪽은 바깥 순위 전체 · 여기는 우리 분야만).
- API 비용 0(이미 받은 자료만 · 채널 id 모르는 YouTube 영상은 suggest.resolve 하루 10단위 안에서 확인됨).
"""
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "data" / "field_miss.json"
DBS = (HERE / "cache" / "trends.db", HERE.parent / "data" / "trends.db")
KST = timezone(timedelta(hours=9))
KINDS = (("youtube", "shorts"), ("youtube", "video"), ("tiktok", "video"))
HIST_KEEP = 90
ANIME_RE = re.compile(r"\banime\b|애니|アニメ|\bmeme\b|밈|brainrot|skibidi|animation", re.I)
RULE = ("대시보드 인기 순위(YouTube 쇼츠 · 인기 영상 · TikTok 인기 영상 · 최신 날짜 · 5개국 · 같은 영상 한 번) 중 우리 분야(★1 이상 · 🎯1 이상 · 게임 · Roblox · 애니 · 밈 낱말 · 어린이용 빼고)인 영상의 채널이 "
        "추적 중(tracked) · 추천 후보에 있음(candidate) · TikTok 넓게 모음에서 봄(wide) · 놓침(missed) 중 어디인지 · 놓침률 = missed ÷ 우리 분야")


def _latest_db():
    best = None
    for p in DBS:
        try:
            c = sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=10)
            d = c.execute("SELECT MAX(date) FROM items").fetchone()[0]
            c.close()
        except Exception:
            continue
        if d and (best is None or d > best[0]):
            best = (d, p)
    return best


def _rows(db):
    """[(platform, kind, date, region, rank, vid, title, url, extra{})] — 플랫폼 · 종류마다 가장 최근 날짜"""
    c = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=10)
    out = []
    try:
        for p, k in KINDS:
            d = c.execute("SELECT MAX(date) FROM items WHERE platform=? AND kind=?", (p, k)).fetchone()[0]
            if not d:
                continue
            for region, rank, vid, title, url, extra in c.execute(
                    "SELECT region, rank, external_id, title, url, extra FROM items WHERE platform=? AND kind=? AND date=? ORDER BY rank",
                    (p, k, d)):
                try:
                    ex = json.loads(extra or "{}")
                except ValueError:
                    ex = {}
                out.append((p, k, d, region, rank, vid, title or "", url or "", ex if isinstance(ex, dict) else {}))
    finally:
        c.close()
    return out


def _recent_yt(db, days=7):
    """대시보드 YouTube 줄 최근 days 일 → [(platform, kind, date, region, rank, vid, title, url, extra)]"""
    c = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=10)
    out = []
    try:
        for d, region, rank, vid, extra in c.execute(
                "SELECT date, region, rank, external_id, extra FROM items WHERE platform='youtube' AND kind IN ('shorts','video','week') "
                "AND date >= date((SELECT MAX(date) FROM items), ?) ORDER BY date DESC", (f"-{days} day",)):
            try:
                ex = json.loads(extra or "{}")
            except ValueError:
                continue
            if isinstance(ex, dict):
                out.append(("youtube", "", d, region, rank, vid, "", "", ex))
    finally:
        c.close()
    return out


def crosscheck(conn, rows):
    """시각 맞추기 교차 확인(12/8 · 총괄 승인 ①): 대시보드가 읽은 YouTube 조회수 vs 우리 값
    - raw = 같은 날 우리 마지막 기록 · aligned = 대시보드가 읽은 시각(extra.fetched)의 우리 값(speed.value_at 직선 보간)
    → 차이(%) 중앙값 · 90% · 최대 · 개수"""
    import speed
    want = {}
    for p, _k, d, _r, _rank, vid, _t, _u, ex in rows:
        if p == "youtube" and isinstance(ex.get("views"), int) and ex["views"] > 0 and ex.get("fetched"):
            want.setdefault((vid, d), (d, ex["views"], ex["fetched"]))
    if not want:
        return None
    snaps = {}
    ids = sorted({v for v, _d in want})
    q = ",".join("?" * len(ids))
    for date, vid, views, at in conn.execute(f"SELECT date, video_id, views, at FROM video_daily WHERE video_id IN ({q}) ORDER BY at", ids):
        if isinstance(views, int):
            snaps.setdefault(vid, []).append((date, at, views))
    raw, ali = [], []
    for (vid, _dd), (d, theirs, fetched) in want.items():
        sn = snaps.get(vid)
        if not sn:
            continue
        same = [v for dd, _a, v in sn if dd == d]
        if same:
            raw.append(abs(same[-1] - theirs) / theirs * 100)
        v = speed.value_at([(a, v) for _d, a, v in sn], fetched.replace("Z", "+00:00"))
        if v is not None:
            ali.append(abs(v - theirs) / theirs * 100)

    def st(xs):
        if not xs:
            return {"n": 0}
        xs = sorted(xs)
        return {"n": len(xs), "median_pct": round(xs[len(xs) // 2], 2), "p90_pct": round(xs[min(len(xs) - 1, int(len(xs) * 0.9))], 2),
                "max_pct": round(xs[-1], 2), "within_5pct": round(sum(1 for x in xs if x <= 5) / len(xs), 3)}
    return {"rule": "대시보드 YouTube 조회수(최근 7일) vs 우리 값 — raw = 같은 날 우리 마지막 기록 · aligned = 대시보드가 읽은 시각의 우리 값(앞뒤 기록 직선 보간 · 마지막 기록 뒤 48시간까지)",
            "raw": st(raw), "aligned": st(ali)}


def build(conn, out, chans, scorer, log=lambda s: None):
    import discover
    import suggest
    if scorer is None:
        return None
    got = _latest_db()
    if not got:
        return None
    rows = _rows(got[1])
    tracked, _gone = suggest.tracked_keys(conn, chans)
    if not suggest.LAST:  # 추천 후보를 못 만든 회차면 모두 '놓침'으로 부풀어서 건너뜀
        return None
    cand = {k for k, (srcs, _n) in suggest.LAST.items() if srcs - {"tracker_miss"}}
    cand_names = {n for k, (srcs, n) in suggest.LAST.items() if n and srcs - {"tracker_miss"}}
    # YouTube 영상 → 채널 id: 추적 영상 · 후보 확인 영상
    vid_ch = dict(conn.execute("SELECT video_id, channel_id FROM videos"))
    try:
        sv = {r[0]: (r[1], r[2], r[3]) for r in conn.execute("SELECT video_id, channel_id, title, tags FROM suggest_vid")}
    except Exception:
        sv = {}
    ch_by_name = {}
    for cid, title, active, own in conn.execute("SELECT channel_id, title, active, own FROM channels"):
        if title and (active or own):
            ch_by_name[title.strip().lower()] = cid
    wide = set()
    for rws in (((out.get("wide") or {}).get("data") or {}).get("tiktok") or {}).values():
        for r in rws:
            wide.add(str(r.get("author") or "").lstrip("@").lower())
    seen, per, missed = set(), {}, {}
    for p, k, d, region, rank, vid, title, url, ex in rows:
        rank = rank if isinstance(rank, int) else 999
        if (p, vid) in seen:
            continue
        seen.add((p, vid))
        tags = []
        if p == "youtube" and vid in sv:
            try:
                tags = json.loads(sv[vid][2] or "[]")
            except ValueError:
                tags = []
        try:
            _s, star, _h = scorer.score(p, title, tags, None, None)
            _s2, lv, _w = scorer.like_us(p, title, tags, None)
        except Exception:
            continue
        txt = " ".join([title] + [str(t) for t in tags])
        if discover.KIDS_RE.search(txt) or str(ex.get("channel") or "").endswith(" - Topic"):  # 어린이용 · 음원 자동 채널 빼기
            continue
        if not (star >= 1 or (lv or 0) >= 1 or discover.GAME_RE.search(txt) or discover.ROBLOX_RE.search(txt) or ANIME_RE.search(txt)):
            continue
        b = per.setdefault(f"{p}_{k}", {"date": d, "in_field": 0, "tracked": 0, "candidate": 0, "wide": 0, "missed": 0})
        b["in_field"] += 1
        if p == "youtube":
            name = str(ex.get("channel") or "")
            key = ex.get("channel_id") or vid_ch.get(vid) or (sv.get(vid) or (None,))[0] or ch_by_name.get(name.strip().lower())
        else:
            name = str(ex.get("author") or "").lstrip("@")
            key = name.lower()
        if key and (p, key) in tracked:
            st = "tracked"
        elif (key and (p, key) in cand) or (name and name.lower() in cand_names):
            st = "candidate"
        elif p == "tiktok" and key in wide:
            st = "wide"
        else:
            st = "missed"
        b[st] += 1
        if st == "missed" and (key or name):
            mk = (p, key or "name:" + name.lower())
            m = missed.setdefault(mk, {"platform": p, "kind": k, "id": key, "name": name, "best_rank": rank, "region": region,
                                       "videos": 0, "views": 0, "video_url": url, "title": title[:120], "stars": star, "like_us_lv": lv or 0})
            m["videos"] += 1
            m["views"] = max(m["views"], ex.get("views") if isinstance(ex.get("views"), int) else 0)
            if rank < m["best_rank"]:
                m.update(best_rank=rank, region=region, video_url=url, title=title[:120])
    tot = {"in_field": 0, "tracked": 0, "candidate": 0, "wide": 0, "missed": 0}
    for b in per.values():
        for x in tot:
            tot[x] += b[x]
        b["miss_rate"] = round(b["missed"] / b["in_field"], 3) if b["in_field"] else None
    tot["miss_rate"] = round(tot["missed"] / tot["in_field"], 3) if tot["in_field"] else None
    tot["rows_read"] = len(seen)
    now = datetime.now(KST)
    day = now.strftime("%Y-%m-%d")
    top = sorted(missed.values(), key=lambda m: (m["best_rank"], -m["views"]))
    # 놓친 채널 → 후보 파일(자료 약속 `자료형식_후보채널.md` · 자동 추가 아님)
    items = []
    for m in top[:60]:
        it = {"platform": m["platform"], "name": m["name"], "handle": ("@" + m["name"]) if m["platform"] == "tiktok" else "",
              "reason": f"대시보드 {'쇼츠' if m['kind'] == 'shorts' else '인기 영상'} 순위 {m['region']} {m['best_rank']}위 · 우리 분야",
              "evidence": [{"type": "rank", "from": f"대시보드 {m['platform']} {m['kind']} {m['region']}", "count": m["videos"], "video_url": m["video_url"]}],
              "field": True, "kids": False}
        if m["id"]:
            it["id"] = m["id"]
        if m["platform"] == "tiktok" and m["id"]:
            it["url"] = suggest.canon_url("tiktok", m["id"])
        items.append(it)
    try:
        suggest.write_source("tracker_miss", items, day)
        for f in sorted(suggest.DIR.glob("tracker_miss_*.json"))[:-14]:  # 최근 14개만 남김
            f.unlink()
    except Exception:
        pass
    try:
        cc = crosscheck(conn, _recent_yt(got[1]))
    except Exception as e:
        cc = {"error": type(e).__name__}
    old = {}
    try:
        old = json.loads(OUT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    hist = [h for h in (old.get("history") or []) if isinstance(h, dict) and h.get("date") != day][-(HIST_KEEP - 1):]
    hist.append({"date": day, **{x: tot[x] for x in ("in_field", "tracked", "candidate", "wide", "missed", "miss_rate")}})
    res = {"at": now.isoformat(timespec="seconds"), "rule": RULE, "source_db": got[1].name if got[1].parent.name == "cache" else "../data/trends.db",
           "source_dates": {k: b["date"] for k, b in per.items()}, "total": tot, "by_kind": per,
           "missed_top": [{x: m[x] for x in ("platform", "kind", "region", "best_rank", "name", "id", "title", "video_url", "views", "stars", "like_us_lv")}
                          for m in top[:20]],
           "crosscheck": cc,
           "candidates_file": f"market_ext/candidates/tracker_miss_{day}.json", "candidates_written": len(items), "history": hist}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    tmp = OUT.with_suffix(".tmp")
    tmp.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(OUT)
    log(f"  · 분야 놓침률: 우리 분야 {tot['in_field']} 중 놓침 {tot['missed']}({tot['miss_rate']})")
    return {"total": tot, "by_kind": per, "crosscheck": cc, "at": res["at"]}
