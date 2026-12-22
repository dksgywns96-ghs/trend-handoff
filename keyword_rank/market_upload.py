#!/usr/bin/env python3
"""바깥 순위 파일 바로 올리기(총괄 지시 2026-12-08 · 비서 읽기 09:00 · 놓치면 13:00).

루트 `market_ext/` 에 비서가 쓴 `spytrend_` · `bilibili_` · `douyin_` · `hypeauditor_` · `x_날짜` · `tt_reread_` *.json 만
대시보드 저장소(~/trend-explain-repo)의 `data/market/` 으로 복사해 commit · push 한다.
- launchd `com.ghs.market-upload`(WatchPaths = market_ext/ · 켤 때 한 번 · 30분마다 예비)가 부름.
- 5분 묶기: 마지막으로 바뀐 대상 파일이 5분 동안 그대로일 때 올린다(비서가 여러 파일을 이어 쓰는 동안 기다림 · 최대 30분).
- 위 네 접두어 말고는(instagram_personal_* · 인스타_내저장_* 등 개인 자료) 절대 올리지 않는다.
- 빌리빌리 · 도우인은 올리기 전에 title_ko · genre 칸을 더한다(china_tr · 실패하면 원래 파일 그대로).
- 빌리빌리 · 도우인의 cover(표지 그림 주소 · 도우인은 서명이라 금방 만료)는 바로 받아 data/market/covers/<해시>.jpg(긴 변 240)로 두고 cover_local 칸을 더한다.
- 깨진 JSON 은 건너뛰고, 실패해도 data/market 의 기존 파일은 지우지 않는다.
- 올린 뒤 china_explain.py 로 빌리 · 도우인 영상 AI 설명을 붙인다(data/market/china_explain.json).
- 그다음 list_thumbs.py 로 플랫폼 탭 목록 줄 썸네일 색인(data/market/thumbs_index.json)을 고친다.
- 설명 작업(explain_job.py)과 같은 잠금을 쓴다. 설명 작업도 예비로 같은 stage() 를 부른다.
로그: keyword_rank/history/market_upload.log
"""
import fcntl
import re
import json
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXT = HERE.parent / "market_ext"
REPO = Path.home() / "trend-explain-repo"
LOG = HERE / "history" / "market_upload.log"
PREFIXES = ("spytrend", "bilibili", "douyin", "hypeauditor", "x", "tt_reread", "tt_refresh", "ig_reread", "ytcharts", "today_youtube", "music", "letsplayindex")  # 이것만 올림(ytcharts = 비서 2 유튜브 차트 5개국 Shorts 노래 · 노래 주간 + 한국 소식 카드 · 12/8 · x = X 시험 · tt_refresh = 계정 추적이 TikTok 영상 숫자를 매일 다시 읽은 것(공개 숫자 · 12/15) · tt_reread = 계정 추적이 바깥 TikTok 위 20 을 지금 값으로 다시 읽은 것 · 팀 자료 아님 · 12/8)
X_RE = re.compile(r"x_\d{4}-\d\d-\d\d\.json")  # x_검색어_* 는 맥 전용이라 올리지 않음
QUIET = 300  # 5분 묶기
MAX_WAIT = 1800


def log(msg):
    line = f"{datetime.now():%F %T} {msg}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


DATED_RE = re.compile(r"(bilibili|douyin)_\d{4}-\d\d-\d\d\.json")
MUSIC_RE = re.compile(r"music_[a-z0-9_]+_\d{4}-\d\d-\d\d\.json")


def _x_has_items(f):
    """막힌 날의 X 파일(items 없음)은 올리지 않음 — 화면은 가장 최근 x_ 파일을 읽어서 앞 회차가 가려짐(12/17)."""
    try:
        return bool(json.loads(f.read_text()).get("items"))
    except (OSError, ValueError, AttributeError):
        return False


