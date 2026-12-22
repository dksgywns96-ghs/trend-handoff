#!/usr/bin/env python3
"""건강 검진 ㉘ 더블 체크 (총괄 · 2026-12-16 · 사용자 지시 '하루 2번 공신력 있는 외부 사이트와 비교' · 읽기만 · 비용 0 · API 0)

아침(10:50 검진) · 저녁(18:50 검진) 두 번, 이미 매일 받아 두는 외부 순위와 우리 자료를 맞대 봐요.
  1. 놓침: 외부 상위 영상 중 **우리가 직접 모은 자료**(계정 추적 DB · 대시보드 DB · YouTube '오늘')에도 있는 몫
     (월별 목록 month_*.json 은 외부 순위로 만든 것이라 '우리 것'에 넣지 않음 — 넣으면 자기끼리 비교가 돼요)
  2. 숫자: 같은 영상의 조회수 — 우리가 읽은 값(48시간 안) vs 외부 값
  3. 사이트 반영: 외부 상위 영상이 사이트 자료(month_*.json · 외부 목록)에 오늘 들어갔는지 = 외부 파일 날짜
  4. 음원 · 게임 IP · 해시태그: 키워드 세션이 만드는 recall_*.json 비율
결과: ops_check/기록/double_check_latest.md (사람이 읽는 표) · ops_check/기록/double_check.csv (날마다 쌓임)
직접 실행: python3 ops_check/double_check.py
"""
import csv, datetime as dt, json, re, sqlite3, subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "ops_check" / "기록"
# 놓친 영상 장부(성장형 · 12/16 사용자 지시): 한 번이라도 놓친 영상이 계속 남음 → 계정 추적 · 키워드가 읽어 계정 · 검색어를 보강.
# 장부에 오른 영상은 나중에 채워져도 '잡음'으로 세지 않아요(채워 넣어서 비율이 오르는 일 방지 · '미리 잡은 비율'만 셈).
LEDGER = ROOT / "market_ext" / "double_check_missed.json"
NAME = "㉘ 외부 더블 체크"
KST = dt.timezone(dt.timedelta(hours=9))
STALE_DAYS = 2
TOP = 20

# (화면 이름, 플랫폼, data/market 파일 앞부분, 위 몇 개)
SOURCES = [
    ("chartslist 쇼츠 · 한국", "youtube", "chartslist_youtube_shorts_kr", TOP),
    ("chartslist 쇼츠 · 미국", "youtube", "chartslist_youtube_shorts_us", TOP),
    ("chartslist 쇼츠 · 일본", "youtube", "chartslist_youtube_shorts_jp", TOP),
    ("chartslist 쇼츠 · 브라질", "youtube", "chartslist_youtube_shorts_br", TOP),
    ("chartslist 쇼츠 · 영국", "youtube", "chartslist_youtube_shorts_gb", TOP),
    ("buzzlytics 주간", "youtube", "buzzlytics_youtube_weekly", TOP),
    ("vosscore 일간", "youtube", "vosscore_youtube_daily", TOP),
    ("buzzlytics 주간", "tiktok", "buzzlytics_tiktok_weekly", TOP),
    ("vosscore 일간", "tiktok", "vosscore_tiktok_daily", TOP),
    ("buzzlytics 주간", "instagram", "buzzlytics_instagram_weekly", TOP),
    ("vosscore 일간", "instagram", "vosscore_instagram_daily", TOP),
]
PNAME = {"youtube": "YouTube", "tiktok": "TikTok", "instagram": "Instagram"}
IDRE = {
    "youtube": re.compile(r"(?:v=|shorts/|youtu\.be/)([\w-]{11})"),
    "tiktok": re.compile(r"/(?:video|photo)/(\d{8,})"),
    "instagram": re.compile(r"/(?:reel|reels|p|tv)/([\w-]{5,})"),
}


def git(*a):
    return subprocess.run(["git", "-C", str(ROOT), *a], capture_output=True, timeout=60)


