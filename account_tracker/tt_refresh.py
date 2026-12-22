"""대시보드 TikTok 영상 숫자 매일 다시 읽기(12/15 · 사용자 승인 · 총괄 지시 · 비용 0)

- 왜: 대시보드 TikTok 영상 목록(Apify · 주 1회)이 며칠 지난 숫자를 보여서, 맥이 매일 숫자만 다시 읽어 줘요.
- 대상: 루트 data/trends.db(대시보드 저장소 · 읽기 전용)의 TikTok 영상(kind=video) 가장 최근 두 날짜 · 최근 · 순위 순 최대 150개.
- 어떻게: yt-dlp 한 프로세스로 10개씩(-j · 영상 파일 X · 쿠키 · 로그인 X) · 요청 사이 3초(영상 사이 약 6초) · 묶음 사이 5~8초.
  인터넷 끊김으로 멈추면 5분 쉬고 한 번 이어 읽기(12/15 총괄 · 끊김 보험).
  계정 추적이 오늘 이미 읽은 영상(tt_video_daily · 오늘 tt_reread 파일)은 그 값을 그대로 써요(두 번 부르지 않음).
- 멈춤: 403 · 429 · 캡차 · 로그인 요구가 2번이면 그날 멈춤(우회 X) · 인터넷 끊김 3번 연달아면 멈춤(막힘 아님).
- 끄기: account_tracker/tt_refresh.off 파일을 만들면 돼요.
- 결과: 루트 market_ext/tt_refresh_날짜.json = {"date","read_at","videos":[{"id","views","likes","comments","shares","read_at"}]}
  (git 밖 → 키워드 세션이 data/market/ 로 올림 → 대시보드가 영상 ID 로 숫자 덮어쓰기)
- 하루 1번: 오늘 파일이 이미 있으면 건너뜀. 08:40 TikTok 수집 회차 끝(놓치면 14:40 회차)에 붙어 돌아요(새 예약 0).
"""
import json
import random
import re
import sqlite3
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
TRENDS_DB = ROOT / "data" / "trends.db"
TRACKER_DB = HERE / "data" / "tracker.db"
OUTDIR = ROOT / "market_ext"
OFF = HERE / "tt_refresh.off"
KST = timezone(timedelta(hours=9))
MAX_N = 150
PAUSE = (5, 8)        # 묶음 사이 쉼(초)
BATCH = 10            # yt-dlp 한 프로세스가 읽는 영상 수(12/15 총괄 · 영상마다 새 프로세스 · 새 연결을 줄여 인터넷 끊김 보험)
SLEEP_REQ = 3         # 요청 사이 쉼(초) · 영상 하나 = 요청 2번 → 영상 사이 약 6~7초
NET_PAUSE = 300       # 인터넷 끊김으로 멈추면 5분 쉬고 한 번 이어 읽기
STOP_AFTER = 2
NET_STOP = 3
GONE_FILE = HERE / "data" / "tt_refresh_gone.json"  # 못 읽은 영상 중 '지워짐 · 비공개' 날짜 {영상ID: [날짜…]} (12/16 · 검사 직원 제안)
GONE_DAYS = 3        # 사흘 연속 '지워짐 · 비공개' → 대상에서 뺌(막힘 · 인터넷 끊김은 안 셈 · 다시 읽히면 기록 지움)
NOFMT_FILE = HERE / "data" / "tt_refresh_noformat.json"  # '영상 파일 없음'(사진 글 등) 날짜 {영상ID: [날짜…]}
NOFMT_DAYS = 7       # 이레 연속이면 다시 읽기만 멈춤(화면 · 자료는 그대로 · 12/16 총괄)
ID_RE = re.compile(r"^\d{8,25}$")
URL_RE = re.compile(r"^https://(?:www\.)?tiktok\.com/@[A-Za-z0-9._]{1,40}/video/\d{8,25}$")


def now():
    return datetime.now(KST)


def gone_load(path=GONE_FILE):
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def gone_streak(dates, day):
    s, n, d = set(dates or []), 0, datetime.fromisoformat(day).date()
    while d.isoformat() in s:
        n += 1
        d -= timedelta(days=1)
    return n