def sources():
    return sorted(f for p in PREFIXES for f in EXT.glob(f"{p}_*.json")
                  if f.is_file() and (p != "x" or (X_RE.fullmatch(f.name) and _x_has_items(f)))
                  and (p != "music" or MUSIC_RE.fullmatch(f.name))
                  and (p not in ("bilibili", "douyin") or DATED_RE.fullmatch(f.name)))  # bilibili_weekly_archive 같은 날짜 없는 파일은 그대로 올리지 않음(전체 기간은 bilibili_alltime.py 가 따로)  # music = 비서 음원 차트 읽기(music_<출처>_날짜 · 12/8 밤)


UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
COVER_MAX_NEW = 600  # 한 파일에서 새로 받는 표지 수 상한(빌리 · 도우인 순위 영상 표지를 모두 · 디자인 제안 12/8)


_IMG_LOCK = __import__("threading").Lock()
_IMG_LAST = [0.0]


def fetch_image(url, timeout=15):
    """그림 주소를 받아 바이트로(이미지 CDN 만 · API 아님). 실패 · 너무 작으면 None.
    한 번에 하나 · 받기 사이 0.3초(12/15 총괄 · 인터넷 끊김 시험 몰림 줄이기)."""
    if not str(url or "").startswith(("http://", "https://")):
        return None
    with _IMG_LOCK:
        w = 0.3 - (time.time() - _IMG_LAST[0])
        if w > 0:
            time.sleep(w)
        try:
            return _fetch_image(url, timeout)
        finally:
            _IMG_LAST[0] = time.time()


def _fetch_image(url, timeout=15):
    import urllib.request
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "image/*"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            if not str(r.headers.get("Content-Type", "image")).startswith(("image", "application/octet")):
                return None
            body = r.read(3_000_000)
        return body if len(body) > 800 else None
    except Exception:  # noqa: BLE001
        return None


def save_small(body, out, px=320, q=70):
    """그림을 jpg 로 · 긴 변 px 로 줄여 저장(sips · 맥 기본). 성공하면 True."""
    import tempfile
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(suffix=".img", delete=False) as t:
        t.write(body)
        tmp = t.name
    try:
        r = subprocess.run(["/usr/bin/sips", "-s", "format", "jpeg", "-s", "formatOptions", str(q), "-Z", str(px), tmp,
                            "--out", str(out)], capture_output=True, timeout=60)
        return r.returncode == 0 and out.exists() and out.stat().st_size > 500
    finally:
        Path(tmp).unlink(missing_ok=True)


WEBP_ON = Path(__file__).resolve().parent / "history" / "covers_webp.on"  # 있으면 새 표지를 WebP 로(12/20 총괄 승인)
CWEBP = "/opt/homebrew/bin/cwebp"


def cover_file(folder, stem):
    """이미 받아 둔 표지(.webp · .jpg 둘 다 봄). 없으면 None."""
    for ext in (".webp", ".jpg"):
        p = folder / (stem + ext)
        if p.exists():
            return p
    return None


def save_cover(body, folder, stem, px, q=70):
    """새 표지 저장 · 성공하면 파일 경로. 스위치가 켜져 있으면 같은 크기 WebP(품질 75), 실패하면 지금처럼 jpg."""
    import tempfile
    jpg = folder / (stem + ".jpg")
    if WEBP_ON.exists():
        folder.mkdir(parents=True, exist_ok=True)
        try:
            with tempfile.TemporaryDirectory() as td:
                src, png, out = Path(td) / "a.img", Path(td) / "a.png", Path(td) / "a.webp"
                src.write_bytes(body)  # 원본 → png(손실 없음) → webp : 두 번 뭉개지 않게
                r = subprocess.run(["/usr/bin/sips", "-s", "format", "png", "-Z", str(px), str(src), "--out", str(png)],
                                   capture_output=True, timeout=60)
                if r.returncode == 0:
                    r = subprocess.run([CWEBP, "-quiet", "-q", "75", str(png), "-o", str(out)], capture_output=True, timeout=60)
                if r.returncode == 0 and out.exists() and out.stat().st_size > 500:
                    dest = folder / (stem + ".webp")
                    dest.write_bytes(out.read_bytes())
                    return dest
        except (OSError, subprocess.SubprocessError):
            pass
    save_small(body, jpg, px, q)
    return jpg if jpg.exists() else None