def market(name):
    r = git("show", f"origin/main:data/market/{name}")
    try:
        return json.loads(r.stdout) if r.returncode == 0 else None
    except ValueError:
        return None


def latest_names():
    r = git("ls-tree", "--name-only", "origin/main", "data/market/")
    return sorted(Path(x).name for x in r.stdout.decode().splitlines())


def q(db, sql):
    try:
        c = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=10)
        try:
            return c.execute(sql).fetchall()
        finally:
            c.close()
    except sqlite3.Error:
        return []


def load_ledger():
    try:
        return json.loads(LEDGER.read_text(encoding="utf-8")).get("items") or {}
    except (OSError, ValueError):
        return {}


def save_ledger(items, today):
    keep = {k: v for k, v in items.items() if v.get("last_seen", "") >= (today - dt.timedelta(days=60)).isoformat()}
    tmp = LEDGER.with_suffix(".tmp")
    tmp.write_text(json.dumps({"updated": today.isoformat(), "items": keep}, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(LEDGER)


def own_data(names, today):
    """플랫폼 → {영상 id: (조회수 또는 None, 읽은 날짜 또는 None)} — 우리가 직접 모은 것만"""
    own = {p: {} for p in IDRE}

    def put(p, vid, views=None, day=None):
        if not vid:
            return
        old = own[p].get(vid)
        if old is None or (day and views and (not old[1] or str(day)[:10] >= old[1])):
            own[p][vid] = (views, str(day)[:10] if day else None)

    def from_url(p, u, views=None, day=None):
        m = IDRE[p].search(str(u or ""))
        if m:
            put(p, m[1], views, day)

    t = ROOT / "account_tracker" / "data" / "tracker.db"
    for (v,) in q(t, "select video_id from videos"):
        put("youtube", v)
    for v, views, d in q(t, "select video_id, views, max(date) from video_daily where views is not null group by video_id"):
        put("youtube", v, views, d)
    for (v,) in q(t, "select video_id from tt_videos"):
        put("tiktok", v)
    for v, views, d in q(t, "select video_id, views_max, last_seen from tt_tag_video"):
        put("tiktok", v, views, d)
    for v, views, d in q(t, "select video_id, views, max(date) from tt_video_daily where views is not null group by video_id"):
        put("tiktok", v, views, d)
    for (u,) in q(t, "select url from ig_tag_media"):
        from_url("instagram", u)
    for (u,) in q(t, "select url from ig_media"):
        from_url("instagram", u)
    for u, views, d in q(t, "select m.url, x.views, max(x.date) from ig_media m join ig_media_daily x on x.media_id = m.media_id where x.views is not null group by m.media_id"):
        from_url("instagram", u, views, d)
    for p, v, u, views, d in q(t, "select platform, video_id, url, views, read_at from at_videos where coalesce(src, '') != 'double_check'"):
        if p in own:
            put(p, v, views, d)
            from_url(p, u, views, d)

    # 대시보드 DB(origin/main 것)
    r = git("show", "origin/main:data/trends.db")
    if r.returncode == 0:
        tmp = OUT / ".double_check_trends.db"
        tmp.write_bytes(r.stdout)
        for p, e, u in q(tmp, "select platform, external_id, url from items where kind in ('video','shorts','week')"):
            if p in own:
                from_url(p, u)
                if p == "youtube" and re.fullmatch(r"[\w-]{11}", str(e or "")):
                    put(p, e)
        tmp.unlink(missing_ok=True)

    # YouTube '오늘' 표본(우리 검색) 최근 7일
    since = (today - dt.timedelta(days=7)).isoformat()
    for n in names:
        m = re.fullmatch(r"today_youtube_(\d{4}-\d{2}-\d{2})_\d{4}\.json", n)
        if m and m[1] >= since:
            for vid in set(IDRE["youtube"].findall(json.dumps(market(n) or {}))):
                put("youtube", vid)
    return own


def screen_check(names, now):
    """화면 검사(12/16 사용자 승인): 지금 빠르게 오르는 영상 · 사용자가 '왜 없나' 했던 영상이 YouTube '오늘 TOP' 자료(가장 새 today_youtube)에 있나.
    '수집했나'가 아니라 '사용자가 보는 목록에 갈 수 있나'를 봐요. 반환 (확인한 수, [(id, 시간당, 올린 지 h, 제목)])"""
    files = [n for n in names if re.fullmatch(r"today_youtube_\d{4}-\d{2}-\d{2}_\d{4}\.json", n)]
    d = market(files[-1]) if files else None
    shown = {str(x.get("id")) for x in ((d or {}).get("items") or []) if isinstance(x, dict)}
    t = ROOT / "account_tracker" / "data" / "tracker.db"
    rows = q(t, """select d.video_id, d.views, d.at, v.published, v.title from video_daily d join videos v on v.video_id = d.video_id
                   where d.views is not null and d.at is not null and d.date >= date('now', '-3 day') and v.published >= date('now', '-7 day')""")
    by = {}
    for vid, views, at, pub, title in rows:
        e = by.setdefault(vid, {"pub": pub, "title": title or "", "r": []})
        e["r"].append((dt.datetime.fromisoformat(at), views))
    fast = []
    for vid, e in by.items():
        r = sorted(e["r"])
        last = r[-1]
        prev = [x for x in r if (last[0] - x[0]).total_seconds() >= 4 * 3600]
        if not prev or (now - last[0]).total_seconds() > 18 * 3600:
            continue
        p = prev[-1]
        vph = (last[1] - p[1]) / ((last[0] - p[0]).total_seconds() / 3600)
        age = (now - dt.datetime.fromisoformat(e["pub"].replace("Z", "+00:00"))).total_seconds() / 3600
        if age <= 7 * 24:
            fast.append((vph, vid, age, e["title"][:60]))
    fast.sort(reverse=True)
    try:
        seeds = {str(x.get("id")) for x in json.loads((ROOT / "ops_check" / "recall_seeds.json").read_text(encoding="utf-8")).get("videos", [])}
    except (OSError, ValueError, AttributeError):
        seeds = set()
    want = [f for i, f in enumerate(fast) if (i < 20 and f[0] >= 200_000) or (f[1] in seeds and f[0] >= 100_000)]
    return len(want), [(vid, round(vph), round(age), title) for vph, vid, age, title in want if vid not in shown]


def run(now=None):
    now = now or dt.datetime.now(KST)
    today = now.date()
    git("fetch", "-q", "origin", "main")
    names = latest_names()
    own = own_data(names, today)
    ledger = load_ledger()
    rows, stale, missed, odd = [], [], [], []
    for label, p, prefix, top in SOURCES:
        files = [n for n in names if re.fullmatch(re.escape(prefix) + r"_\d{4}-\d{2}-\d{2}\.json", n)]
        d = market(files[-1]) if files else None
        items = [i for i in ((d or {}).get("items") or []) if isinstance(i, dict) and i.get("id")][:top]
        if not items:
            stale.append(f"{PNAME[p]} {label} 자료 없음")
            continue
        fday = dt.date.fromisoformat(files[-1][-15:-5])
        if (today - fday).days > STALE_DAYS:
            stale.append(f"{PNAME[p]} {label} {fday.month}/{fday.day} 이후 멈춤")
        caught = compared = close = 0
        for i in items:
            key = f"{p}:{i['id']}"
            o = own[p].get(str(i["id"]))
            if o is None or key in ledger:
                e = ledger.setdefault(key, {"platform": p, "id": str(i["id"]), "url": i.get("url"), "first_missed": today.isoformat(), "sources": []})
                e.update(account=i.get("account") or i.get("channel") or e.get("account"), title=(i.get("title") or "")[:160], tags=re.findall(r"#([^\s#]{2,40})", str(i.get("title") or ""))[:15],
                         views=i.get("views"), posted=i.get("posted") or i.get("published") or e.get("posted"), last_seen=today.isoformat())
                if f"{prefix}" not in e["sources"]:
                    e["sources"].append(prefix)
                if len([m for m in missed if m[0] == p]) < 5:
                    missed.append((p, label, i.get("url"), i.get("views")))
                continue
            caught += 1
            ours, day, ext = o[0], o[1], i.get("views")
            if ours and ext and day and (fday - dt.date.fromisoformat(day)).days <= 2:
                compared += 1
                ratio = ours / ext
                if 0.7 <= ratio <= 1.43:
                    close += 1
                elif ratio < 0.5 or ratio > 2:
                    odd.append((p, i.get("url"), ours, ext, label))
        rows.append(dict(platform=p, source=label, date=fday.isoformat(), n=len(items), caught=caught,
                         pct=round(caught * 100 / len(items)), compared=compared, close=close))
    save_ledger(ledger, today)
    extra = []
    for f, label in (("recall_music.json", "음원 (외부 차트 위 10곡)"), ("recall_ip.json", "게임 IP (Let's Play Index 위 30)"), ("recall_hashtag.json", "해시태그 (외부 영상 상위 태그)")):
        d = market(f)
        if not d:
            continue
        if "recall_pct" in d:
            extra.append((label, f"{d['recall_pct']}%", str(d.get("updated", ""))[:10]))
        else:
            parts = [f"{PNAME[k]} {d[k].get('recall_pct')}%" for k in ("tiktok", "instagram") if isinstance(d.get(k), dict)]
            extra.append((label, " · ".join(parts), str(d.get("updated", ""))[:10]))
    screen = screen_check(names, now)
    return dict(at=now.strftime("%Y-%m-%d %H:%M"), rows=rows, stale=stale, missed=missed, odd=odd, extra=extra, screen=screen)


def write(res):
    OUT.mkdir(exist_ok=True)
    L = [f"# 외부 더블 체크 {res['at']}", "",
         "## 0. 화면 검사: 지금 빠르게 오르는 영상이 '오늘 TOP' 자료에 있나", "",
         f"확인한 영상 {res['screen'][0]}개 · 빠진 것 {len(res['screen'][1])}개"]
    L += [f"- ❌ 시간당 {v / 1e4:,.0f}만 · 올린 지 {a}시간 · {t} · https://www.youtube.com/watch?v={i}" for i, v, a, t in res["screen"][1][:10]]
    L += ["", "## 0-1. 놓친 영상 자동 보강 (계정 추적 · double_check_fill.json)", ""]
    try:
        fill = json.loads((ROOT / "market_ext" / "double_check_fill.json").read_text(encoding="utf-8"))
        for k, nm in (("youtube", "YouTube"), ("tiktok", "TikTok"), ("instagram", "Instagram")):
            pf = (fill.get("platforms") or {}).get(k) or {}
            L += [f"- {nm}: 놓친 영상 {pf.get('ledger', 0)}개 중 {pf.get('filled_videos', 0)}개 채움 · 자동 추가 계정 {pf.get('active', 0)}곳 · 뺀 계정 {pf.get('removed', 0)}곳 · 추가 뒤 먼저 잡은 큰 영상 {pf.get('caught_new', 0)}개"]
    except (OSError, ValueError):
        L += ["- 숫자 파일이 아직 없어요"]
    L += ["", "## 1. 외부 상위 영상을 우리가 직접 모은 자료에서도 찾았나 · 조회수가 맞나", "",
         "| 플랫폼 | 외부 사이트 | 자료 날짜 | 우리도 가진 것 | 조회수 맞음(±30%) |", "|---|---|---|---|---|"]
    for r in res["rows"]:
        num = f"{r['close']}/{r['compared']}" if r["compared"] else "비교할 값 없음"
        L.append(f"| {PNAME[r['platform']]} | {r['source']} | {r['date'][5:]} | {r['caught']}/{r['n']} ({r['pct']}%) | {num} |")
    if res["extra"]:
        L += ["", "## 2. 음원 · 게임 · 해시태그", "", "| 항목 | 우리가 담은 비율 | 잰 날 |", "|---|---|---|"]
        L += [f"| {a} | {b} | {c[5:]} |" for a, b, c in res["extra"]]
    L += ["", "## 3. 조회수가 2배 넘게 다른 영상"]
    L += [f"- {PNAME[p]} · 우리 {o:,} vs {s} {e:,} · {u}" for p, u, o, e, s in res["odd"][:10]] or ["- 없음"]
    L += ["", "## 4. 외부에는 있는데 우리가 못 모은 영상(플랫폼별 5개까지)"]
    L += [f"- {PNAME[p]} · {s} · {u}" + (f" · {v:,}회" if isinstance(v, int) else "") for p, s, u, v in res["missed"]] or ["- 없음"]
    L += ["", f"놓친 영상 장부: {len(load_ledger())}개 (market_ext/double_check_missed.json · 계정 추적과 키워드가 읽어 보강)"]
    L += ["", "## 5. 멈춘 외부 자료"]
    L += [f"- {x}" for x in res["stale"]] or ["- 없음"]
    (OUT / "double_check_latest.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    p = OUT / "double_check.csv"
    new = not p.exists()
    with p.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["at", "platform", "source", "data_date", "n", "caught", "pct", "compared", "close"])
        for r in res["rows"]:
            w.writerow([res["at"], r["platform"], r["source"], r["date"], r["n"], r["caught"], r["pct"], r["compared"], r["close"]])


def summary(res):
    out = []
    for p in ("youtube", "tiktok", "instagram"):
        rs = [r for r in res["rows"] if r["platform"] == p]
        n, c = sum(r["n"] for r in rs), sum(r["caught"] for r in rs)
        k, ok = sum(r["compared"] for r in rs), sum(r["close"] for r in rs)
        if n:
            out.append(f"{PNAME[p]} 잡음 {c * 100 // n}%" + (f" · 숫자 맞음 {ok}/{k}" if k else ""))
    return " / ".join(out)


def check(add, ideas, now):
    if 12 <= now.hour < 17:  # 하루 2번: 아침 10:50 · 저녁 18:50 검진에서만
        return
    res = run(now)
    write(res)
    lost = res["screen"][1]
    warn = bool(res["stale"]) or len(res["odd"]) >= 5 or bool(lost)
    msg = summary(res)
    if lost:
        ex = " · ".join(f"{i}(시간당 {v // 10000}만)" for i, v, _a, _t in lost[:3])
        msg = f"'오늘 TOP' 에 없는 빠른 영상 {len(lost)}개: {ex} / " + msg
        ideas.append(("유튜브 월별 인기 영상 · 트렌드 대시보드", "화면에서 빠짐", f"빠르게 오르는 영상 {len(lost)}개가 '오늘 TOP' 자료에 없음: {ex} → 후보 · 자르는 기준 확인"))
    if res["stale"]:
        msg += " · 멈춘 외부 자료: " + ", ".join(res["stale"][:4])
        ideas.append(("키워드 랭킹 · 자료 만들기", "외부 자료 멈춤", ", ".join(res["stale"][:4]) + " → 그 외부 순위 수집 확인"))
    if len(res["odd"]) >= 5:
        msg += f" · 조회수 2배 넘게 다른 영상 {len(res['odd'])}개"
        ideas.append(("계정 추적 관리", "조회수 차이", f"외부와 2배 넘게 다른 영상 {len(res['odd'])}개 → ops_check/기록/double_check_latest.md 3절의 값 다시 읽기"))
    add("warn" if warn else "ok", NAME, msg + " → ops_check/기록/double_check_latest.md")


if __name__ == "__main__":
    res = run()
    write(res)
    print((OUT / "double_check_latest.md").read_text(encoding="utf-8"))