def dropped(day=None):
    """사흘 연속 '지워짐 · 비공개'인 영상 → {영상ID} (오늘 또는 어제까지 이어진 것)"""
    day = day or now().strftime("%Y-%m-%d")
    yday = (datetime.fromisoformat(day) - timedelta(days=1)).strftime("%Y-%m-%d")
    out = set()
    for path, need in ((GONE_FILE, GONE_DAYS), (NOFMT_FILE, NOFMT_DAYS)):
        out |= {v for v, ds in gone_load(path).items() if max(gone_streak(ds, day), gone_streak(ds, yday)) >= need}
    return out


def _fail_kind(msg, BLOCK_RE, NET_RE):
    """못 읽은 까닭 → (종류, 쉬운 말) · 종류 gone(지워짐 · 비공개) · region · age · block · net · noformat · other"""
    from tt_reread import skip_why
    m = str(msg or "")
    if NET_RE.search(m):
        return "net", "인터넷 끊김"
    w = skip_why(m)
    if w == "지워짐 · 비공개":
        return "gone", w
    if w:
        return ("region" if "지역" in w else "age"), w
    if BLOCK_RE.search(m):
        return "block", "막힘(403 · 캡차 · 속도 제한)"
    if re.search(r"no video formats|requested format", m, re.I):
        return "noformat", "영상 파일 없음(볼 수 없는 상태)"
    return "other", m[:80] or "응답 없음"


def targets():
    """[(영상ID, 주소)] · 가장 최근 두 수집 날짜 · 날짜 최신 → 순위 순 · 중복 없이 최대 MAX_N · 사흘 연속 지워짐 · 비공개는 뺌"""
    drop = dropped()
    c = sqlite3.connect(f"file:{TRENDS_DB}?mode=ro", uri=True, timeout=30)
    try:
        days = [r[0] for r in c.execute("SELECT DISTINCT date FROM items WHERE platform='tiktok' AND kind='video' ORDER BY date DESC LIMIT 2")]
        if not days:
            return []
        rows = c.execute(f"SELECT external_id, url FROM items WHERE platform='tiktok' AND kind='video' AND date IN ({','.join('?' * len(days))}) "
                         "ORDER BY date DESC, rank ASC", days).fetchall()
    finally:
        c.close()
    out, seen = [], set()
    for vid, url in rows:
        vid = str(vid or "").strip()
        m = re.search(r"/video/(\d{8,25})", url or "")
        if not ID_RE.match(vid) and m:
            vid = m.group(1)
        if not ID_RE.match(vid) or vid in seen or vid in drop:
            continue
        url = (url or "").split("?")[0]
        if not URL_RE.match(url):
            url = f"https://www.tiktok.com/@_/video/{vid}"
        seen.add(vid)
        out.append((vid, url))
        if len(out) >= MAX_N:
            break
    return out


def known_today(day):
    """계정 추적이 오늘 이미 읽은 숫자 {영상ID: {...}} (tt_video_daily · 오늘 tt_reread 파일)"""
    got = {}
    try:
        c = sqlite3.connect(f"file:{TRACKER_DB}?mode=ro", uri=True, timeout=30)
        for vid, v, l, cm, sh, at in c.execute("SELECT video_id, views, likes, comments, shares, at FROM tt_video_daily WHERE date=?", (day,)):
            if v is not None:
                got[str(vid)] = {"views": v, "likes": l, "comments": cm, "shares": sh, "read_at": (at or "")[:16] or None}
        c.close()
    except sqlite3.Error:
        pass
    try:
        items = json.loads((OUTDIR / f"tt_reread_{day}.json").read_text(encoding="utf-8")).get("items") or {}
        for vid, x in items.items():
            if isinstance(x, dict) and x.get("views") is not None and str(vid) not in got:
                got[str(vid)] = {"views": x.get("views"), "likes": x.get("likes"), "comments": x.get("comments"), "shares": x.get("shares"),
                                 "read_at": x.get("read_at")}
    except (OSError, ValueError, AttributeError):
        pass
    return got


VPH_MIN_H, VPH_MAX_H = 12, 24 * 7  # 시간당 증가는 두 읽기가 12시간 ~ 7일 떨어졌을 때만


def _ts(x):
    try:
        t = datetime.fromisoformat(str(x))
        return t if t.tzinfo else t.replace(tzinfo=KST)
    except (TypeError, ValueError):
        return None