def cover_key(u):
    """표지 파일 키 = 물음표 앞 주소 · 단 YouTube 영상은 `https://www.youtube.com/watch?v=<id>`(? 앞만 쓰면 모든 영상이 같은 키 · 12/8 대시보드 신고)."""
    import re
    u = str(u or "")
    m = re.search(r"(?:youtube\.com/(?:watch\?(?:.*&)?v=|shorts/)|youtu\.be/)([\w-]{11})", u)
    return f"https://www.youtube.com/watch?v={m[1]}" if m else u.split("?")[0]


def _all_dicts(x):
    if isinstance(x, dict):
        yield x
        for v in x.values():
            yield from _all_dicts(v)
    elif isinstance(x, list):
        for v in x:
            yield from _all_dicts(v)


def add_covers(obj, repo, log=log):
    """빌리 · 도우인 파일의 cover(서명 주소 · 금방 만료)를 바로 받아 data/market/covers/<해시>.jpg 로 두고 cover_local 칸을 더함.
    같은 영상(url)은 한 번만 받음(날마다 겹치는 영상 재사용). cover 가 없는 줄(tophub 등)은 같은 영상의 다른 줄 그림으로 채움."""
    import hashlib
    rows = []

    def walk(x):
        if isinstance(x, dict):
            if isinstance(x.get("title") or x.get("text_ko"), str) and (x.get("url") or x.get("cover")):
                rows.append(x)
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(obj)
    by_url, new = {}, 0
    for r in rows:
        key = cover_key(r.get("url") or r.get("cover"))
        stem = hashlib.sha1(key.encode()).hexdigest()[:16]
        folder = repo / "data" / "market" / "covers"
        out = cover_file(folder, stem)
        if not out and r.get("cover") and new < COVER_MAX_NEW:
            body = fetch_image(r["cover"])
            new += 1
            if body:
                out = save_cover(body, folder, stem, 640, 80)  # 12/14 카드 화질: 240 → 640 · 품질 80(총괄 요청)
        if out:
            r["cover_local"] = f"covers/{out.name}"
            if r.get("url"):
                by_url[r["url"]] = r["cover_local"]
    for r in rows:  # 그림 없는 줄은 같은 영상의 그림으로
        if not r.get("cover_local") and r.get("url") in by_url:
            r["cover_local"] = by_url[r["url"]]
    faces = 0  # 작성자 얼굴(비서 author_face · 서명 주소) → 우리 사본 author_face_local(대시보드 ③ 우리 취향 계정 그림 · 12/8 밤)
    for x in _all_dicts(obj):
        fu = x.get("author_face") or x.get("face")
        if not (isinstance(fu, str) and fu.startswith("https://")) or x.get("author_face_local"):
            continue
        stem = hashlib.sha1(("face:" + fu.split("?")[0].split("@")[0]).encode()).hexdigest()[:16]
        folder = repo / "data" / "market" / "covers"
        out = cover_file(folder, stem)
        if not out and new < COVER_MAX_NEW:
            body = fetch_image(fu)
            new += 1
            if body:
                out = save_cover(body, folder, stem, 160)
        if out:
            x["author_face_local"] = f"covers/{out.name}"
            faces += 1
    if faces:
        log(f"  작성자 얼굴 그림 {faces}개")
    n = sum(1 for r in rows if r.get("cover_local"))
    if rows:
        log(f"  표지 그림 {n}/{len(rows)}줄(새로 받기 시도 {new})")
    return obj


# 올리기 전 모양 검사(총괄 12/14 · 도우인 hot_videos 가 list 로 와서 대시보드 빌드가 멈춘 일 재발 방지) — 자료형식_data_market.md 약속 모양
# 칸 → 'dict_items'(= {items:[…]}) · 'list' · 'dict'. 목록이 맞아야 하는 칸이 다른 타입이면 가능한 건 고치고 못 고치면 올리지 않음.
SHAPES = {
    "douyin_": {"lists": "list", "hot": "dict_items", "hot_videos": "dict_items", "topics": "dict_items", "videos": "list", "creators": "list"},
    "bilibili_": {"pages": "dict", "videos": "list"},
    "ytcharts_": {"charts": "list"},
    "spytrend_": {"reels": "dict_items", "reels_kr": "dict_items"},
    "tt_reread_": {"items": "dict"},
    "ig_reread_": {"items": "dict"},
    "tt_refresh_": {"videos": "list"},
}


