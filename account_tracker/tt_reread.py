"""TikTok 바깥 순위 위 50 다시 읽기(12/8 · 12/14 20 → 50 · 총괄 승인 · 비용 0 · Apify X)

- 대상: 대시보드 저장소 data/market 의 vosscore_tiktok_weekly_날짜.json · buzzlytics_tiktok_weekly_날짜.json 최신 파일에서
  '@작성자/video/번호' 주소만 모아 순위 순으로 합쳐 50개까지(같은 번호는 한 번 · 12/14 월간 더하고 20 → 50).
- 언제: 맥 TikTok 수집(collect.py --tiktok-only) 앞에서 하루 1번 · 08:40 칸은 오늘 vosscore 파일이 올라왔을 때만, 아니면 14:40 칸(12/15 총괄).
- 순서: ① 최신 vosscore 주간 위 20 + buzzlytics 위 20 합집합 30(대시보드 view_coverage 와 같은 기준) ② vosscore 월간 · 나머지 순위로 50.
- 어떻게: yt-dlp 로 영상 하나씩(-J · 영상 파일 X · 쿠키 · 로그인 X) · 5~9초 쉼.
  403 · 429 · 캡차 · 로그인 · 빈 결과가 2번 나오면 그날은 멈추고 blocked 에 적어요(우회 안 함).
- 결과: ../market_ext/tt_reread_YYYY-MM-DD.json = {read_at, items:{번호:{url, views, likes, published, read_at, listed:{출처: 사이트 값}}}, blocked}
  바깥 영상이라 팀 자료 아님 · 키워드 세션이 data/market 으로 올림.
"""
import json
import random
import re
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUTDIR = ROOT / "market_ext"
KST = timezone(timedelta(hours=9))
SOURCES = ("vosscore_tiktok_weekly", "vosscore_tiktok_monthly", "buzzlytics_tiktok_weekly")  # 12/14 총괄: 월간 더함
FIRST_TOP = 20   # 대시보드 기준: 출처마다 위 20
FIRST_MAX = 40   # 그 합집합 상한(12/14 총괄 '위 30' → 대시보드가 고르는 30줄을 다 덮게 합집합 전부 · 최대 40)
MAX_N = 50  # 12/14 총괄 · 조회수 대조 표본 20개 이상(위 20 → 위 50 · 비용 0)
PAUSE = (5, 9)
STOP_AFTER = 2
MORNING_UNTIL = 13          # 08:40 칸(맥이 늦게 깨어 따라잡은 경우 포함)만 · 오후 칸에는 안 돎
URL_RE = re.compile(r"https://(?:www\.)?tiktok\.com/@([A-Za-z0-9._]{1,40})/video/(\d{8,25})")
SKIP_RE = re.compile(r"may not be comfortable|IP address is blocked from accessing this post|Video not available|status code 10231|private", re.I)  # 그 영상만 못 봄(나이 · 지역 · 지움) → 막힘으로 안 셈 · 우회 X
SKIP_FILE = HERE / "data" / "tt_reread_skip.json"  # 그 영상만 못 보는 영상(지역 · 나이 · 지움) → {번호: {why, at}} · 30일 뒤 다시 시도(12/14 총괄 승인)
SKIP_DAYS = 30