def history(ids, day):
    """{영상ID: [(시각, 누적 조회수)]} · 오늘 전 읽기 · ① 지난 tt_refresh 파일 ② 계정 추적 tt_video_daily ③ 대시보드 수집(trends.db · 그날 09:15 로 봄)"""
    ids, h = set(ids), {}

    def put(vid, at, v):
        t = _ts(at)
        if vid in ids and t and isinstance(v, int) and v >= 0:
            h.setdefault(vid, []).append((t, v))
    for f in sorted(OUTDIR.glob("tt_refresh_*.json"))[-10:]:
        if f.stem.endswith(day):
            continue
        try:
            for x in json.loads(f.read_text(encoding="utf-8")).get("videos") or []:
                if isinstance(x, dict):
                    put(str(x.get("id")), x.get("read_at"), x.get("views"))
        except (OSError, ValueError, AttributeError):
            pass
    try:
        c = sqlite3.connect(f"file:{TRACKER_DB}?mode=ro", uri=True, timeout=30)
        q = ",".join("?" * len(ids))
        for vid, at, v in c.execute(f"SELECT video_id, at, views FROM tt_video_daily WHERE date<? AND video_id IN ({q})", (day, *ids)):
            put(str(vid), at, v)
        c.close()
    except sqlite3.Error:
        pass
    try:
        c = sqlite3.connect(f"file:{TRENDS_DB}?mode=ro", uri=True, timeout=30)
        for vid, d, ex in c.execute("SELECT external_id, date, extra FROM items WHERE platform='tiktok' AND kind='video' AND date<?", (day,)):
            try:
                put(str(vid), f"{d}T09:15:00+09:00", (json.loads(ex or "{}") or {}).get("views"))
            except (ValueError, AttributeError):
                pass
        c.close()
    except sqlite3.Error:
        pass
    return h


def add_prev(videos, day):
    """영상마다 views_prev · prev_read_at · vph(12시간 ~ 7일 사이일 때만 · 아니면 null) · 이전 기록이 없으면 칸 생략"""
    h = history([x["id"] for x in videos], day)
    for x in videos:
        now_t, now_v = _ts(x.get("read_at")), x.get("views")
        past = sorted(p for p in h.get(x["id"], []) if now_t and p[0] < now_t)
        if not past or not now_t:
            continue
        ok = [p for p in past if VPH_MIN_H <= (now_t - p[0]).total_seconds() / 3600 <= VPH_MAX_H]
        t, v = ok[-1] if ok else past[-1]  # 12시간 넘게 떨어진 것 중 가장 최근 · 없으면 가장 최근 것(vph 는 null)
        x["views_prev"], x["prev_read_at"] = v, t.isoformat(timespec="minutes")
        hrs = (now_t - t).total_seconds() / 3600
        x["vph"] = round((now_v - v) / hrs, 1) if ok and isinstance(now_v, int) and now_v >= v else None
    return videos


def enrich_today():
    """오늘 파일에 이전 값 · 시간당 칸을 더함(다시 읽지 않음)"""
    day = now().strftime("%Y-%m-%d")
    f = OUTDIR / f"tt_refresh_{day}.json"
    d = json.loads(f.read_text(encoding="utf-8"))
    add_prev(d.get("videos") or [], day)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(f)
    v = d.get("videos") or []
    return {"n": len(v), "prev": sum(1 for x in v if "views_prev" in x), "vph": sum(1 for x in v if x.get("vph") is not None)}


def read_one(url):
    from tiktok import YTDLP
    r = subprocess.run([YTDLP, "--ignore-config", "--no-cookies", "--no-cookies-from-browser", "--skip-download", "-J", "--no-warnings", "--", url],
                       capture_output=True, text=True, timeout=90)
    if r.returncode != 0:
        err = (r.stderr or "").strip().splitlines()
        raise RuntimeError((err[-1] if err else f"yt-dlp 종료 코드 {r.returncode}")[:200])
    d = json.loads(r.stdout or "{}")
    if not isinstance(d, dict) or not d.get("id"):
        raise RuntimeError("빈 결과")
    iv = lambda k: d.get(k) if isinstance(d.get(k), int) and d.get(k) >= 0 else None  # noqa: E731
    return {"views": iv("view_count"), "likes": iv("like_count"), "comments": iv("comment_count"), "shares": iv("repost_count")}


ERR_RE = re.compile(r"^ERROR: \[TikTok\] (\d{8,25}): (.*)$")