def check_shape(name, obj):
    """(고친 obj, 문제 목록) · list → {items:list} 는 고치고, 그 밖에 타입이 다르면 문제로 돌려줌."""
    problems = []
    rule = next((v for k, v in SHAPES.items() if name.startswith(k)), None)
    if not rule:
        return obj, problems
    if not isinstance(obj, dict):
        return obj, [f"맨 위가 dict 아님({type(obj).__name__})"]
    for key, want in rule.items():
        v = obj.get(key)
        if v is None:
            continue
        if want == "dict_items":
            if isinstance(v, list):
                obj[key] = v = {"items": v}
            if not (isinstance(v, dict) and isinstance(v.get("items"), list)):
                problems.append(f"{key}: {{items:[…]}} 여야 해요(지금 {type(v).__name__})")
        elif want == "list" and not isinstance(v, list):
            problems.append(f"{key}: list 여야 해요(지금 {type(v).__name__})")
        elif want == "dict" and not isinstance(v, dict):
            problems.append(f"{key}: dict 여야 해요(지금 {type(v).__name__})")
    if name.startswith("douyin_"):
        for lst in obj.get("lists") or []:
            if not (isinstance(lst, dict) and isinstance(lst.get("items"), list)):
                problems.append("lists[] 칸이 {items:[…]} 모양이 아님")
                break
    return obj, problems


def normalize_douyin(obj):
    """도우인 칸 이름 맞추기(총괄 12/8): 재생 수는 어디서나 plays(+plays_text). 옛 videos_all 의 count → plays.
    목록에 site_updated_at 이 없으면 read_at(없으면 fetched_at) − 'N分钟前' 으로 채움(정확한 시각)."""
    import sources_status as ss
    base = ss.read_at(obj)
    for lst in obj.get("lists") or []:
        if not isinstance(lst, dict):
            continue
        for it in lst.get("items") or []:
            if isinstance(it, dict) and "count" in it and it.get("plays") is None:
                it["plays"] = it.pop("count")
                if it.get("plays_text") is None and "count_text" in it:
                    it["plays_text"] = it.pop("count_text")
        if not lst.get("site_updated_at"):
            mins = ss.rel_minutes(lst.get("site_updated"))
            when = ss.ts(lst.get("read_at")) or base
            if when and mins is not None:
                lst["site_updated_at"] = ss.iso(when - timedelta(minutes=mins))
    return obj