def skip_load():
    try:
        d = json.loads(SKIP_FILE.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def skip_save(d):
    cut = (now() - timedelta(days=SKIP_DAYS)).strftime("%Y-%m-%d")
    d = {k: v for k, v in d.items() if isinstance(v, dict) and str(v.get("at") or "") >= cut}  # 30일 지난 줄은 지움 → 다시 시도
    tmp = SKIP_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(SKIP_FILE)


def skip_why(msg):
    m = str(msg or "")
    return ("지역에서 못 봄" if re.search(r"IP address is blocked", m, re.I) else "나이 확인 글" if re.search(r"not be comfortable", m, re.I)
            else "지워짐 · 비공개" if SKIP_RE.search(m) else None)


BLOCK_RE = re.compile(r"\b(403|429)\b|forbidden|too many requests|captcha|verify|login|log in|sign in", re.I)


def now():
    return datetime.now(KST)


def _latest(prefix):
    """대시보드 저장소 최신본(discover 의 git 사본) · 작업 폴더 중 날짜가 가장 늦은 파일 → (이름, dict) | None"""
    import discover
    best = {}
    pat = re.compile(re.escape(prefix) + r"_(\d{4}-\d{2}-\d{2})\.json")
    try:
        r = discover._git("ls-tree", "--name-only", f"{discover.REF}:data/market/")
        for n in r.stdout.decode().split() if r.returncode == 0 else []:
            m = pat.fullmatch(n)
            if m:
                best[m.group(1)] = ("git", n)
    except Exception:
        pass
    for f in (ROOT / "data" / "market").glob(prefix + "_*.json"):
        m = pat.fullmatch(f.name)
        if m and m.group(1) not in best:
            best[m.group(1)] = ("wt", f.name)
    for day in sorted(best, reverse=True):
        kind, name = best[day]
        try:
            if kind == "git":
                r = discover._git("show", f"{discover.REF}:data/market/{name}", timeout=30)
                if r.returncode != 0:
                    continue
                return name, json.loads(r.stdout.decode("utf-8"))
            return name, json.loads((ROOT / "data" / "market" / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
    return None


def targets():
    """[(번호, 주소, {출처: {rank, views, likes, posted}})] · 순위 순으로 두 출처를 번갈아 합쳐 MAX_N 까지"""
    lists = []
    for src in SOURCES:
        got = _latest(src)
        items = got[1].get("items") if got and isinstance(got[1], dict) else None
        rows = []
        for it in items if isinstance(items, list) else []:
            if not isinstance(it, dict):
                continue
            m = URL_RE.fullmatch(str(it.get("url") or "").split("?")[0])
            if not m:
                continue
            rk = it.get("rank") if isinstance(it.get("rank"), int) else 999
            rows.append((rk, m.group(2), f"https://www.tiktok.com/@{m.group(1)}/video/{m.group(2)}",
                         {"file": got[0], "rank": rk, "views": it.get("views") if isinstance(it.get("views"), int) else None,
                          "likes": it.get("likes") if isinstance(it.get("likes"), int) else None,
                          "posted": it.get("posted") if isinstance(it.get("posted"), str) else None}))
        lists.append((src.split("_")[0] + ("_monthly" if src.endswith("monthly") else ""), sorted(rows)))  # 출처 이름: vosscore · vosscore_monthly · buzzlytics
    cut = (now() - timedelta(days=SKIP_DAYS)).strftime("%Y-%m-%d")
    skip = {k for k, v in skip_load().items() if isinstance(v, dict) and str(v.get("at") or "") >= cut}  # 못 보는 영상은 빼고 다음 순위로 채움
    lists = [(s, [r for r in rows if r[1] not in skip]) for s, rows in lists]
    out, seen = {}, []

    def put(src, row, cap):
        _rk, vid, url, listed = row
        if vid not in out:
            if len(out) >= cap:
                return
            out[vid] = (url, {})
            seen.append(vid)
        out[vid][1][src] = listed
    # ① 대시보드와 같은 기준 먼저(12/15 · 총괄): 최신 vosscore 주간 위 20 + buzzlytics 위 20 합집합 · 30까지
    first = sorted(((r[3].get("views") or 0, s, r) for s, rows in lists if s in ("vosscore", "buzzlytics") for r in rows[:FIRST_TOP]),
                   key=lambda t: -t[0])  # 대시보드 _tt_outside 처럼 조회수 큰 순(그 화면 30줄이 맨 앞)
    for _v, src, row in first:
        put(src, row, FIRST_MAX)
    # ② 그다음 vosscore 월간 · 나머지 순위로 MAX_N 까지(이미 넣은 영상은 출처만 더함)
    rest = [(s, rows) for s, rows in lists if s == "vosscore_monthly"] + [(s, rows[FIRST_TOP:]) for s, rows in lists if s != "vosscore_monthly"]
    for i in range(max((len(r) for _s, r in rest), default=0)):
        for src, rows in rest:
            if i < len(rows):
                put(src, rows[i], MAX_N)
    return [(v, out[v][0], out[v][1]) for v in seen]


def fresh_today():
    """오늘 날짜 vosscore 주간 파일이 올라왔나(아침 08:40 에는 비서 09:00 읽기 전이라 어제 파일뿐 → 오후 14:40 칸에서 읽음)"""
    got = _latest("vosscore_tiktok_weekly")
    return bool(got and now().strftime("%Y-%m-%d") in got[0])


def read_one(url):
    from tiktok import YTDLP
    cmd = [YTDLP, "--ignore-config", "--no-cookies", "--no-cookies-from-browser", "--skip-download", "-J", "--no-warnings", "--", url]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
    if r.returncode != 0:
        err = (r.stderr or "").strip().splitlines()
        raise RuntimeError((err[-1] if err else f"yt-dlp 종료 코드 {r.returncode}")[:200])
    d = json.loads(r.stdout or "{}")
    if not isinstance(d, dict) or not d.get("id"):
        raise RuntimeError("빈 결과")
    ts = d.get("timestamp")
    pub = datetime.fromtimestamp(ts, KST).strftime("%Y-%m-%d") if isinstance(ts, (int, float)) else None
    if not pub and isinstance(d.get("upload_date"), str) and len(d["upload_date"]) == 8:
        u = d["upload_date"]
        pub = f"{u[:4]}-{u[4:6]}-{u[6:]}"
    iv = lambda k: d.get(k) if isinstance(d.get(k), int) and d.get(k) >= 0 else None
    return {"views": iv("view_count"), "likes": iv("like_count"), "comments": iv("comment_count"), "published": pub,
            "author": str(d.get("uploader") or d.get("channel") or "")[:40], "desc": str(d.get("description") or d.get("title") or "")[:300],
            "create": ts if isinstance(ts, (int, float)) else None, "cover": _cover(d)}


def _cover(d):
    """보통 크기 표지(cover → dynamicCover) 먼저 · yt-dlp 'thumbnail' 은 원본(약 7MB PNG)이라 3MB 상한에 걸려 매 회차 헛받기였음(12/15)"""
    try:
        from tiktok import cover_cands
        c = [u for u in cover_cands(d) if u.startswith("https://")]
        if c:
            return c[0]
    except Exception:  # noqa: BLE001
        pass
    return d.get("thumbnail") if isinstance(d.get("thumbnail"), str) else None


NET_RE = re.compile(r"curl: \((6|7|28|35|52|56)\)|Could not resolve host|timed out|Operation too slow|Network is unreachable", re.I)
NET_STOP = 3   # 인터넷 끊김(맥 쪽 DNS · 연결)이 연달아 3번이면 멈춤 · TikTok 막힘으로 세지 않음(12/14 저녁 DNS 끊김 47/50)


def run(log=print, force=False):
    """하루 1번(오늘 파일이 있으면 건너뜀) → 반환 {"file", "n", "blocked"} | None"""
    day = now().strftime("%Y-%m-%d")
    out_f = OUTDIR / f"tt_reread_{day}.json"
    if not force and out_f.exists():
        return None
    import blockflag
    if not force and blockflag.stopped("tiktok"):  # 12/16 막혔을_때.md: 오늘 TikTok 이 막힌 날이면 다시 안 부름
        log("  · TikTok 바깥 다시 읽기: 오늘은 TikTok 이 막힌 날이라 쉬어요(내일 다시)")
        return None
    try:
        import discover
        discover.refresh_sources()
    except Exception:
        pass
    if not force and now().hour < MORNING_UNTIL and not fresh_today():  # 12/15 총괄: 아침엔 오늘 파일이 있어야 · 없으면 오후 14:40 칸에서(그때는 있는 최신으로)
        log("  · TikTok 바깥 다시 읽기: 오늘 vosscore 파일이 아직 없어 오후 칸(14:40)에 읽어요")
        return None
    tg = targets()
    if not tg:
        log("  · TikTok 바깥 위 50 다시 읽기: 대상 파일이 없어요(vosscore · buzzlytics)")
        return None
    items, fails, blocked, skipped, net = {}, 0, None, {}, 0
    for i, (vid, url, listed) in enumerate(tg):
        if i:
            time.sleep(random.uniform(*PAUSE))
        at = now().isoformat(timespec="minutes")
        try:
            got = read_one(url)
            if got["views"] is None and got["likes"] is None:
                raise RuntimeError("빈 결과")
            items[vid] = {"url": url, **got, "read_at": at, "listed": listed}
            net = 0
        except Exception as e:
            msg = str(e)[:160]
            if NET_RE.search(msg):
                net += 1
                items[vid] = {"url": url, "views": None, "likes": None, "published": None, "read_at": at, "listed": listed, "error": msg}
                if net >= NET_STOP:
                    log(f"  ⚠ TikTok 바깥 다시 읽기: 인터넷 끊김 {net}번 연달아 → 멈춤(막힘 아님 · 다음 칸에 다시)")
                    break
                continue
            net = 0
            if not SKIP_RE.search(msg) and (BLOCK_RE.search(msg) or "빈 결과" in msg):
                fails += 1
                if fails >= STOP_AFTER:
                    blocked = {"at": at, "after": i + 1, "why": msg}
                    log(f"  ⚠ TikTok 바깥 다시 읽기: 막힘 {fails}번 → 오늘은 멈춤({msg[:60]})")
                    blockflag.stop("tiktok", msg[:120], log)
                    break
            items[vid] = {"url": url, "views": None, "likes": None, "published": None, "read_at": at, "listed": listed, "error": msg}
            if skip_why(msg):
                skipped[vid] = {"why": skip_why(msg), "at": at[:10]}
    if skipped:
        try:
            sk = skip_load()
            sk.update(skipped)
            skip_save(sk)
        except OSError:
            pass
    OUTDIR.mkdir(exist_ok=True)
    try:  # 같은 날 다시 돌렸을 때 이번에 못 읽은 영상은 앞서 읽은 값을 남김(실패로 덮어쓰지 않기 · 12/14)
        old = json.loads(out_f.read_text(encoding="utf-8")).get("items") or {} if out_f.exists() else {}
        for k, v in old.items():
            if isinstance(v, dict) and v.get("views") is not None and (items.get(k) or {}).get("views") is None:
                items[k] = v
    except (OSError, ValueError, AttributeError):
        pass
    res = {"read_at": now().isoformat(timespec="minutes"), "source": "yt-dlp(계정 추적 맥 · 공개 정보 · 쿠키 X)",
           "rule": "vosscore 주간 · 월간 · buzzlytics 주간 TikTok 최신 파일의 @작성자/video/번호 · 순위 순 합쳐 50개까지 · 하루 1번 · 5~9초 쉼 · 막힘 2번이면 그날 멈춤",
           "items": items, "blocked": blocked}
    tmp = out_f.with_suffix(".tmp")
    tmp.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(out_f)
    ok = sum(1 for x in items.values() if x.get("views") is not None)
    log(f"  · TikTok 바깥 위 {MAX_N} 다시 읽기: {ok}/{len(tg)}개 읽음" + (" · 막힘으로 멈춤" if blocked else "") + f" → {out_f.name}")
    return {"file": out_f.name, "n": ok, "blocked": bool(blocked)}


AFTER_MAX = 120   # 오후 두 번째 읽기 상한(12/14 총괄 · 숫자 신뢰)
AFTER_FROM = 13   # 13시 뒤 칸(14:40)만


def _after_targets():
    """오후 두 번째 읽기 대상(같은 날 두 기록 → '지금 시간당'): ① 계정 추적 추천(recs.tiktok) ② 이번 달 TOP TikTok 위 60
    ③ 키워드 이번 달 목록(month_tiktok) 중 올린 지 7일 안 → [(번호, 주소)] · 겹치면 한 번"""
    out, seen = [], set()

    def add(vid, url):
        vid = str(vid or "")
        m = URL_RE.match(str(url or ""))
        if m and m.group(2) == vid and vid not in seen:
            seen.add(vid)
            out.append((vid, f"https://www.tiktok.com/@{m.group(1)}/video/{vid}"))
    try:
        r = json.loads((HERE / "web" / "report.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        r = {}
    month = now().strftime("%Y-%m")
    for v in ((r.get("recs") or {}).get("tiktok") or []):
        if isinstance(v, dict):
            add(v.get("id"), v.get("url"))
    top = [v for v in ((((r.get("monthly") or {}).get("data") or {}).get("tiktok") or {}).get(month) or []) if isinstance(v, dict)]
    for v in top[:60]:
        add(v.get("id"), v.get("url"))
    try:
        m = json.loads((ROOT / "data" / "market" / f"month_tiktok_{month}.json").read_text(encoding="utf-8"))
        cut = int(time.time()) - 7 * 86400
        rows = sorted((m.get("videos") or {}).values(), key=lambda x: -(x.get("views") or 0) if isinstance(x, dict) else 0)
        for v in rows:
            vid = str(v.get("id") or "") if isinstance(v, dict) else ""
            if vid.isdigit() and (int(vid) >> 32) >= cut:
                add(vid, v.get("url"))
    except (OSError, ValueError, AttributeError):
        pass
    return out[:AFTER_MAX]


def afternoon(log=print, force=False):
    """TikTok 오후 칸(14:40) 끝에 하루 1번: 추천 · TOP 영상을 한 번 더 읽어 vph_obs 에 기록(같은 날 두 번째 → '지금 시간당')
    · yt-dlp 영상 하나씩 · 5~9초 쉼 · 막힘 2번이면 멈춤 · 우회 X · 반환 읽은 수"""
    import sqlite3
    import vph
    if not force and now().hour < AFTER_FROM:
        return 0
    conn = sqlite3.connect(vph.DB, timeout=60)
    try:
        vph.ensure(conn)
        day = now().strftime("%Y-%m-%d")
        if not force and vph._meta(conn, "tt_after_day") == day:
            return 0
        tg = _after_targets()
        n = fails = 0
        for i, (vid, url) in enumerate(tg):
            if i:
                time.sleep(random.uniform(*PAUSE))
            try:
                got = read_one(url)
                if got["views"] is None:
                    raise RuntimeError("빈 결과")
                conn.execute("INSERT OR IGNORE INTO vph_obs VALUES ('tiktok',?,?,?,?,?)",
                             (vid, now().isoformat(timespec="seconds"), got["views"], got["likes"], got["comments"]))
                conn.commit()
                n += 1
            except Exception as e:  # noqa: BLE001
                msg = str(e)[:160]
                if not SKIP_RE.search(msg) and (BLOCK_RE.search(msg) or "빈 결과" in msg):
                    fails += 1
                    if fails >= STOP_AFTER:
                        log(f"  ⚠ TikTok 오후 두 번째 읽기: 막힘 {fails}번 → 오늘은 멈춤({msg[:60]})")
                        break
        vph._meta(conn, "tt_after_day", day)
        log(f"  · TikTok 오후 두 번째 읽기(추천 · TOP): {n}/{len(tg)}개")
        return n
    finally:
        conn.close()


if __name__ == "__main__":
    import sys
    if "--afternoon" in sys.argv:
        afternoon(force="--force" in sys.argv)
    else:
        run(force="--force" in sys.argv)
