"""바깥 Instagram 게시물 표지 · 계정 소개 찾기(12/8 · 총괄 지시 · 비용 0 · 새 권한 X)

- 대상: 대시보드 저장소 data/market 의 Instagram 게시물 줄(이번 달 TOP month_instagram · Spytrend · 브리프 · 주제 대표 등)에서
  게시물 주소(/p/ · /reel/)와 계정 이름이 같이 있는 것. 계정 이름이 없는 줄(Spytrend 대부분)은 찾을 수 없어 '계정 모름'으로 적어요.
- 방법: 계정마다 business_discovery 1번(기존 IG 수집과 같은 호출 · 최근 게시물 25개 + biography · name · website · caption)
  → 같은 permalink 의 thumbnail_url(없으면 사진 media_url) → 맥 사본 data/thumbs/ig/x_<코드>.jpg
- 한도: 하루 40계정 · Instagram 수집(instagram.collect) 끝에 남는 몫만 · 사용률 USAGE_STOP_LOOKUP% 넘으면 바로 멈춤 · 한도 오류면 그날 멈춤.
- 다시 묻기: 개인 계정 · 없는 계정(못 찾음) 30일 · 게시물을 25개 안에서 못 찾음 7일 · 다 찾은 계정은 새 대상 게시물이 생길 때만.
- 결과(맥 안 · 공개 프로페셔널 계정의 공개 글 · 팀 자료 아님):
  data/ig_cover_lookup.json = {at, rule, items:{게시물 주소: {thumb: 'ig/x_코드.jpg'|null, status, account, at}}}
  data/ig_account_profile.json = {계정: {bio, name, website, captions:[…25], at} | {status:'못 찾음', at}}
  원문은 밖에 올리지 않아요(키워드 세션이 나라만 추정해 올림).
"""
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
COVER_F = HERE / "data" / "ig_cover_lookup.json"
PROFILE_F = HERE / "data" / "ig_account_profile.json"
KST = timezone(timedelta(hours=9))
DAILY_MAX = 40
USAGE_STOP_LOOKUP = 70   # 정기 수집 멈춤(80)보다 먼저 멈춰 정기 몫을 남김
RETRY_NOTPRO = 30
RETRY_MISS = 7
POST_RE = re.compile(r"https://(?:www\.)?instagram\.com/(?:[A-Za-z0-9._]{1,30}/)?(?:p|reel|reels)/([A-Za-z0-9_-]{5,40})")
NAME_RE = re.compile(r"[A-Za-z0-9._]{1,30}")
CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
FIELDS = ("business_discovery.username({u}){{username,name,biography,website,"
          "media.limit(25){{caption,media_type,permalink,thumbnail_url,media_url}}}}")
MARKET_RE = re.compile(r"(month_instagram_\d{4}-\d{2}|spytrend_\d{4}-\d{2}-\d{2}|brief_\d{4}-\d{2}-\d{2}|hints_\d{4}-\d{2}-\d{2}|video_explain|"
                       r"buzzlytics_instagram_weekly_\d{4}-\d{2}-\d{2}|vosscore_instagram_(?:daily|weekly|monthly)_\d{4}-\d{2}-\d{2})\.json")


def now():
    return datetime.now(KST)