def stage(log=log, repo=REPO):
    """market_ext → repo/data/market 복사(바뀐 것만 · git 은 안 부름) → 바뀐 상대 경로 목록."""
    out = []
    for src in sources():
        dst = repo / "data" / "market" / src.name
        try:
            body = src.read_bytes()
            obj = json.loads(body)  # 깨진 파일은 올리지 않음
        except (OSError, ValueError):
            log(f"  바깥 파일 건너뜀(읽기 실패): {src.name}")
            continue
        try:  # 올리기 전 모양 검사
            obj, bad = check_shape(src.name, obj)
            body = (json.dumps(obj, ensure_ascii=False, indent=1) + "\n").encode() if not bad else body
        except Exception as e:  # noqa: BLE001
            bad = []
            log(f"  모양 검사 건너뜀: {type(e).__name__}")
        if bad:
            log(f"  ⛔ 모양이 약속과 달라 올리지 않음: {src.name} · {' / '.join(bad)}")
            try:
                pf = HERE / "history" / "shape_problems.json"
                cur = json.loads(pf.read_text()) if pf.exists() else {}
                cur[src.name] = {"problems": bad, "at": datetime.now().isoformat(timespec="minutes")}
                pf.write_text(json.dumps(cur, ensure_ascii=False, indent=1))
            except Exception:  # noqa: BLE001
                pass
            continue
        if src.name.startswith(("x_", "ytcharts_", "music_")):  # X 시험 · 유튜브 차트: 표지만 받아 둠(covers/ 같은 키 규칙)
            try:
                obj = add_covers(obj, repo, log=log)
                body = (json.dumps(obj, ensure_ascii=False, indent=1) + "\n").encode()
            except Exception as e:  # noqa: BLE001
                log(f"  X 표지 건너뜀: {type(e).__name__}")
        if src.name.startswith("ytcharts_"):  # 유튜브 차트: 한국어 제목 · 우리 음원 목록과 같은 곡(cross) · 12/8
            try:
                import ytcharts_enrich
                obj = ytcharts_enrich.enrich(obj, log=log)
                body = (json.dumps(obj, ensure_ascii=False, indent=1) + "\n").encode()
            except Exception as e:  # noqa: BLE001
                log(f"  ytcharts 칸 더하기 건너뜀: {type(e).__name__}")
        if src.name.startswith("douyin_"):
            try:
                sys.path.insert(0, str(HERE))
                obj = normalize_douyin(obj)
                body = (json.dumps(obj, ensure_ascii=False, indent=1) + "\n").encode()
            except Exception as e:  # noqa: BLE001
                log(f"  도우인 칸 맞추기 건너뜀: {type(e).__name__}")
        if src.name.startswith(("bilibili_", "douyin_")):
            try:  # 올린 날 posted(영상 번호 · 화면 날짜 · 빌리 표지 시각 추정) · 화제는 처음 본 날(12/8)
                sys.path.insert(0, str(HERE))
                import posted
                obj = posted.fill(obj, REPO, log=log)
                body = (json.dumps(obj, ensure_ascii=False, indent=1) + "\n").encode()
            except Exception as e:  # noqa: BLE001
                log(f"  올린 날 건너뜀: {type(e).__name__}")
            try:
                sys.path.insert(0, str(HERE))
                import china_tr
                obj, n_tr = china_tr.enrich(obj, log=log)
                body = (json.dumps(obj, ensure_ascii=False, indent=1) + "\n").encode()
                if n_tr:
                    log(f"  {src.name} 제목 번역 {n_tr}개")
            except Exception as e:  # noqa: BLE001
                log(f"  번역 건너뜀: {type(e).__name__}")
            try:  # 표지 그림을 바로 받아 두기(도우인 서명 주소는 금방 만료)
                obj = add_covers(obj, repo, log=log)
                body = (json.dumps(obj, ensure_ascii=False, indent=1) + "\n").encode()
            except Exception as e:  # noqa: BLE001
                log(f"  표지 그림 건너뜀: {type(e).__name__}")
        try:  # 시간당 조회수 칸(at · published · vph · vph_avg · age_x · 뜨는 속도 v2 · 12/8 밤)
            sys.path.insert(0, str(HERE))
            import vph
            if src.name.startswith(vph.INPLACE):
                obj = vph.annotate(obj, src.name)
                body = (json.dumps(obj, ensure_ascii=False, indent=1) + "\n").encode()
        except Exception as e:  # noqa: BLE001
            log(f"  시간당 건너뜀: {type(e).__name__}")
        if not dst.exists() or dst.read_bytes() != body:
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(body)
            out.append(f"data/market/{src.name}")
    return out


def git(*a):
    return subprocess.run(["git", "-C", str(REPO), *a], capture_output=True, text=True, timeout=300)


def settle():
    """대상 파일이 5분 동안 안 바뀔 때까지 기다림(최대 30분)."""
    start = time.time()
    while time.time() - start < MAX_WAIT:
        fs = sources()
        if not fs:
            return
        age = time.time() - max(f.stat().st_mtime for f in fs)
        if age >= QUIET:
            return
        time.sleep(min(60, QUIET - age + 5))