def read_batch(urls):
    """yt-dlp 프로세스 하나로 여러 영상 숫자 읽기 → ({영상ID: 숫자}, [(영상ID 또는 None, 오류 글)])"""
    from tiktok import YTDLP
    try:
        r = subprocess.run([YTDLP, "--ignore-config", "--no-cookies", "--no-cookies-from-browser", "--skip-download", "-j", "--no-warnings",
                            "--ignore-errors", "--sleep-requests", str(SLEEP_REQ), "--", *urls],
                           capture_output=True, text=True, timeout=60 + 15 * len(urls))
        out, err = r.stdout, r.stderr
    except subprocess.TimeoutExpired as e:
        out = (e.stdout or b"").decode(errors="replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        err = "timed out"
    got, errs = {}, []
    for line in (out or "").splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if isinstance(d, dict) and d.get("id"):
            iv = lambda k: d.get(k) if isinstance(d.get(k), int) and d.get(k) >= 0 else None  # noqa: E731
            got[str(d["id"])] = {"views": iv("view_count"), "likes": iv("like_count"), "comments": iv("comment_count"), "shares": iv("repost_count")}
    for line in (err or "").splitlines():
        line = line.strip()
        m = ERR_RE.match(line)
        if m:
            errs.append((m.group(1), m.group(2)[:160]))
        elif line.startswith("ERROR:") or line == "timed out":
            errs.append((None, line[:160]))
    return got, errs


def run(log=print, force=False):
    """하루 1번 → {"file", "n", "reused", "read", "blocked", "secs"} | None"""
    from tt_reread import BLOCK_RE, NET_RE, SKIP_RE
    if OFF.exists():
        log("  · TikTok 대시보드 숫자 다시 읽기: 꺼짐(tt_refresh.off)")
        return None
    import blockflag
    if not force and blockflag.stopped("tiktok"):  # 12/16 막혔을_때.md: 오늘 TikTok 이 막힌 날이면 쉼
        log("  · TikTok 대시보드 숫자 다시 읽기: 오늘은 TikTok 이 막힌 날이라 쉬어요(내일 다시)")
        return None
    day = now().strftime("%Y-%m-%d")
    out_f = OUTDIR / f"tt_refresh_{day}.json"
    prev_today = {}
    if out_f.exists():  # 오늘 이미 읽었으면: 다 읽었거나 막혔으면 건너뜀 · 인터넷 끊김으로 덜 읽었으면 남은 것만(다음 칸 · 두 번 부르지 않음)
        try:
            od = json.loads(out_f.read_text(encoding="utf-8"))
            prev_today = {str(x["id"]): {k: x.get(k) for k in ("views", "likes", "comments", "shares", "read_at")}
                          for x in od.get("videos") or [] if isinstance(x, dict) and x.get("id")}
            if not force and (od.get("blocked") or len(prev_today) >= (od.get("n_targets") or 0)):
                return None
        except (OSError, ValueError, AttributeError):
            pass
    t0 = time.monotonic()
    tg = targets()
    if not tg:
        log("  · TikTok 대시보드 숫자 다시 읽기: 대상 영상이 없어요(data/trends.db)")
        return None
    known = dict(known_today(day), **prev_today)
    videos, fails, blocked, reused, read, resumed = [], 0, None, 0, 0, False
    failed = {}  # 영상ID → {kind, why} (12/16 · 못 읽은 것 기록)
    todo = []
    for vid, url in tg:
        if vid in known:
            videos.append({"id": vid, **known[vid]})
            reused += 1
        else:
            todo.append((vid, url))
    i = 0
    while i < len(todo):
        batch = todo[i:i + BATCH]
        if i:
            time.sleep(random.uniform(*PAUSE))
        at = now().isoformat(timespec="minutes")
        got, errs = read_batch([u for _, u in batch])
        ebyid = {v: m for v, m in errs if v}
        for vid, _ in batch:
            g = got.get(vid)
            if g and (g["views"] is not None or g["likes"] is not None):
                videos.append({"id": vid, **g, "read_at": at})
                read += 1
                failed.pop(vid, None)
            else:
                k, why = _fail_kind(ebyid.get(vid) or ("" if g else "응답 없음"), BLOCK_RE, NET_RE)
                failed[vid] = {"kind": k, "why": why}
        net = [m for _, m in errs if NET_RE.search(m)]
        blk = [m for _, m in errs if not NET_RE.search(m) and not SKIP_RE.search(m) and BLOCK_RE.search(m)]
        fails += len(blk)
        if fails >= STOP_AFTER:
            blocked = {"at": at, "why": blk[-1][:120]}
            log(f"  ⚠ TikTok 대시보드 숫자: 막힘 {fails}번 → 오늘은 멈춤")
            blockflag.stop("tiktok", blk[-1][:120], log)
            break
        if len(net) >= min(NET_STOP, len(batch)):
            if resumed:
                log("  ⚠ TikTok 대시보드 숫자: 인터넷 끊김 다시 → 멈춤(막힘 아님 · 남은 것은 다음 칸)")
                break
            resumed = True
            log(f"  · TikTok 대시보드 숫자: 인터넷 끊김 → {NET_PAUSE // 60}분 쉬고 이어 읽기")
            time.sleep(NET_PAUSE)
            done = {x["id"] for x in videos}
            todo[i:i + BATCH] = [x for x in batch if x[0] not in done]  # 이 묶음에서 못 읽은 것부터 다시
            continue
        i += BATCH
    secs = round(time.monotonic() - t0, 1)
    got_ids = {x["id"] for x in videos}
    failed = {v: f for v, f in failed.items() if v not in got_ids}
    try:  # 지워짐 · 비공개 / 영상 파일 없음 날짜 기록(다시 읽힌 영상은 지움 · 30일 넘은 날짜는 버림)
        cut = (now() - timedelta(days=30)).strftime("%Y-%m-%d")
        GONE_FILE.parent.mkdir(exist_ok=True)
        books = {}
        for kind, path in (("gone", GONE_FILE), ("noformat", NOFMT_FILE)):
            g = gone_load(path)
            for v in got_ids:
                g.pop(v, None)
            for v, f in failed.items():
                if f["kind"] == kind:
                    g[v] = sorted({d for d in g.get(v, []) if d >= cut} | {day})
            g = {v: ds for v, ds in g.items() if ds and max(ds) >= cut}
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(g, ensure_ascii=False), encoding="utf-8")
            tmp.replace(path)
            books[kind] = g
        for v, f in failed.items():
            f["gone_days"] = gone_streak(books[f["kind"]].get(v), day) if f["kind"] in books else 0
    except (OSError, ValueError) as e:
        log(f"  · 못 읽은 영상 기록 실패: {type(e).__name__}")
    try:
        add_prev(videos, day)
    except Exception as e:  # noqa: BLE001  이전 값을 못 붙여도 숫자는 저장
        log(f"  · 이전 값 · 시간당 칸 못 붙임: {type(e).__name__}")
    OUTDIR.mkdir(exist_ok=True)
    res = {"date": day, "read_at": now().isoformat(timespec="minutes"), "source": "yt-dlp(계정 추적 맥 · 공개 정보 · 쿠키 X)",
           "rule": f"data/trends.db TikTok 영상 최근 두 날짜 · 최대 {MAX_N}개 · 하루 1번 · yt-dlp 한 프로세스로 10개씩 · 영상 사이 약 6초 · 묶음 사이 5~8초 · 막힘 2번이면 그날 멈춤 · 인터넷 끊김이면 5분 쉬고 한 번 이어 읽기 · 계정 추적이 오늘 읽은 값은 그대로",
           "n_targets": len(tg), "n_read": read, "n_reused": reused, "blocked": blocked, "secs": secs,
           "failed": [{"id": v, **f} for v, f in failed.items()], "n_dropped_gone": len(dropped(day)), "videos": videos}
    if not videos and out_f.exists():
        return {"file": out_f.name, "n": 0, "reused": 0, "read": 0, "blocked": bool(blocked), "secs": secs}  # 하나도 못 읽으면 앞 파일을 덮지 않음
    if len(videos) < len(prev_today):  # 이번에 덜 읽었으면 앞 파일을 덮지 않음
        return {"file": out_f.name, "n": len(prev_today), "reused": reused, "read": read, "blocked": bool(blocked), "secs": secs}
    tmp = out_f.with_suffix(".tmp")
    tmp.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(out_f)
    log(f"  · TikTok 대시보드 숫자 다시 읽기: {len(videos)}/{len(tg)}개(새로 읽음 {read} · 재사용 {reused}) · {secs}초"
        + (" · 막힘으로 멈춤" if blocked else "") + f" → {out_f.name}")
    return {"file": out_f.name, "n": len(videos), "reused": reused, "read": read, "blocked": bool(blocked), "secs": secs}


if __name__ == "__main__":
    import sys
    print(enrich_today() if "--enrich" in sys.argv else run(force="--force" in sys.argv))