def ensure(conn):
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS ig_lookup (handle TEXT PRIMARY KEY, status TEXT, at TEXT, next_at TEXT);
    CREATE TABLE IF NOT EXISTS ig_lookup_log (date TEXT, handle TEXT, PRIMARY KEY (date, handle));
    """)


def _kind_of(name):
    m = re.match(r"(.+?)_\d{4}-\d{2}(?:-\d{2})?\.json$", name)
    return m.group(1) if m else name


def _market_files():
    """{종류: (이름, dict)} — 종류마다 가장 최근 파일(대시보드 저장소 최신본 git → 없으면 작업 폴더)"""
    import discover
    names = {}
    try:
        r = discover._git("ls-tree", "--name-only", f"{discover.REF}:data/market/")
        for n in r.stdout.decode().split() if r.returncode == 0 else []:
            if MARKET_RE.fullmatch(n):
                names[n] = "git"
    except Exception:
        pass
    for f in (ROOT / "data" / "market").glob("*.json"):
        if MARKET_RE.fullmatch(f.name) and f.name not in names:
            names[f.name] = "wt"
    for f in (ROOT / "market_ext").glob("spytrend_*.json"):  # 비서가 막 쓴 Spytrend(키워드 세션이 올리기 전 · 릴스 줄의 account · 12/8 총괄)
        if MARKET_RE.fullmatch(f.name):
            names[f.name] = "ext"  # 같은 이름이면 원본(비서가 account 를 더 적었을 수 있음)을 먼저
    best = {}
    for n in sorted(names):
        best[_kind_of(n)] = n  # 이름 정렬 = 날짜 정렬 → 마지막이 최신
    out = {}
    for k, n in best.items():
        try:
            if names[n] == "git":
                r = discover._git("show", f"{discover.REF}:data/market/{n}", timeout=30)
                if r.returncode != 0:
                    continue
                out[k] = (n, json.loads(r.stdout.decode("utf-8")))
            else:
                out[k] = (n, json.loads((ROOT / ("market_ext" if names[n] == "ext" else "data/market") / n).read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return out


def targets():
    """→ ({계정: {코드: 게시물 주소}}, {게시물 주소: 출처}, 계정 모르는 주소 [(주소, 출처)])"""
    by_h, src, unknown = {}, {}, []

    def walk(v, kind):
        if isinstance(v, dict):
            u = next((x for x in (v.get("url"), v.get("permalink"), v.get("link")) if isinstance(x, str)), None)
            m = POST_RE.match(u or "")
            if m:
                code = m.group(1)
                url = f"https://www.instagram.com/{'reel' if '/reel' in u else 'p'}/{code}/"
                acc = next((x for x in (v.get("account"), v.get("author"), v.get("username"), v.get("handle"), v.get("owner"))
                            if isinstance(x, str) and x.strip()), None)
                acc = acc.strip().lstrip("@").lower() if acc else None
                if acc in ("none", "null", "undefined", "unknown", "-", "nan"):  # 비서 파일의 빈 값 글자(12/8 spytrend 'None')
                    acc = None
                src.setdefault(url, kind)
                if acc and NAME_RE.fullmatch(acc):
                    by_h.setdefault(acc, {})[code] = url
                elif url not in {x for x, _ in unknown}:
                    unknown.append((url, kind))
            for x in v.values():
                walk(x, kind)
        elif isinstance(v, list):
            for x in v:
                walk(x, kind)
    for kind, (_n, d) in _market_files().items():
        walk(d, kind)
    known = {u for posts in by_h.values() for u in posts.values()}
    unknown = [(u, k) for u, k in unknown if u not in known]
    return by_h, src, unknown


def _load(p):
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(p, d):
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)


def _txt(v, n):
    return CTRL.sub("", v if isinstance(v, str) else "").strip()[:n]


def run(conn, log=print, limit=DAILY_MAX):
    """하루 limit 계정까지 · 반환 {"read", "notpro", "covers", "stopped"}"""
    import instagram
    import thumbs
    ensure(conn)
    t0 = now()
    day, iso = t0.strftime("%Y-%m-%d"), t0.isoformat(timespec="seconds")
    res = {"read": 0, "notpro": 0, "covers": 0, "stopped": None}
    try:
        import discover
        discover.refresh_sources()
    except Exception:
        pass
    by_h, src, unknown = targets()
    covers = _load(COVER_F)
    items = covers.get("items") if isinstance(covers.get("items"), dict) else {}
    prof = _load(PROFILE_F)
    have = {}  # 이미 우리 DB 에 있는 게시물(추적 · 넓게 모음) → 호출 없이 그 사본
    for tbl in ("ig_media", "ig_tag_media"):
        try:
            for url, tf in conn.execute(f"SELECT url, thumb_file FROM {tbl} WHERE thumb_file IS NOT NULL"):
                mm = POST_RE.match(url or "")
                if mm:
                    have[mm.group(1)] = tf
        except sqlite3.Error:
            pass
    for h, posts in by_h.items():
        for code, u in posts.items():
            if code in have and not (items.get(u) or {}).get("thumb"):
                items[u] = {"thumb": have[code], "status": "찾음(우리 DB)", "account": h, "at": iso}
                res["covers"] += 1
    for u, k in unknown:  # 계정 이름이 없는 줄(Spytrend 등) — 찾을 길이 없음
        mm = POST_RE.match(u)
        if mm and mm.group(1) in have:
            items[u] = {"thumb": have[mm.group(1)], "status": "찾음(우리 DB)", "account": None, "at": iso, "from": k}
            continue
        items.setdefault(u, {"thumb": None, "status": "계정 모름", "account": None, "at": iso, "from": k})
    done_today = conn.execute("SELECT COUNT(*) FROM ig_lookup_log WHERE date=?", (day,)).fetchone()[0]
    state = {h: (st, nx) for h, st, nx in conn.execute("SELECT handle, status, next_at FROM ig_lookup")}
    own = {h.lower() for h in getattr(__import__("taste"), "OWN_IG", set())}
    order = []
    for h, posts in by_h.items():
        if h in own:
            continue
        st, nx = state.get(h, (None, None))
        pending = [u for u in posts.values() if not (items.get(u) or {}).get("thumb")]
        if st and nx and nx > iso:
            continue
        if st == "ok" and not pending and h in prof:
            continue  # 다 찾았고 소개도 있음 → 새 대상이 생길 때만
        order.append((-len(pending), h))
    order.sort()
    env = instagram._env()
    if not env.get("IG_PAGE_TOKEN") or not env.get("IG_USER_ID"):
        res["stopped"] = "열쇠 없음"
        order = []
    import time as _time
    t_end, bad_row = _time.monotonic() + 6 * 60, 0  # 한 번에 6분까지 · 연달아 8번 못 읽으면 멈춤(검토 12/8)
    try:
        _loop(conn, instagram, thumbs, order, by_h, items, prof, res, day, iso, t0, limit, done_today, t_end, log)
    finally:
        conn.commit()
        _save(COVER_F, {"at": iso, "rule": "바깥 IG 게시물(대시보드 data/market) → 그 계정 business_discovery 최근 25개의 같은 permalink 표지 → 맥 사본(data/thumbs/ig/x_코드.jpg) · "
                                           "개인 · 없는 계정 30일 · 25개 밖 7일 동안 다시 안 물음 · 계정 이름 없는 줄은 '계정 모름'",
                        "n": len(items), "found": sum(1 for x in items.values() if x.get("thumb")), "items": items})
        _save(PROFILE_F, prof)
    log(f"  · IG 표지 · 소개 찾기: 계정 {res['read']}곳 읽음 · 못 읽음 {res['notpro']} · 표지 {res['covers']}장"
        + (f" · 멈춤({res['stopped']})" if res["stopped"] else ""))
    return res


def _loop(conn, instagram, thumbs, order, by_h, items, prof, res, day, iso, t0, limit, done_today, t_end, log):
    import time as _time
    env = instagram._env()
    bad_row = 0
    for _n, h in order:
        if done_today >= limit:
            break
        if _time.monotonic() > t_end:
            res["stopped"] = "시간(6분) · 나머지는 다음에"
            break
        if bad_row >= 8:
            res["stopped"] = "연달아 8번 못 읽음"
            break
        if conn.execute("INSERT OR IGNORE INTO ig_lookup_log VALUES (?,?)", (day, h)).rowcount:
            done_today += 1
        try:
            d, usage = instagram._get(env["IG_USER_ID"], {"fields": FIELDS.format(u=h), "access_token": env["IG_PAGE_TOKEN"]})
            b = d.get("business_discovery")
            if not b:
                raise instagram.NotPro("프로페셔널 계정이 아님")
        except instagram.NotPro:
            nx = (t0 + timedelta(days=RETRY_NOTPRO)).isoformat(timespec="seconds")
            conn.execute("INSERT OR REPLACE INTO ig_lookup VALUES (?,?,?,?)", (h, "notpro", iso, nx))
            prof[h] = {"status": "못 찾음", "why": "개인 · 없는 계정", "at": iso}
            for u in by_h[h].values():
                if not (items.get(u) or {}).get("thumb"):
                    items[u] = {"thumb": None, "status": "못 찾음(개인 · 없는 계정)", "account": h, "at": iso}
            res["notpro"] += 1
            bad_row += 1
            conn.commit()
            continue
        except Exception as e:
            msg = str(e)[:120]
            if "한도" in msg or "열쇠" in msg:
                res["stopped"] = msg
                log(f"  ⚠ IG 표지 찾기 멈춤: {msg}")
                break
            conn.execute("INSERT OR REPLACE INTO ig_lookup VALUES (?,?,?,?)", (h, "error", iso, (t0 + timedelta(days=1)).isoformat(timespec="seconds")))
            bad_row += 1
            conn.commit()
            continue
        bad_row = 0
        res["read"] += 1
        media = (b.get("media") or {}).get("data") or []
        prof[h] = {"bio": _txt(b.get("biography"), 600), "name": _txt(b.get("name"), 120),
                   "website": _txt(b.get("website"), 300) if str(b.get("website") or "").startswith(("http://", "https://")) else "",
                   "captions": [_txt(m.get("caption"), 600) for m in media[:25] if isinstance(m, dict)], "at": iso}
        found = {}
        for m in media:
            mm = POST_RE.match(str(m.get("permalink") or ""))
            if mm and mm.group(1) in by_h[h]:
                cands = [m.get("thumbnail_url")] + ([m.get("media_url")] if m.get("media_type") != "VIDEO" else [])
                cands = [c for c in cands if thumbs.ok_url(c)]
                r = thumbs.fetch("ig", "x_" + mm.group(1)[:38], cands) if cands else None
                found[mm.group(1)] = r
        miss = 0
        for code, u in by_h[h].items():
            if (items.get(u) or {}).get("thumb"):
                continue
            r = found.get(code)
            if r:
                items[u] = {"thumb": r, "status": "찾음", "account": h, "at": iso}
                res["covers"] += 1
            else:
                miss += 1
                items[u] = {"thumb": None, "status": "못 찾음(최근 25개 밖 · 그림 주소 없음)" if code not in found else "못 찾음(그림 주소 없음)",
                            "account": h, "at": iso}
        nx = (t0 + timedelta(days=RETRY_MISS)).isoformat(timespec="seconds") if miss else None
        conn.execute("INSERT OR REPLACE INTO ig_lookup VALUES (?,?,?,?)", (h, "ok", iso, nx))
        conn.commit()
        if usage and usage >= USAGE_STOP_LOOKUP:
            res["stopped"] = f"사용률 {usage}%"
            log(f"  · IG 표지 찾기: 사용률 {usage}% → 나머지는 다음에")
            break


if __name__ == "__main__":
    import sys
    c = sqlite3.connect(HERE / "data" / "tracker.db", timeout=60)
    if "--list" in sys.argv:
        bh, s, unk = targets()
        print(len(bh), sum(len(v) for v in bh.values()), len(unk))
    else:
        print(run(c))