def upload():
    LOG.parent.mkdir(exist_ok=True)
    if not (REPO / ".git").exists():
        log(f"저장소 폴더가 없어요: {REPO}")
        return 1
    settle()
    lock = open(HERE / "history" / ".explain_job.lock", "w")
    t0 = time.time()
    while True:  # 설명 작업이 돌고 있으면 끝날 때까지(최대 1시간) 기다림
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except OSError:
            if time.time() - t0 > 3600:
                log("설명 작업이 오래 걸려 이번엔 건너뜀(다음 실행 때 다시)")
                return 0
            time.sleep(30)
    try:
        r = git("pull", "-q", "--rebase", "--autostash", "origin", "main")
        if r.returncode:
            log("pull 실패 · 다음 실행 때 다시")
            return 1
        changed = stage()
        old = datetime.now().date() - timedelta(days=3)  # 12/15 월별: 오늘 자료는 하루 4개라 3일 지난 것은 지움
        for f in (REPO / "data" / "market").glob("today_youtube_*.json"):
            m = re.match(r"today_youtube_(\d{4}-\d\d-\d\d)_", f.name)
            if m and datetime.strptime(m[1], "%Y-%m-%d").date() < old:
                git("rm", "-q", "-f", "--", f"data/market/{f.name}")
        git("add", "--", *[f"data/market/{p}_*.json" for p in PREFIXES if list((REPO / "data" / "market").glob(f"{p}_*.json"))],
            *(["data/market/covers"] if (REPO / "data" / "market" / "covers").exists() else []),  # 지난번 push 실패로 남은 것도 같이
            *(["data/market/thumbs", "data/market/thumbs_index.json"] if (REPO / "data" / "market" / "thumbs_index.json").exists() else []))  # 미뤄 둔 목록 그림도 같이(12/8)
        if git("diff", "--cached", "--quiet").returncode == 0:
            ahead = git("rev-list", "--count", "origin/main..HEAD").stdout.strip()
            if ahead in ("", "0"):
                return 0
            changed = []  # 지난번 push 못 한 commit 만 다시 올림
        else:
            names = sorted({c.split("/")[-1].split("_")[0] for c in changed}) or ["지난 실패분"]
            git("commit", "-q", "-m", f"market: 바깥 순위 바로 올림({' · '.join(names)} · {datetime.now():%m-%d %H:%M})")
        for _ in range(3):
            if git("push", "-q", "origin", "main").returncode == 0:
                log(f"올림 {len(changed)}개: {', '.join(c.split('/')[-1] for c in changed)}")
                return 0
            git("pull", "-q", "--rebase", "origin", "main")
        log("push 실패 · 다음 실행 때 다시(만든 commit 은 남김)")
        return 1
    finally:
        lock.close()


def publish_checks(log=log):
    """ChartsList 나라별 쇼츠(하루 1번) · 조회수 교차 확인(views_check) · 출처 장부(sources_status)를 새로 만들어 바뀐 것만 올림(비용 0).
    Actions 가 올린 Vosscore · Buzzlytics · trends.db 도 보려고 pull 한 뒤 만든다. 설명 작업과 같은 잠금."""
    sys.path.insert(0, str(HERE))
    import china_explain
    import sources_status
    import views_check
    lock = china_explain.lock_wait()
    if not lock:
        log("교차 확인: 잠금을 못 얻어 다음에")
        return
    try:
        if git("pull", "-q", "--rebase", "--autostash", "origin", "main").returncode:
            log("교차 확인: pull 실패 · 다음에")
            return
        import chartslist  # 나라별 쇼츠 순위(하루 1번 · 그날 6개 다 있으면 0.1초 · 6쪽만 · 10초 간격)
        fresh = chartslist.run(repo=REPO, log=log)
        changed = fresh + [rel for rel, ch in (views_check.build(), sources_status.build()) if ch]
        try:  # 시간당 조회수(모든 영상 목록 · Actions 가 올린 Vosscore · Buzzlytics · 월 파일 포함 → vph.json · 맥 파일엔 칸 · 12/8 밤)
            import vph
            changed += [c for c in vph.build(log=log)[0] if c not in changed]
        except Exception as e:  # noqa: BLE001
            log(f"시간당 건너뜀: {type(e).__name__}: {e}")
        try:  # 이주의 IP 표본 점유율 · 외부 통계(LPI) 대조(12/14 · 바뀐 때만)
            import ip_coverage
            changed += [c for c in ip_coverage.run()[0] if c not in changed]
        except Exception as e:  # noqa: BLE001
            log(f"IP 표본 점유율 건너뜀: {type(e).__name__}: {e}")
        try:  # 평소 대비 급상승 IP(매일) · 사전 밖 신규 후보(월요일 또는 파일이 없을 때) — 12/14 총괄
            import ip_surge
            td = datetime.now().date()
            changed += [c for c in ip_surge.run(td) if c not in changed]
        except Exception as e:  # noqa: BLE001
            log(f"ip_surge 건너뜀: {type(e).__name__}")
        try:  # 유튜브 차트 소식 줄의 곡 · 가수 표지(12/15 · 대시보드 요청 · iTunes · 비용 0)
            import news_covers
            news_covers.run()
            changed += [c for c in ["data/market/news_covers.json"] + [f"data/market/{v['img']}" for v in news_covers.jl(news_covers.CACHE, {}).values() if v.get("img")] if c not in changed]
        except Exception as e:  # noqa: BLE001
            log(f"news_covers 건너뜀: {type(e).__name__}")
        try:  # 새 곡 영상 찾기 · 업로드 날짜 읽기(12/15 · yt-dlp · 하루 1번 · 따로 띄움 · 잠금 · 08:40~09:15 안 돎)
            flag = HERE / "history" / ".music_yt_day"
            if not flag.exists() or flag.read_text() != datetime.now().strftime("%Y-%m-%d"):
                flag.write_text(datetime.now().strftime("%Y-%m-%d"))
                subprocess.Popen(["/bin/sh", "-c", "python3 -B music_yt_pick.py --limit 60; python3 -B music_yt_dates.py"], cwd=HERE,
                                 stdout=open(HERE / "history" / "music_yt_daily.out", "w"), stderr=subprocess.STDOUT, start_new_session=True)
        except Exception as e:  # noqa: BLE001
            log(f"곡 영상 찾기 건너뜀: {type(e).__name__}")
        try:  # 키워드 몫 숫자 하루 한 줄 기록(12/14)
            import kpi_log
            kpi_log.run()
        except Exception as e:  # noqa: BLE001
            log(f"kpi 기록 건너뜀: {type(e).__name__}")
        for mod in ("recall_music", "recall_hashtag"):  # 놓침 대조(음원 · 해시태그 · 12/14 · 바뀐 때만)
            try:
                changed += [c for c in __import__(mod).run()[0] if c not in changed]
            except Exception as e:  # noqa: BLE001
                log(f"{mod} 건너뜀: {type(e).__name__}: {e}")
        try:  # Instagram 계정 나라 추정(12/8 · 바뀐 때만)
            import ig_country
            if ig_country.run()[1] or git("status", "--porcelain", "--", "data/market/ig_country.json").stdout.strip():
                changed.append("data/market/ig_country.json")
        except Exception as e:  # noqa: BLE001
            log(f"IG 나라 건너뜀: {type(e).__name__}")
        if not changed:
            return
        git("add", "--", *changed)
        if git("diff", "--cached", "--quiet").returncode == 0:
            return
        git("commit", "-q", "-m", f"market: {'ChartsList 쇼츠 · ' if fresh else ''}조회수 교차 확인 · 출처 장부({datetime.now():%m-%d %H:%M})")
        for _ in range(3):
            if git("push", "-q", "origin", "main").returncode == 0:
                log(f"교차 확인 올림: {', '.join(c.split('/')[-1] for c in changed)}")
                return
            git("pull", "-q", "--rebase", "origin", "main")
        log("교차 확인 push 실패 · 다음 실행 때 다시")
    finally:
        lock.close()


def main():
    rc = upload()
    try:  # 광고 추정 영상을 목록에서 뺌(12/16 사용자 지시 · 기준 = 월별 ad_suspect · 없으면 0.2초)
        sys.path.insert(0, str(HERE))
        import ad_filter
        ad_filter.run()
    except Exception as e:  # noqa: BLE001
        log(f"광고 거르기 건너뜀: {type(e).__name__}")
    try:  # 조회수 교차 확인 · 출처 장부(조회수 신뢰도 · 12/8)
        publish_checks()
    except Exception as e:  # noqa: BLE001
        log(f"교차 확인 건너뜀: {type(e).__name__}")
    try:  # 빌리 · 도우인 영상 AI 설명(새 주소만 · 하루 300 · 잠금은 쓰기 때만 · 없으면 0.1초)
        sys.path.insert(0, str(HERE))
        import china_explain
        n, sec = china_explain.run(repo=REPO)
        if n:
            log(f"AI 설명 {n}개 · {sec}초")
    except Exception as e:  # noqa: BLE001
        log(f"AI 설명 건너뜀: {type(e).__name__}")
    try:  # 설명 한 줄 요약 · 출처 칸(빈 줄만 · 정보 칸 A안 · 12/8)
        import explain_summary
        explain_summary.run(repo=REPO)
    except Exception as e:  # noqa: BLE001
        log(f"한 줄 요약 건너뜀: {type(e).__name__}")
    try:  # X 시험 검색어(오늘 · 내일이 시험 날이고 없으면 · 맥 전용 market_ext/x_검색어_*.json)
        import x_queries
        x_queries.due(log=log)
    except Exception as e:  # noqa: BLE001
        log(f"X 검색어 건너뜀: {type(e).__name__}")
    try:  # 비서가 브리프 대표 영상(market_ext/brief_rep_*.json)을 새로 읽어 두었으면 이번 주 브리프 그림 · rep 다시 채움
        rp = sorted(EXT.glob("brief_rep_*.json"))
        mark = HERE / "history" / "brief_rep.done"
        sig = f"{rp[-1].name}:{int(rp[-1].stat().st_mtime)}" if rp else ""
        if sig and (not mark.exists() or mark.read_text().strip() != sig):
            r = subprocess.run([sys.executable, "-B", str(HERE / "weekly_brief.py"), "--fill-thumbs"],
                               capture_output=True, text=True, timeout=1800)
            if r.returncode == 0:
                mark.write_text(sig)
            log(f"브리프 대표 영상 다시 채움: {rp[-1].name} · rc={r.returncode}")
    except Exception as e:  # noqa: BLE001
        log(f"브리프 대표 영상 건너뜀: {type(e).__name__}")
    try:  # 🏠 같이 뜨는 것 · 브리프 ② · ③ 키워드 설명(하루 1번 10시 뒤 · 바깥 읽기가 몇 분 걸려 따로 띄움 · 겹치면 저절로 건너뜀)
        import cross_explain
        if cross_explain.due():
            subprocess.Popen([sys.executable, "-B", str(HERE / "cross_explain.py"), "--daily"], start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=str(HERE))
            log("키워드 설명 작업 띄움(cross_explain --daily)")
    except Exception as e:  # noqa: BLE001
        log(f"키워드 설명 건너뜀: {type(e).__name__}")
    try:  # ① TOP 전체 기간 빌리(비서 1 每周必看 되짚기 파일이 바뀔 때만 · 따로 띄움)
        import alltime_bilibili
        for plat in ("bilibili", "douyin"):
            if alltime_bilibili.due(plat):
                subprocess.Popen([sys.executable, "-B", str(HERE / "alltime_bilibili.py"), "--plat", plat], start_new_session=True,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=str(HERE))
                log(f"전체 기간 작업 띄움(alltime · {plat})")
    except Exception as e:  # noqa: BLE001
        log(f"빌리 전체 기간 건너뜀: {type(e).__name__}")
    try:  # 🎵 음악 탭 ① 인기 음원(자료가 바뀌거나 하루 1번 · iTunes 남은 곡은 1시간마다 · 따로 띄움 · 겹치면 저절로 건너뜀)
        import music_charts
        if music_charts.due():
            subprocess.Popen([sys.executable, "-B", str(HERE / "music_charts.py"), "--daily"], start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=str(HERE))
            log("인기 음원 작업 띄움(music_charts --daily)")
    except Exception as e:  # noqa: BLE001
        log(f"인기 음원 건너뜀: {type(e).__name__}")
    try:  # 플랫폼 탭 목록 줄 썸네일 색인(새 줄만 · 하루 새로 400 · 바뀐 것 없으면 올리지 않음)
        import list_thumbs
        list_thumbs.run()
    except Exception as e:  # noqa: BLE001
        log(f"목록 썸네일 건너뜀: {type(e).__name__}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
