"""DB를 읽어 정적 사이트(site/)를 만든다. 외부 API는 호출하지 않는다.

    ACCESS_PATH=<랜덤 문자열> python3 build.py

결과:
    site/index.html                 빈 안내 페이지(링크 없이는 아무것도 없음)
    site/_headers, site/robots.txt  검색엔진 차단, 보안 헤더
    site/<ACCESS_PATH>/index.html   대시보드
    site/<ACCESS_PATH>/data/meta.json
    site/<ACCESS_PATH>/data/<platform>/<kind>/<date>/<region>.json
"""
import base64
import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
from datetime import date, datetime, timedelta, timezone

import db

PLATFORMS = ("youtube", "tiktok")
KINDS = ("keyword", "sound", "video")
TOP_N = 20
OUT = db.ROOT / "site"

HEADERS = """/*
  X-Robots-Tag: noindex, nofollow
  Referrer-Policy: no-referrer
  X-Content-Type-Options: nosniff
  Content-Security-Policy: default-src 'self'; img-src https: data:; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; connect-src 'self' https://macbook-pro.tail7096fd.ts.net https://macbook-pro.tail7096fd.ts.net:8443 https://ghs-tracker.pages.dev; media-src https://audio-ssl.itunes.apple.com https://*.mzstatic.com; frame-src https://www.youtube.com https://www.tiktok.com https://www.instagram.com https://player.bilibili.com https://open.douyin.com; base-uri 'none'; form-action 'none'
  Cache-Control: no-cache
"""


def build_list(conn, platform, kind, date, region):
    """국가 하나 또는 통합(ALL) 순위. 통합은 국가별 점수(21-순위) 합산."""
    sql = "SELECT region,rank,external_id,title,url,extra FROM items WHERE platform=? AND kind=? AND date=?"
    args = [platform, kind, date]
    if region != "ALL":
        sql += " AND region=?"
        args.append(region)
    rows = conn.execute(sql + " ORDER BY region, rank", args).fetchall()
    if region != "ALL":
        return [
            {"rank": r["rank"], "external_id": r["external_id"], "title": r["title"], "url": r["url"],
             "extra": json.loads(r["extra"] or "{}"), "regions": [r["region"]]}
            for r in rows
        ]
    merged = {}
    for r in rows:
        m = merged.setdefault(r["external_id"], {
            "external_id": r["external_id"], "title": r["title"], "url": r["url"],
            "extra": json.loads(r["extra"] or "{}"), "regions": [], "score": 0, "best": r["rank"],
        })
        m["score"] += TOP_N + 1 - r["rank"]
        m["best"] = min(m["best"], r["rank"])
        m["regions"].append(r["region"])
        if kind == "keyword":  # 통합: 나라별 '조회수 높은 영상'을 합쳐 같은 영상은 나라만 더함
            pool = m.setdefault("_tv", {})
            for v in json.loads(r["extra"] or "{}").get("top_videos") or []:
                if isinstance(v, dict) and v.get("id"):
                    t = pool.setdefault(v["id"], {**v, "regions": []})
                    t["regions"] = sorted(set(t["regions"]) | set(v.get("regions") or [r["region"]]))
    ordered = sorted(merged.values(), key=lambda m: (-m["score"], m["best"], m["external_id"]))[:TOP_N]
    for i, m in enumerate(ordered, 1):
        m["rank"] = i
        del m["score"], m["best"]
        tv = m.pop("_tv", None)
        if tv:
            m["extra"]["top_videos"] = sorted(tv.values(), key=lambda v: -(v.get("views") or 0))[:3]
    for m in merged.values():
        m.pop("_tv", None)
    return ordered


def kind_dates(conn, platform, kind, region):
    sql = "SELECT DISTINCT date FROM items WHERE platform=? AND kind=?"
    args = [platform, kind]
    if region != "ALL":
        sql += " AND region=?"
        args.append(region)
    return [r[0] for r in conn.execute(sql + " ORDER BY date DESC", args)]


def trends(conn, platform, kind, date, region):
    """요청 날짜 이전의 가장 최근 데이터(=마지막 성공)와 그 직전 데이터 대비 순위 변화."""
    dates = kind_dates(conn, platform, kind, region)
    use = next((d for d in dates if d <= date), None)
    if not use:
        return {"date": None, "prev_date": None, "items": []}
    prev = next((d for d in dates if d < use), None)
    items = build_list(conn, platform, kind, use, region)
    prev_rank = {m["external_id"]: m["rank"] for m in build_list(conn, platform, kind, prev, region)} if prev else {}
    for m in items:
        p = prev_rank.get(m["external_id"])
        m["prev_rank"] = p
        m["change"] = (p - m["rank"]) if p else None  # +: 상승
        m["is_new"] = bool(prev) and p is None
        if kind == "sound" and m["external_id"] in mood_map():
            m.update(mood_map()[m["external_id"]])
        if platform == "youtube" and kind == "keyword":
            fill_top_videos(conn, m)
        if (platform, kind) in SPEED_KINDS:
            sp = speed(conn, platform, m, use)
            if sp:
                m["speed"] = sp
    return {"date": use, "prev_date": prev, "items": items}


# 뜨는 속도 v2(2026-12-08 밤 · design_공통기준.md '## 뜨는 속도 · 시간당 조회수가 으뜸 지표 (v2)' · 새 수집 0):
# 지금 시간당 = (지금 조회수 − 바로 전 기록 조회수) ÷ 두 기록 사이 시간(3시간 이상 · 72시간 이하 · 두 기록 모두 읽은 시각 fetched 가 있을 때만).
# 줄어든(음수) 기록은 버리고 그 전 기록을 써요. 없으면 평균 시간당 = 누적 ÷ 올린 뒤 지난 시간(최소 1시간 · avg=True).
# 올린 시각: YouTube = published · TikTok = 영상 번호 >>32. 조회수 1,000 미만은 소음이라 빼요. 자료가 vph · vph_avg · age_x 를 주면 그 값이 먼저.
# 같은 나이 대비(age_x) = 같은 플랫폼 · 같은 나이 칸(24시간 · 1~3일 · 3~7일 · 7~30일 · 30일+) 가운데값 대비 배수 → 화면 🔥 n배(3배 이상).
# YouTube 조회수는 나라와 상관없는 전체 값이라, 같은 영상이면 다른 칸(인기 · 7일 누적 · 쇼츠 · 음원) 기록도 '전 기록'으로 써요.
def fill_top_videos(conn, m):
    """키워드를 누르면 펼치는 '조회수 높은 영상'(최대 3개). 12/8 수집부터는 collect.py 가 top_videos 를 저장하고,
    그 전 기록은 대표 영상(top_video) 하나만 있어 우리 DB 의 같은 영상 기록에서 제목 · 채널 · 조회수를 채운다(네트워크 0)."""
    e = m.setdefault("extra", {})
    if e.get("top_videos") or not re.fullmatch(r"[\w-]{11}", e.get("top_video") or ""):
        return
    r = conn.execute("SELECT title, extra FROM items WHERE platform='youtube' AND external_id=? ORDER BY date DESC LIMIT 1",
                     (e["top_video"],)).fetchone()
    x = json.loads(r["extra"] or "{}") if r else {}
    e["top_videos"] = [{"id": e["top_video"], "title": r["title"] if r else None, "channel": x.get("channel"),
                        "views": x.get("views"), "likes": x.get("likes"), "published": x.get("published"), "regions": []}]  # 그 영상의 나라는 모름


SPEED_KINDS = {("youtube", "video"), ("youtube", "week"), ("youtube", "shorts"), ("youtube", "sound"), ("tiktok", "video")}  # 쇼츠 · 음원은 v2 에서 씀(총괄 2026-12-07)
_YT_HIST = None
VPH_MIN_H, VPH_MAX_H, VPH_MIN_VIEWS = 3, 72, 1000
AGE_EDGES = (24, 72, 168, 720)  # 나이 칸 경계(시간): 24시간 안 · 1~3일 · 3~7일 · 7~30일 · 30일 넘음
_SPEEDS = []  # (platform, external_id, speed dict) · platform_bundle 끝에서 age_x 를 채움(같은 dict 를 화면 줄이 같이 씀)


def _ts(extra, day):
    from datetime import datetime
    t = extra.get("fetched") or f"{day}T00:15:00Z"  # 예전 기록은 수집 시각이 없어 그날 09:15 KST 로 봄
    try:
        return datetime.fromisoformat(t.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _exact(extra):
    """읽은 시각(분까지 있는 fetched · at)만 · 날짜만 있으면 None(차이 계산에 안 씀)."""
    t = extra.get("fetched") or extra.get("at")
    if not isinstance(t, str) or "T" not in t:
        return None
    return _ts({"fetched": t}, "")


def _id_pub(ext):
    """TikTok · 도우인 영상 번호 >>32 = 올린 시각(초 · UTC). 이상한 값이면 None."""
    try:
        t = int(str(ext)) >> 32
    except (TypeError, ValueError):
        return None
    return t if 1.4e9 < t < 2.3e9 else None


def _yt_hist(conn):
    """external_id → [(views, 읽은 시각)] (YouTube 영상 기록 중 읽은 시각이 있는 것 · 한 번만 읽음)."""
    global _YT_HIST
    if _YT_HIST is None:
        _YT_HIST = {}
        for r in conn.execute("SELECT date, external_id, extra FROM items WHERE platform='youtube'"
                              " AND kind IN ('video','week','shorts','sound')"):
            e = json.loads(r["extra"] or "{}")
            t = _exact(e)
            if e.get("views") is not None and t is not None:
                _YT_HIST.setdefault(r["external_id"], []).append((e["views"], t))
    return _YT_HIST


def speed(conn, platform, m, use):
    e = m.get("extra") or {}
    num = lambda x: x if isinstance(x, (int, float)) and not isinstance(x, bool) and x >= 0 else None
    v = num(e.get("views"))
    if platform == "youtube":
        pub = _ts({"fetched": e["published"]}, use) if e.get("published") else None
    else:
        pub = (_ts({"fetched": e["published"]}, use) if e.get("published") else None) or _id_pub(m.get("external_id"))
    now = _exact(e)
    ref = now or _ts(e, use)
    age = round(max(1.0, (ref - pub) / 3600), 1) if pub and ref else None
    if num(e.get("vph")) is not None or num(e.get("vph_avg")) is not None:  # 자료(계정 추적 · 키워드)가 준 값이 먼저
        sp = {"vph": round(num(e.get("vph")) if num(e.get("vph")) is not None else num(e.get("vph_avg"))),
              "avg": num(e.get("vph")) is None, "h": age}
        if num(e.get("age_x")) is not None:
            sp["ax"] = round(e["age_x"], 1)
    elif v is None or v < VPH_MIN_VIEWS:
        return None
    else:
        sp = None
        if platform == "youtube" and now is not None:
            older = sorted((h for h in _yt_hist(conn).get(m["external_id"], [])
                            if VPH_MIN_H * 3600 <= now - h[1] <= VPH_MAX_H * 3600), key=lambda h: -h[1])
            for pv, pt in older:  # 가장 가까운 전 기록부터 · 줄어든 기록은 버림
                if v - pv >= 0:
                    sp = {"vph": round((v - pv) / ((now - pt) / 3600)), "avg": False, "h": age}
                    break
        if sp is None:
            if age is None:
                return None
            sp = {"vph": round(v / age), "avg": True, "h": age}
    sp["hour"] = sp["vph"]  # 옛 화면(index · v2)은 hour 를 읽음
    _SPEEDS.append((platform, m.get("external_id"), sp))
    return sp


def _age_bucket(h):
    for i, b in enumerate(AGE_EDGES):
        if h < b:
            return i
    return len(AGE_EDGES)


def fill_age_x(extra=()):
    """같은 플랫폼 · 같은 나이 칸 가운데값 대비 배수(ax). 칸에 영상이 3개 이상일 때만 · 자료가 준 ax 는 그대로.
    extra = 화면에서 더 넣을 (platform, key, dict) 목록(바깥 순위 · 중국 줄 등 · vph 와 h 가 있는 dict)."""
    import statistics
    rows, seen = [], set()
    for plat, key, sp in list(_SPEEDS) + list(extra):
        if (plat, key) in seen or sp.get("h") is None or not sp.get("vph"):
            continue
        seen.add((plat, key))
        rows.append((plat, _age_bucket(sp["h"]), sp))
    med = {}
    for plat, b, sp in rows:  # 지금 시간당은 지금끼리 · 평균은 평균끼리(섞으면 오래된 영상의 낮은 평균 때문에 배수가 부풀어요)
        med.setdefault((plat, b, bool(sp.get("avg"))), []).append(sp["vph"])
    med = {k: statistics.median(v) for k, v in med.items() if len(v) >= 3}
    for plat, key, sp in list(_SPEEDS) + list(extra):
        if sp.get("ax") is not None or sp.get("h") is None or not sp.get("vph"):
            continue
        md_ = med.get((plat, _age_bucket(sp["h"]), bool(sp.get("avg"))))
        if md_:
            sp["ax"] = round(sp["vph"] / md_, 1)


# 음원 분위기 꼬리표(2026-12-07 · 총괄 '음원 분위기 꼬리표 2단계'): data/music_mood.json 은 키워드 랭킹 세션의 맥 설명 작업이
# 하루 두 번 쓰고 대시보드는 읽기만 한다. ids(items.external_id → 곡키) → songs[곡키] = {mood, team_match}.
# 파일이 없거나 깨지면 꼬리표 없이 지금처럼 만든다(순위표는 그대로).
MOOD_FILE = db.ROOT / "data" / "music_mood.json"
MOOD_NAMES = ("creepy", "indie", "phonk", "jpop", "meme")
_MOOD = None


def mood_map():
    """external_id → {"mood": str|None, "team": bool}. 문제가 있으면 빈 dict."""
    global _MOOD
    if _MOOD is not None:
        return _MOOD
    _MOOD = {}
    try:
        d = json.loads(MOOD_FILE.read_text(encoding="utf-8"))
        songs, ids = d.get("songs") or {}, d.get("ids") or {}
        for ext, key in ids.items():
            s = songs.get(key) if isinstance(key, str) else None
            if not isinstance(s, dict):
                continue
            mood = s.get("mood") if s.get("mood") in MOOD_NAMES else None
            team = s.get("team_match") is True
            if mood or team:
                _MOOD[str(ext)] = {"mood": mood, "team": team}
    except Exception as e:  # 없음 · 깨짐 → 꼬리표 없이
        print(f"음원 분위기 꼬리표 건너뜀({type(e).__name__})")
    return _MOOD


# 워크플로(.github/workflows/daily.yml)의 TikTok 예약 규칙과 같게 유지할 것
# 음원 · 영상 모두 매주 월요일(영상은 12/15 부터 매주 · 사용자 결정)
# 해시태그(keyword) = 키워드 랭킹 수집(collect_kr.py): 기준일 2026-12-07 로부터 짝수 날
TIKTOK_REF_MONDAY = date(2026, 12, 7)
TIKTOK_EVERY_WEEKS = {"sound": 1, "video": 1}   # 12/15 사용자 결정: 영상도 매주(2주 → 1주 · 월 +$0.43)
KR_HISTORY = db.ROOT / "data" / "keyword_rank" / "history.json"
KR_EVERY_DAYS = 2
KR_SWITCH = "2026-12-08"  # 이날부터 대시보드 TikTok 해시태그 = 키워드 랭킹 해시태그 (그 전 기록은 DB 그대로)


def _kr_history():
    return json.loads(KR_HISTORY.read_text(encoding="utf-8")) if KR_HISTORY.exists() else {"snapshots": []}


def with_keyword_rank(conn):
    """대시보드 TikTok 해시태그 수집은 멈추고(키워드 랭킹과 같은 Apify 수집을 두 번 사지 않게) 키워드 랭킹 해시태그를 쓴다.
    trends.db 는 건드리지 않고, 메모리 복사본에 KR_SWITCH 이후 날짜의 키워드 랭킹 스냅샷을 tiktok/keyword 로 넣는다."""
    mem = sqlite3.connect(":memory:")
    conn.backup(mem)
    mem.row_factory = conn.row_factory
    last = {}
    for s in sorted(_kr_history()["snapshots"], key=lambda s: s["at"]):
        if s["at"][:10] >= KR_SWITCH:
            last[s["at"][:10]] = s  # 하루에 하나(마지막)
    have = {r[0] for r in mem.execute("SELECT DISTINCT date FROM items WHERE platform='tiktok' AND kind='keyword'")}
    added = 0
    for d, s in last.items():
        if d in have:
            continue
        for name, rows in s["lists"].items():
            if not name.startswith("tiktok:"):
                continue
            mem.executemany(
                "INSERT INTO items (run_id,date,platform,kind,region,rank,external_id,title,url,extra) VALUES (0,?,?,?,?,?,?,?,?,?)",
                [(d, "tiktok", "keyword", name.split(":")[1], r["rank"], r["key"], r["title"], r.get("url"),
                  json.dumps({"posts": r.get("posts"), "views": r.get("views")}, ensure_ascii=False)) for r in rows])
            added += len(rows)
    mem.commit()
    print(f"TikTok 해시태그: 키워드 랭킹 스냅샷 {added}줄을 화면용으로 합침({KR_SWITCH}부터)")
    return mem


def next_hashtag_day():
    """키워드 랭킹 수집일(기준일로부터 짝수 날). 오늘 이미 빠짐없이 모았으면 그다음 회차."""
    today = date.fromisoformat(db.today_kst())
    done = any(s["at"][:10] == today.isoformat() and not s.get("missing") for s in _kr_history()["snapshots"])
    d = today + timedelta(days=1) if done else today
    while (d - TIKTOK_REF_MONDAY).days % KR_EVERY_DAYS:
        d += timedelta(days=1)
    return d.isoformat()


def next_tiktok_collect(conn):
    """화면 표시용: 종류별 다음 TikTok 예약 수집일(KST). 오늘 이미 수집했으면 그다음 회차."""
    today = date.fromisoformat(db.today_kst())
    out = {}
    for kind, every in TIKTOK_EVERY_WEEKS.items():
        done_today = conn.execute(
            "SELECT 1 FROM items WHERE platform='tiktok' AND kind=? AND date=? LIMIT 1",
            (kind, today.isoformat())).fetchone()
        d = today
        while True:
            if (d.weekday() == 0 and ((d - TIKTOK_REF_MONDAY).days // 7) % every == 0
                    and not (d == today and done_today)):
                out[kind] = d.isoformat()
                break
            d += timedelta(days=1)
    return out


def meta(conn):
    out = {}
    for p in PLATFORMS:
        dates = [r[0] for r in conn.execute(
            "SELECT DISTINCT date FROM items WHERE platform=? ORDER BY date DESC", (p,))]
        regions = [r[0] for r in conn.execute(
            "SELECT DISTINCT region FROM items WHERE platform=? ORDER BY region", (p,))]
        last_ok = conn.execute(
            "SELECT finished_at FROM runs WHERE platform=? AND status IN ('success','partial')"
            " ORDER BY id DESC LIMIT 1", (p,)).fetchone()
        last = conn.execute(
            "SELECT status, finished_at FROM runs WHERE platform=? AND status!='running'"
            " ORDER BY id DESC LIMIT 1", (p,)).fetchone()
        # 날짜마다 실제로 수집된 국가(국가 구성이 바뀌어도 빈 국가 칩이 나오지 않게)
        by_date = {}
        for d, r in conn.execute(
                "SELECT DISTINCT date, region FROM items WHERE platform=? ORDER BY date, region", (p,)):
            by_date.setdefault(d, []).append(r)
        out[p] = {
            "dates": dates, "regions": regions, "regions_by_date": by_date,
            "last_success_at": last_ok[0] if last_ok else None,
            "last_run": dict(last) if last else None,
        }
    out["tiktok"]["next_collect"] = {**next_tiktok_collect(conn), "keyword": next_hashtag_day()}
    return out


# 공통 잠금(다섯 사이트 같은 비밀번호): SITE_PASSWORD 가 있으면 데이터 JSON 을 실제로 암호화한다.
# 월별 인기 영상(encrypt_site.mjs)과 같은 방식: AES-256-GCM, 키 = PBKDF2-SHA256 600000회(빌드마다 무작위 salt),
# 파일 = base64(iv 12바이트 + 암호문 + 태그 16바이트), 이름은 .json → .enc. salt·회수는 data/lock.json(비밀 아님).
# SITE_PASSWORD 가 없으면 지금처럼 평문으로 만들고 경고만 남긴다(사이트가 깨지지 않게). 비밀번호 값은 어디에도 출력하지 않는다.
PBKDF2_ITER = 600000
_KEY = None


def setup_encryption(base):
    global _KEY
    pw = os.environ.get("SITE_PASSWORD", "").strip()  # 붙여 넣을 때 딸려 온 줄바꿈·공백 제거(월별 인기 영상과 같게)
    if not pw:
        print("::warning::SITE_PASSWORD 없음 - 데이터를 암호화하지 않고 만듭니다(비공개 경로만으로 보호).")
        (base / "data" / "lock.json").write_text('{"encrypted":false}', encoding="utf-8")  # 화면이 404 없이 평문 모드를 알게
        return
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    salt = os.urandom(16)
    _KEY = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=PBKDF2_ITER).derive(pw.encode("utf-8"))
    (base / "data" / "lock.json").write_text(
        json.dumps({"encrypted": True, "salt": base64.b64encode(salt).decode(), "iter": PBKDF2_ITER}), encoding="utf-8")
    print("데이터 암호화 사용(AES-GCM)")


# 배포 뒤 그림 확인(12/8 총괄): 이번 빌드 자료가 가리키는 우리 그림 파일(thumbs · covers · brief_thumbs)을 탭별로 모아
#   .deploy_imgs.json(git 밖 · 사이트 밖)에 남겨요 → deploy_check.py 가 실제 주소에서 HEAD 로 받아 봐요.
_IMG_RE = re.compile(r"(?<![\w-])(?:data/market/)?((?:thumbs|covers|brief_thumbs|meme_thumbs|x_covers)/[\w\-./]+?\.(?:jpg|jpeg|png|webp))")  # 폴더 이름 통째로(meme_thumbs 를 thumbs 로 읽지 않게)
IMG_REFS = {}
_IMG_TABS = ("youtube", "tiktok", "instagram", "china", "home", "brief")


def _note_imgs(path, obj):
    if isinstance(obj, dict) and any(k in obj for k in _IMG_TABS[:4]):
        parts = [(k if k in _IMG_TABS else "home", v) for k, v in obj.items() if k != "thumbs"]
        for k, v in (obj.get("thumbs") or {}).items():  # 썸네일 색인 {줄 주소 · name:<플랫폼>:<이름> · cover:<키>: 그림} → 주소 · 이름으로 탭을 정해요
            ks = str(k)
            tab = next((t for t, w in (("youtube", "youtu"), ("tiktok", "tiktok"), ("instagram", "instagram"), ("china", "bilibili"), ("china", "douyin")) if w in ks.split("?")[0]), "")
            tab = tab or ("china" if ks.startswith("cover:") else ks.split(":")[1] if ks.startswith("name:") and ks.count(":") >= 2 else "home")
            parts.append((tab if tab in _IMG_TABS else "home", v))
    else:
        parts = [(path.stem, obj)]
    for tab, v in parts:
        for m in _IMG_RE.findall(json.dumps(v, ensure_ascii=False)):
            if ".." not in m:
                IMG_REFS.setdefault(tab, set()).add(m)


def write_json(path, obj, gz=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    _note_imgs(path, obj)
    if _KEY is None:
        path.write_text(text, encoding="utf-8")
        return
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    raw = text.encode("utf-8")
    if gz:  # 큰 자료(platform.enc): 암호화 전에 gzip · 화면(guide.html dec)이 1f8b 로 알아보고 풂
        import gzip
        raw = gzip.compress(raw, 9, mtime=0)
    iv = os.urandom(12)
    blob = iv + AESGCM(_KEY).encrypt(iv, raw, None)  # 암호문 뒤에 태그 16바이트가 붙어 나옴
    path.with_suffix(".enc").write_text(base64.b64encode(blob).decode(), encoding="utf-8")


def write_root(access):
    """루트(/) 화면. SITE_PASSWORD 가 있으면 공통 잠금 화면(static/gate.html) + gate.json(비공개 경로를 암호화한 덩어리).
    gate.json 은 데이터와 같은 방식(AES-256-GCM · PBKDF2-SHA256 600000회)이지만 salt 는 따로 만든다.
    비공개 경로 값은 평문으로 어디에도 쓰지 않고 출력도 하지 않는다. 비밀번호가 없으면 예전처럼 Not found."""
    pw = os.environ.get("SITE_PASSWORD", "").strip()
    if not pw:
        OUT.joinpath("index.html").write_text(
            '<!doctype html><meta charset="utf-8"><meta name="robots" content="noindex">'
            "<title>Not found</title><p>Not found</p>", encoding="utf-8")
        return
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    salt, iv = os.urandom(16), os.urandom(12)
    key = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=PBKDF2_ITER).derive(pw.encode("utf-8"))
    blob = iv + AESGCM(key).encrypt(iv, access.encode("utf-8"), None)
    OUT.joinpath("gate.json").write_text(json.dumps({
        "salt": base64.b64encode(salt).decode(), "iter": PBKDF2_ITER,
        "data": base64.b64encode(blob).decode()}), encoding="utf-8")
    # 공통 스타일은 대시보드 index.html 의 맨 앞 공통 블록을 그대로 가져와요(따로 고칠 곳이 생기지 않게).
    dash = (db.ROOT / "static" / "index.html").read_text(encoding="utf-8")
    css = dash.split("<style>", 1)[1].split("/* ---- 공통 메뉴", 1)[0]
    page = (db.ROOT / "static" / "gate.html").read_text(encoding="utf-8").replace("/*COMMON_CSS*/", css.strip(), 1)
    OUT.joinpath("index.html").write_text(page, encoding="utf-8")
    print("루트 잠금 화면 생성(비공개 경로는 암호화해서만 둠)")


def built_label():
    """각 탭 머리 기준 한 줄(2026-12-08 사용자 승인): 빌드 시각(한국) → '12/9 오전 기준' · 오후 '오후 기준' · 13:30 대안 배포(BUILD_SLOT=alt) '오후 보충'"""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    n = datetime.now(ZoneInfo("Asia/Seoul"))
    part = "오전 기준" if n.hour < 12 else ("오후 보충" if os.environ.get("BUILD_SLOT") == "alt" else "오후 기준")
    return f"{n.month}/{n.day} {part}"


GUIDE_PAGES = ("home", "youtube", "tiktok", "instagram", "china", "music", "tools")  # 🎵 music 12/8 메뉴 갱신 12  # 플랫폼 탭 1단계(2026-12-08 · 설계서_플랫폼탭)


def write_guides(base):
    """<비공개 경로>/<page>/index.html 안내 페이지 5개. 머리(공통 스타일 · 공통 메뉴 · 공통 잠금)는 대시보드 index.html 에서
    그대로 가져와요(메뉴 갱신 때 따로 고칠 곳이 없게). 메뉴에 data-sub="<page>/" 탭이 있으면 그 탭을 '지금 위치'로 표시해요."""
    dash = (db.ROOT / "static" / "index.html").read_text(encoding="utf-8")
    head = dash.split('<div class="wrap">', 1)[0]
    body = (db.ROOT / "static" / "guide.html").read_text(encoding="utf-8")
    label = built_label()
    from datetime import datetime as _dt
    from zoneinfo import ZoneInfo as _Z
    built_at = _dt.now(_Z("Asia/Seoul")).isoformat(timespec="minutes")   # 화면 맨 위 '마지막 배포' 한 줄(12/14 신선도 표시)
    for p in GUIDE_PAGES:
        h = head
        mine = f'data-sub="{p}/"'
        if mine in h:  # 메뉴 갱신 8(5탭) 뒤: 자기 탭만 on
            h = h.replace(' class="on" aria-current="page"', "")
            h = re.sub(r'<a ([^>]*?)' + re.escape(mine), r'<a class="on" aria-current="page" \1' + mine, h, count=1)
        h = h.replace("<title>트렌드 대시보드</title>", "<title>트렌드 사이트</title>", 1)
        (base / p).mkdir()
        (base / p / "index.html").write_text(h + body.replace('const PAGE = "__PAGE__";', f'const PAGE = "{p}";\nconst BUILT_LABEL = {json.dumps(label, ensure_ascii=False)};\nconst BUILT_AT = {json.dumps(built_at)};', 1), encoding="utf-8")
    print(f"안내 페이지 {len(GUIDE_PAGES)}개 생성")


# 플랫폼 탭 2단계(2026-12-08): 플랫폼 페이지가 ①②③을 한 화면에 보여 주도록 짧은 목록만 모은 자료(data/platform.enc).
# ② = 지금 있는 순위(trends · 키워드 랭킹 스냅샷)의 위 10개 · ① TikTok/Instagram = data/market/ 이번 달 누적(바깥 순위 · 키워드 세션)
#   + Spytrend 무료 8개 · 해시태그. YouTube ① 은 월별 암호화 자료(monthly/data/)를 화면에서 바로 읽어요. 추가 수집 · 비용 0.
MARKET = db.ROOT / "data" / "market"
NOW_N, MONTH_N = 50, 50   # 12/16 사용자 지시: 순위 목록 처음 50개(12/14 엔 20 · 전엔 10)


_IPD = None


def _ipdict():
    global _IPD
    if _IPD is None:
        import build_v2
        gen = build_v2._load(build_v2.RULES / "generic_tags.json", {}).get("tags", [])
        _IPD = [{"name": d["name"], "cat": d["cat"], "keys": d["keys"]} for d in build_v2.with_aliases(
            build_v2._load(build_v2.RULES / "ip_dict.json", []), build_v2._load(build_v2.RULES / "ip_aliases.json", {}), gen)]
    return _IPD


def _ipnorm(x):
    return re.sub(r"[#\s_\-:'’.]", "", str(x).lower())


def _ipfind(title):
    """v2 · guide 의 findIp 와 같은 규칙("=" 키는 낱말 하나와 같을 때만) → IP 사전 한 줄 또는 None"""
    if not title:
        return None
    n = _ipnorm(title)
    ws = [w for w in (_ipnorm(t) for t in re.split(r"[\s#,.!?()\[\]{}「」『』【】|/・:;\"“”'’&+~-]+", str(title))) if w]
    for d in _ipdict():
        for k in d["keys"]:
            if (k[:1] == "=" and (n == _ipnorm(k[1:]) or _ipnorm(k[1:]) in ws)) or (k[:1] != "=" and _ipnorm(k) in n):
                return d
    return None


def _ipcat(title):
    d = _ipfind(title)
    return d["cat"] if d else ""


def _cross(B):
    """보완 B(2026-12-08 · 사용자 승인): 같은 IP 가 여러 플랫폼의 ① · ② 목록에 같이 있으면 → [{name, cat, plats, n, ex:{plat: 예시 제목}}] (2곳 이상만)"""
    seen = {}

    def https(u):
        return u if isinstance(u, str) and u.startswith("https://") else None

    def add(plat, *titles, row=None):
        for t in titles:
            d = _ipfind(t)
            if d:
                e = seen.setdefault(d["name"], {"name": d["name"], "cat": d["cat"], "plats": {}, "n": 0, "vids": {}})
                e["n"] += 1
                e["plats"].setdefault(plat, str(t)[:80])
                # 이 IP 로 잡힌 실제 영상 · 게시물(12/8 총괄 · 같이 뜨는 것 → 미리보기 창 · 플랫폼마다 3개까지)
                r = row or {}
                u = https(r.get("u") or r.get("url"))
                V = e["vids"].setdefault(plat, [])
                if u and len(V) < 3 and all(v["u"] != u for v in V):
                    n = r.get("n") if r.get("n") is not None else r.get("views")
                    V.append({"u": u, "t": str(r.get("tk") or r.get("t") or r.get("title") or t)[:120], "img": https(r.get("img") or r.get("thumb") or r.get("ci") or r.get("cv")),
                              "n": n if isinstance(n, (int, float)) else None})
                return

    def rows(b):
        return (b or {}).get("items") or []
    Y, T, I, C = B["youtube"], B["tiktok"], B["instagram"], B["china"]
    for b in (Y.get("now") or {}).values():
        for r in rows(b):
            add("youtube", r.get("t"), row=r)
    for r in rows(T.get("month")):
        add("tiktok", r.get("title"), row=r)
    for k in ("sound", "video"):
        for r in rows((T.get("now") or {}).get(k)):
            add("tiktok", r.get("t"), row=r)
    for reg in ((T.get("now") or {}).get("hashtag") or {}).values():
        for r in reg or []:
            add("tiktok", r.get("t"))
    for r in rows(I.get("month")):
        add("instagram", r.get("title"), row=r)
    for r in (I.get("now") or {}).get("topics") or []:
        add("instagram", r.get("t"))
    S = I.get("spytrend") or {}
    for r in S.get("reels") or []:
        add("instagram", r.get("title"), row=r)
    for r in S.get("hashtags") or []:
        add("instagram", r.get("name"))
    for v in (C.get("now") or {}).values():
        for L in v.get("lists") or []:
            for r in L.get("items") or []:
                add("china", r.get("tk"), r.get("t"), row=r)
    for k, a in (C.get("month") or {}).items():
        if isinstance(a, list):
            for r in a:
                add("china", r.get("tk"), r.get("t"), row=r)
    out = [dict(e, plats=list(e["plats"]), ex=e["plats"], keys=[k for k in (next((d["keys"] for d in _ipdict() if d["name"] == e["name"]), []) or [])][:12])
           for e in seen.values() if len(e["plats"]) >= 2]
    # 12/14 개조 2주 시험(총괄 · 평가 12/28): 순위 = 곳 수 → '평소(기준선) 대비 이번 주 급상승'(표본 크기 보정) · 키워드 세션 data/market/ip_counts.json(주별 IP 줄 수 · 표본 총수)
    sg = _ip_surge()   # 키워드 세션 ip_surge.json(12/14): 급상승 = 이번 주 건수 − 직전 4주 평균 점유율 × 표본 · 있으면 이것을 먼저 씀
    if sg:
        for e in out:
            r = sg["rows"].get(e["name"])
            if r:
                e["sn"], e["st"] = r["n"], sg["tot"]
                if r["rated"]:
                    e["sb"], e["sd"] = r["ratio"], r["delta"]
        if any(e.get("sd") is not None for e in out):
            return sorted(out, key=lambda e: (-(e.get("sd") if e.get("sd") is not None else -9), -len(e["plats"]), -e["n"]))[:30]
    tr = _ip_trend()
    for e in out:
        t = tr["now"].get(e["name"]) if tr else None
        if t:
            e["sn"], e["st"] = t["n"], t["tot"]
            if tr["base"]:
                e["sb"] = round(t["share"] / max(tr["base"].get(e["name"], 0.0), 0.005), 1)   # 평소 점유율 대비 배수(기준선 0 은 0.5% 로 바닥)
                e["sd"] = round(t["share"] - tr["base"].get(e["name"], 0.0), 4)               # 점유율 증가량(표본 크기 보정)
    if tr and tr["base"]:
        return sorted(out, key=lambda e: (-(e.get("sd") if e.get("sd") is not None else -9), -len(e["plats"]), -e["n"]))[:30]
    return sorted(out, key=lambda e: (-len(e["plats"]), -e["n"]))[:30]


def _ip_surge():
    """data/market/ip_surge.json → {tot: 표본 줄 수 합, rows:{IP: {n, rated(기준선 2주 이상 쌓인 플랫폼 있음), ratio, delta}}} · comparable:false 플랫폼은 뺌 · 없으면 None."""
    try:
        P = json.loads((MARKET / "ip_surge.json").read_text(encoding="utf-8")).get("platforms") or {}
    except Exception:
        return None
    rows, tot = {}, 0
    for v in P.values():
        if not isinstance(v, dict) or v.get("comparable") is not True:
            continue
        tot += int(v.get("sample_total") or 0)
        rated = int(v.get("base_weeks") or 0) >= 2   # 기준 1주뿐인 플랫폼은 참고만(순위에 안 넣음)
        for r in v.get("rows") or []:
            if not isinstance(r, dict) or not r.get("name") or r.get("base_share") is None:
                continue
            d = rows.setdefault(r["name"], {"n": 0, "rated": False, "ratio": 1.0, "delta": 0.0})
            d["n"] += int(r.get("n") or 0)
            if rated:
                d["rated"] = True
                d["delta"] += float(r.get("delta_n") or 0)
                d["ratio"] = max(d["ratio"], float(r.get("ratio") or 1.0))
    return {"tot": tot, "rows": rows} if tot else None


def _ip_trend():
    """data/market/ip_counts.json {weeks:{날짜:{플랫폼:{total, counts:{IP:줄 수}}}}} → 이번 주(가장 늦은 주) IP 점유율 · 앞 4주 평균 점유율(기준선) · 없으면 None.
    점유율 = 세 플랫폼 줄 수 합 ÷ 표본 총수 합(표본 크기 보정). 앞 주가 없으면 base 는 빈 칸(= 기준선 쌓는 중)."""
    try:
        W = json.loads((MARKET / "ip_counts.json").read_text(encoding="utf-8")).get("weeks") or {}
    except Exception:
        return None
    ks = sorted(W)
    if not ks:
        return None

    def agg(w):
        c, tot = {}, 0
        for pl in (W.get(w) or {}).values():
            tot += int((pl or {}).get("total") or 0)
            for k, v in ((pl or {}).get("counts") or {}).items():
                if isinstance(v, (int, float)):
                    c[k] = c.get(k, 0) + v
        return c, tot
    c, tot = agg(ks[-1])
    if not tot:
        return None
    now = {k: {"n": int(v), "tot": tot, "share": v / tot} for k, v in c.items()}
    prev = [agg(w) for w in ks[-5:-1]]
    prev = [(pc, pt) for pc, pt in prev if pt]
    base = {}
    if prev:
        for k in set().union(*[pc for pc, _ in prev]):
            base[k] = sum(pc.get(k, 0) / pt for pc, pt in prev) / len(prev)
        for k in now:
            base.setdefault(k, 0.0)
    return {"week": ks[-1], "now": now, "base": base, "weeks": len(ks)}


def _cross_rep(B):
    """같이 뜨는 것 줄에 브리프 ② IP 카드의 rep(실제 영상)를 더해요(12/8 총괄) · 이름이 같은 IP 카드만."""
    for S in (B.get("brief") or {}).get("sections") or []:
        if S.get("key") != "ip":
            continue
        for R in S.get("rows") or []:
            for x in R.get("items") or []:
                d = _ipfind(x.get("t")) or _ipfind(x.get("o"))
                e = next((e for e in B.get("cross") or [] if d and e["name"] == d["name"]), None)
                if not e:
                    continue
                V = e["vids"].setdefault(R.get("p") or "youtube", [])
                for r in x.get("rep") or []:
                    if r.get("u") and len(V) < 3 and all(v["u"] != r["u"] for v in V):
                        V.append({"u": r["u"], "t": r.get("t") or x.get("t") or "", "img": None, "il": r.get("il"), "n": r.get("n")})


def _cross_explain():
    """키워드 설명(키워드 세션 data/market/cross_explain.json · 12/8 총괄): {키: {name, what, why_now, origin, how_used, facts[], sources[], made_at}} · 주소는 https 만 · 없으면 {}"""
    f = MARKET / "cross_explain.json"
    if not f.exists() and os.environ.get("MOCK_COPY") == "1" and os.environ.get("ACCESS_PATH", "").startswith("local-test"):  # 로컬 미리보기 전용 예시(배포엔 없음)
        return {"spiderman": {"name": "Spider-Man", "what": "[예시] 마블 코믹스의 거미 영웅이에요.", "why_now": "[예시] 새 애니 영화 예고편이 이번 주 나왔어요.",
                              "origin": "[예시] 1962년 만화책에서 처음 나왔어요.", "how_used": "[예시] 거미줄 쏘기 흉내 · 변신 컷 밈으로 많이 써요.",
                              "facts": [{"label": "첫 등장", "value": "1962년", "source": "위키백과", "url": "https://ko.wikipedia.org/wiki/스파이더맨"},
                                        {"label": "검색 관심도(7일)", "value": "높음", "source": "Google Trends", "url": "https://trends.google.com/"}],
                              "sources": [{"name": "Know Your Meme", "url": "https://knowyourmeme.com/"}, {"name": "위키백과", "url": "https://ko.wikipedia.org/wiki/스파이더맨"}],
                              "made_at": "2026-12-08"}}
    if not f.exists():
        return {}
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"  cross_explain 건너뜀: {str(e)[:80]}")
        return {}
    d = d.get("items", d) if isinstance(d, dict) else {}
    S = lambda v, n=600: str(v)[:n] if isinstance(v, (str, int, float)) and str(v).strip() else None
    H = lambda u: u if isinstance(u, str) and u.startswith("https://") else None
    out = {}
    for k, v in (d.items() if isinstance(d, dict) else []):
        if not isinstance(v, dict):
            continue
        out[str(k)[:80]] = {"name": S(v.get("name"), 80), "what": S(v.get("what")), "why_now": S(v.get("why_now")), "origin": S(v.get("origin")), "how_used": S(v.get("how_used")),
                            "facts": [{"label": S(f.get("label"), 60), "value": S(f.get("value"), 120), "source": S(f.get("source"), 60), "url": H(f.get("url"))}
                                      for f in (v.get("facts") or [])[:10] if isinstance(f, dict) and f.get("label")],
                            "sources": [{"name": S(x.get("name"), 60), "url": H(x.get("url"))} for x in (v.get("sources") or [])[:12] if isinstance(x, dict) and H(x.get("url"))],
                            "made_at": S(v.get("made_at"), 30), "summary": S(v.get("summary"), 80), "thin": bool(v.get("thin")) or None}
        # 설명란 통일(12/21 총괄 확정 칸 이름): kind · why · meaning · origin · rep_videos · reactions · used_in · top_comments · lyrics_terms · rep_comments · terms · basis
        o = out[str(k)[:80]]
        for f in ("kind", "basis"):
            if S(v.get(f), 20):
                o[f] = S(v.get(f), 20)
        for f in ("why", "meaning", "lyrics_terms", "terms"):
            if S(v.get(f), 500):
                o[f] = S(v.get(f), 500)
        for f in ("top_comments", "reactions", "rep_comments"):
            L = [" ".join(c.split())[:200] for c in (v.get(f) or []) if isinstance(c, str) and c.strip()][:3] if isinstance(v.get(f), list) else []
            if L:
                o[f] = L
        for f, n in (("rep_videos", 3), ("used_in", 2)):
            L = [{"u": H(r.get("url")), "p": S(r.get("platform"), 12), "t": S(r.get("title"), 120)} for r in (v.get(f) or [])[:n] if isinstance(r, dict) and H(r.get("url"))] if isinstance(v.get(f), list) else []
            if L:
                o[f] = L
        out[str(k)[:80]] = {kk: vv for kk, vv in out[str(k)[:80]].items() if vv is not None}
    # IP 요약(키워드 세션 data/market/ip_summary.json · 12/14 사용자): IP 이름 키는 이 요약(기본 내용 · 유행 이유 · 소비 방식 · 근래 대표 소식)으로 덮어 보여요 · LPI 숫자는 안 씀(카드 회색 줄 삭제 결정)
    try:
        sm = json.loads((MARKET / "ip_summary.json").read_text(encoding="utf-8"))
        for k, v in (sm.get("items") or {}).items():
            if not isinstance(v, dict) or not S(v.get("basic")):
                continue
            rc = [{"t": S(r.get("title"), 120), "u": H(r.get("url")), "img": H(r.get("thumb")), "p": S(r.get("plat"), 12), "n": r["views"] if isinstance(r.get("views"), (int, float)) else None}
                  for r in (v.get("recent") or [])[:5] if isinstance(r, dict) and H(r.get("url")) and S(r.get("title"))]
            e = {"name": S(k, 80), "what": S(v.get("basic")), "why_now": S(v.get("why")), "how_used": S(v.get("how_consumed")), "use_label": "어떻게 소비되나",
                 "recent": rc or None, "made_at": S(sm.get("updated"), 30), "ipsum": True}
            out[str(k)[:80]] = {kk: vv for kk, vv in e.items() if vv is not None}
    except Exception:
        pass
    return out


def _keep(items, title_of, n=None):
    """장르 고르기(2026-12-08 · '전체에서 거른 뒤 위 10'): 위 n 개 + 장르마다 그 장르의 위 n 개를 남겨요(순서 그대로)."""
    n = n or NOW_N
    seen, per = set(), {}
    out = []
    for i, x in enumerate(items):
        c = _ipcat(title_of(x))
        take = i < n
        if c and per.get(c, 0) < n:
            per[c] = per.get(c, 0) + 1
            take = True
        if take:
            out.append(x)
    return out


def _pubday(m):
    """올린 날(한국 날짜 YYYY-MM-DD · 12/8 총괄): YouTube = videos.list 의 publishedAt(이미 받는 응답 · 할당량 0) ·
    TikTok = Apify 결과의 올린 시각, 없으면 영상 번호(앞 32비트 = 올린 초)에서 · 추가 호출 0 · 모르면 None."""
    e = m.get("extra") or {}
    v = e.get("published")
    if not v and "/video/" in (m.get("url") or "") and re.fullmatch(r"\d{15,22}", str(m.get("external_id") or "")):
        v = int(m["external_id"]) >> 32
    try:
        if isinstance(v, (int, float)) and 1.1e9 < v < 4e9:
            t = datetime.fromtimestamp(v, timezone.utc)
        elif isinstance(v, str) and re.match(r"\d{4}-\d{2}-\d{2}", v):
            t = datetime.fromisoformat(v.replace("Z", "+00:00")) if "T" in v else None
            if t is None:
                return v[:10]
            if t.tzinfo is None:
                t = t.replace(tzinfo=timezone.utc)
        else:
            return None
        return (t + timedelta(hours=9)).strftime("%Y-%m-%d")
    except Exception:
        return None


def _row(m, sub, n, label):
    e = m.get("extra") or {}
    vid = m.get("external_id") if "youtube.com" in (m.get("url") or "") else None
    return {"t": m.get("title"), "u": m.get("url"), "s": e.get(sub) if sub else None, "n": e.get(n), "nl": label,
            "img": f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg" if vid and re.fullmatch(r"[\w-]{11}", vid) else None,
            "cv": e.get("cover") if isinstance(e.get("cover"), str) and e["cover"].startswith("https://") else None,  # TikTok 음원 · 영상 표지(서명 주소 · 깨지면 로고 칸 · 12/8 디자인 제안)
            "new": bool(m.get("is_new")), "ch": m.get("change"), "r": m.get("rank"), "p": _pubday(m),
            "via": e.get("via") if e.get("via") in ("vosscore", "buzzlytics", "month", "chartslist") else None,  # 쇼츠: 바깥 순위에서 찾은 후보(12/8)
            "vp": m.get("speed")}  # 뜨는 속도 v2 {vph, avg, h, ax} · 화면 첫째 숫자(12/8 밤)


# 읽은 시각 · 출처 · '자료 늦음'(조회수 신뢰도 ③ · 2026-12-08 · 총괄 승인): 칸마다 마지막으로 읽은 시각(UTC)과 출처 이름,
# 늦음 기준 시간(이 시간이 지나도 새로 안 읽혔으면 화면에 '자료 늦음'). TikTok 은 줄에 시각이 없어 그날 수집 끝난 시각을 써요.
FRESH = {("youtube", "video"): ("YouTube 인기 차트", 30, ""), ("youtube", "sound"): ("YouTube 인기 차트(음악)", 30, ""),
         ("youtube", "keyword"): ("YouTube 인기 차트 태그", 30, ""), ("youtube", "week"): ("YouTube 다시 읽음", 30, ""),
         ("youtube", "shorts"): ("YouTube 검색 + 바깥 순위 후보 · 다시 읽음", 30, ""),
         ("tiktok", "sound"): ("TikTok 음원 순위(Apify)", 8 * 24 + 6, "매주"), ("tiktok", "video"): ("TikTok 인기 영상(Apify)", 15 * 24 + 6, "2주마다")}


def _fresh(conn, p, k, d):
    src, late, every = FRESH.get((p, k), ("", 0, ""))
    at = None
    for (ex,) in conn.execute("SELECT extra FROM items WHERE platform=? AND kind=? AND date=?", (p, k, d)):
        f = (json.loads(ex or "{}") or {}).get("fetched")
        if f and (not at or f > at):
            at = f
    if not at:
        r = conn.execute("SELECT MAX(finished_at) FROM runs WHERE platform=? AND date=? AND status IN ('success','partial')", (p, d)).fetchone()
        if r and r[0]:
            try:
                at = datetime.fromisoformat(r[0]).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            except ValueError:
                at = None
    return {"at": at, "src": src, "late_h": late, "every": every}


def _srcst():
    """data/market/sources_status.json(자료형식_data_market.md) → 화면용 {이름: {read_at, data_through, same_as, note}} · 없거나 형식이 다르면 {}"""
    try:
        d = json.loads((MARKET / "sources_status.json").read_text(encoding="utf-8"))
        return {k: {"read_at": v.get("read_at"), "data_through": v.get("data_through"), "same_as": v.get("same_as"),
                    "note": v.get("read_at_note"), "null": v.get("null_values")}
                for k, v in (d.get("sources") or {}).items() if isinstance(v, dict)}
    except Exception:
        return {}


def _now(conn, p, k, sub, n, label):
    ds = kind_dates(conn, p, k, "ALL")
    if not ds:
        return None
    t = trends(conn, p, k, ds[0], "ALL")
    first = dict(conn.execute("SELECT external_id, MIN(date) FROM items WHERE platform=? AND kind=? GROUP BY external_id", (p, k)).fetchall())
    rows = []
    for m in _keep(t["items"], lambda m: m.get("title")):
        r = _row(m, sub, n, label)
        if not r["p"] and first.get(m.get("external_id")):
            r["first"] = first[m["external_id"]]  # 올린 날을 모르면 '처음 본 날'(우리 수집에 처음 나온 날)
        rows.append(r)
    return {"date": t["date"], "items": rows, **_fresh(conn, p, k, t["date"])}


TT_OUT_MAX = 30   # 바깥 순위에서 합치는 TikTok 영상 상한(12/14 총괄 승인 · Apify 0)


def _tt_outside(conn, items):
    """TikTok 영상 목록(Apify 는 2주에 한 번)에 빠진 '지금 뜬' 영상을 바깥 순위에서 합쳐요(12/14 총괄 승인 · 놓침률 3/3 대응).
    vosscore · buzzlytics 주간 위 20 합집합(둘 다 누적 조회수지만 받은 시각이 오래돼 실제보다 작을 수 있음) · 조회수 = 사이트 값(tt_reread 가 있으면 다시 읽은 값 우선) · 읽은 시각 rd 를 줄에 같이 · 올린 날 없으면 속도 없음(vp 없음)."""
    D = []   # 바깥 순위 두 곳(둘 다 '누적 조회수 · 받은 시각이 오래돼 실제보다 작을 수 있음' · 자료형식_data_market.md · 12/14): [(출처, 읽은 날, 항목…)]
    for src in ("vosscore", "buzzlytics"):
        try:
            fs = sorted(MARKET.glob(f"{src}_tiktok_weekly_*.json"))
            if fs:
                j = json.loads(fs[-1].read_text(encoding="utf-8"))
                D.append((src, str(j.get("fetched_at") or "")[:10], (j.get("items") or [])[:NOW_N]))
        except Exception:
            continue
    if not D:
        return items
    have = {str(r[0]) for r in conn.execute("SELECT external_id FROM items WHERE platform='tiktok' AND kind='video'")}
    have |= {re.search(r"/video/(\d+)", str(r.get("u") or "")).group(1) for r in items if re.search(r"/video/(\d+)", str(r.get("u") or ""))}
    rr, rd_at = {}, None
    try:
        rfs = sorted(MARKET.glob("tt_reread_*.json"))
        if rfs:
            j = json.loads(rfs[-1].read_text(encoding="utf-8")); rd_at = j.get("read_at")
            for k, v in (j.get("items") or {}).items():
                mm_ = re.search(r"/video/(\d+)", str((v or {}).get("url") or ""))
                i = mm_.group(1) if mm_ else str(k)
                if i.isdigit() and isinstance((v or {}).get("views"), (int, float)):
                    rr[i] = v["views"]
    except Exception:
        rr = {}
    U = {}
    for src, at, L in D:   # 두 출처 합집합 · 같은 id 는 조회수 큰 쪽(출처 · 읽은 날도 그쪽)
        for x in L:
            i = str(x.get("id") or "")
            u = x.get("url")
            if not i.isdigit() or i in have or not isinstance(u, str) or not u.startswith("https://www.tiktok.com/@") or not isinstance(x.get("views"), (int, float)):
                continue
            if i not in U or x["views"] > U[i][0]["views"]:
                U[i] = (x, src, at)
    out = []
    for i, (x, src, at) in sorted(U.items(), key=lambda kv: -kv[1][0]["views"])[:TT_OUT_MAX]:
        v, rd = x["views"], at
        if i in rr:
            v, rd = rr[i], str(rd_at or at)[:10]
        out.append({"t": str(x.get("title") or "")[:200], "u": x["url"], "s": x.get("account"), "n": v, "nl": "조회수", "img": None, "cv": None, "new": False, "ch": None,
                    "r": None, "p": str(x.get("posted") or "")[:10] or None, "via": src, "rd": rd or None, "vp": None, "dr": True if i in rr else None})   # dr = 계정 추적이 직접 읽은 값(12/14)
    return items + out


VC_FILE = db.ROOT / "data" / "view_coverage.json"
_VC_ID = {"youtube": re.compile(r"(?:[?&]v=|/shorts/|youtu\.be/)([\w-]{11})"), "tiktok": re.compile(r"/video/(\d{8,25})"), "instagram": re.compile(r"/(?:reels?|p)/([\w-]{5,})")}


def _view_coverage(PB):
    """화면이 담은 몫 in_view(12/14 총괄 승인 · 비용 0 · 빌드만): 바깥 순위(vosscore · buzzlytics 주간 위 20 합집합)에 있는 영상 중 이번 빌드의 화면 자료(플랫폼 묶음 · 브리프)에 들어 있는 비율.
    data/view_coverage.json {at, platforms:{p:{outside_top, in_view, ratio, missing:[id ≤5]}}, stale_pct, fill_pct} — 공개 사본 아님 · 건강 검진 · recall.py 가 읽어요. 실패해도 빌드는 그대로."""
    try:
        txt = json.dumps([PB, _brief()], ensure_ascii=False)
        V = {p: set(rx.findall(txt)) for p, rx in _VC_ID.items()}
        plats = {}
        for p, srcs in (("youtube", ("vosscore", "buzzlytics")), ("tiktok", ("vosscore", "buzzlytics")), ("instagram", ("vosscore", "buzzlytics"))):
            U = {}
            for src in srcs:
                fs = sorted(MARKET.glob(f"{src}_{p}_weekly_*.json"))
                if not fs:
                    continue
                for x in (json.loads(fs[-1].read_text(encoding="utf-8")).get("items") or [])[:20]:
                    i = str(x.get("id") or "")
                    if i and isinstance(x.get("views"), (int, float)):
                        U[i] = max(U.get(i, 0), x["views"])
            top = sorted(U, key=lambda i: -U[i])[:20]
            if top:
                miss = [i for i in top if i not in V[p]]
                plats[p] = {"outside_top": len(top), "in_view": len(top) - len(miss), "ratio": round((len(top) - len(miss)) / len(top), 3), "missing": miss[:5]}
                # 목록 기준(12/14 총괄 승인): '지금 뜨는 것'(now) · '이번 달/주'(month · months) 화면 자료만으로 따로 세요 — 한쪽이 비어도 전체 숫자에 가려지지 않게
                lists = {}
                for nm, part in (("now", (PB.get(p) or {}).get("now")), ("month", [(PB.get(p) or {}).get("month"), (PB.get(p) or {}).get("months")] if (PB.get(p) or {}).get("month") else None)):
                    if part is None:   # YouTube 월 목록은 월별 사이트(monthly/) 몫이라 이 묶음에 없음 → 세지 않음
                        continue
                    vv = set(_VC_ID[p].findall(json.dumps(part, ensure_ascii=False)))
                    ms = [i for i in top if i not in vv]
                    lists[nm] = {"in_view": len(top) - len(ms), "ratio": round((len(top) - len(ms)) / len(top), 3), "missing": ms[:5]}
                plats[p]["lists"] = lists
                if p == "youtube":   # YouTube now 기준(12/14 총괄): 전세계 주간이 아니라 chartslist 나라별 위 20 vs 화면의 '지금 뜨는 것'(나라별 쇼츠 · 인기 차트) — 전세계 목록은 월별 사이트 몫
                    # 그 나라 쇼츠 목록 = DB 의 나라별 최신 위 20(collect.py miss_rate 규칙과 같게 · 화면 '지금 뜨는 것'은 나라를 섞은 한 줄이라 견주지 않음)
                    byc, tot, inv, bel, msg, old7 = {}, 0, 0, 0, [], 0
                    _c = sqlite3.connect(str(db.ROOT / "data" / "trends.db"))
                    try:
                        for cc in ("us", "kr", "jp", "br", "gb"):
                            cf = sorted(MARKET.glob(f"chartslist_youtube_shorts_{cc}_*.json"))
                            if not cf:
                                continue
                            items = (json.loads(cf[-1].read_text(encoding="utf-8")).get("items") or [])[:20]
                            mx = _c.execute("SELECT MAX(date) FROM items WHERE platform='youtube' AND kind='shorts' AND region=?", (cc.upper(),)).fetchone()[0]
                            have = {r[0] for r in _c.execute("SELECT external_id FROM items WHERE platform='youtube' AND kind='shorts' AND region=? AND date=?", (cc.upper(), mx))} if mx else set()
                            reasons = {}
                            cut = _c.execute("SELECT MIN(CAST(json_extract(extra,'$.views') AS INTEGER)) FROM items WHERE platform='youtube' AND kind='shorts' AND region=? AND date=?", (cc.upper(), mx)).fetchone()[0] if mx else None
                            rr = {}
                            try:
                                rr = json.loads((db.ROOT / "data" / "yt_reread.json").read_text(encoding="utf-8")).get("items") or {}
                            except Exception:
                                pass
                            below = 0
                            for x in items:
                                if x.get("id") and x["id"] not in have:
                                    if cut and (rr.get(x["id"]) or {}).get("views") is not None and rr[x["id"]]["views"] < cut:
                                        below += 1   # 직접 읽은 값이 그 나라 20위 조회수보다 적음 = 놓친 게 아니라 순위 밖
                                        continue
                                    pub = str(x.get("published") or "")[:10]
                                    dur = str(x.get("duration") or "")
                                    m = re.fullmatch(r"(?:(\d+):)?(\d+):(\d+)", dur)
                                    sec = (int(m.group(1) or 0) * 3600 + int(m.group(2)) * 60 + int(m.group(3))) if m else None
                                    why = "길이 4분 이상" if sec is not None and sec > 239 else ("올린 지 7일 넘음" if pub and pub < (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%d") else "다음 수집 때 읽음")
                                    if why == "올린 지 7일 넘음":
                                        old7 += 1   # 지금 뜨는 것은 올린 지 7일 이내 뜻이라 놓침이 아님 → 분모에서 뺌(12/14 총괄)
                                        continue
                                    reasons[x["id"]] = why
                            ids = [x["id"] for x in items if x.get("id")]
                            ex7 = sum(1 for x in items if x.get("id") and x["id"] not in have and str(x.get("published") or "")[:10] and str(x.get("published"))[:10] < (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%d") and x["id"] not in reasons and not (cut and (rr.get(x["id"]) or {}).get("views") is not None and rr[x["id"]]["views"] < cut))
                            ids = [i for i in ids]
                            byc[cc.upper()] = {"outside_top": len(ids) - ex7, "excluded_old7": ex7, "in_view": len(ids) - ex7 - len(reasons) - below, "below_cut": below, "missing_why": dict(list(reasons.items())[:5])}
                            tot += len(ids) - ex7; inv += len(ids) - ex7 - len(reasons) - below; bel += below; msg += [f"{i}:{w}" for i, w in list(reasons.items())[:2]]
                    finally:
                        _c.close()
                    if tot:
                        lists["now"] = {"in_view": inv, "below_cut": bel, "ratio_strict": round(inv / tot, 3), "outside_top": tot, "excluded_old7": old7, "ratio": round((inv + bel) / tot, 3), "missing": msg[:5], "by_country": byc, "rule": "chartslist 나라별 위 20 vs DB 그 나라 쇼츠 목록(최신 날) · missing 은 id:이유(길이 · 7일 넘음 · 다음 수집 때 읽음)"}
        # 값 신뢰 등급(12/14 총괄): 바깥 순위에서 합친 줄을 직접 읽음 / 사이트 값 / 읽은 지 24시간↑ 로 나눠 셈(화면 점은 디자인 확인 뒤)
        day_ago = (datetime.now(timezone.utc) - timedelta(hours=24)).strftime("%Y-%m-%d")
        for p in ("tiktok", "instagram"):
            its = ((PB.get(p) or {}).get("now", {}).get("video", {}) or {}).get("items") or []
            via = [x for x in its if x.get("via") and x.get("rd")]
            if p in plats and via:
                plats[p]["grades"] = {"rows": len(via), "direct": sum(1 for x in via if x.get("dr")), "site": sum(1 for x in via if not x.get("dr")),
                                      "older_24h": sum(1 for x in via if x["rd"] < day_ago)}
        # 읽은 지 24시간 넘은 값 비율(바깥 순위 합친 TikTok 줄 rd 기준 · 없으면 null) · 카드 채움률은 thumbs.py 가 맡아 여기선 안 셈
        tt = (PB.get("tiktok") or {}).get("now", {}).get("video", {}).get("items") or []
        rds = [x["rd"] for x in tt if x.get("rd")]
        old = sum(1 for r in rds if r < (datetime.now(timezone.utc) - timedelta(hours=24)).strftime("%Y-%m-%d"))
        VC_FILE.write_text(json.dumps({"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "platforms": plats,
                                       "stale_pct": round(100 * old / len(rds), 1) if rds else None}, ensure_ascii=False) + "\n", encoding="utf-8")
    except Exception as e:
        print(f"  view_coverage 건너뜀: {str(e)[:80]}")


def _ig_outside():
    """Instagram '지금 뜨는 것'에 영상 줄이 없어서(해시태그 · 주제뿐) 바깥 순위(vosscore · buzzlytics IG 주간 위 20 합집합 · 상한 30)를 합쳐 보여요(12/14 총괄 승인 · Apify 0).
    조회수 = 사이트 값(누적 · 받은 시각이 오래돼 실제보다 작을 수 있음) · 읽은 날 rd 를 줄에 · 같은 영상은 큰 값 하나 · 올린 날 없으면 속도 없음(vp 없음).
    계정 추적이 직접 읽은 IG 값은 이 저장소에 없어서(맥 로컬) 아직 못 씀 → 사이트 값만."""
    U = {}
    for src in ("vosscore", "buzzlytics"):
        try:
            fs = sorted(MARKET.glob(f"{src}_instagram_weekly_*.json"))
            if not fs:
                continue
            j = json.loads(fs[-1].read_text(encoding="utf-8"))
        except Exception:
            continue
        at = str(j.get("fetched_at") or "")[:10]
        for x in (j.get("items") or [])[:NOW_N]:
            i, u = str(x.get("id") or ""), x.get("url")
            if not i or not isinstance(u, str) or not u.startswith("https://www.instagram.com/") or not isinstance(x.get("views"), (int, float)):
                continue
            if i not in U or x["views"] > U[i][0]["views"]:
                U[i] = (x, src, at)
    if not U:
        return None
    rr = {}   # 계정 추적이 Graph 로 직접 다시 읽은 값(ig_reread_날짜.json · 12/16~ · 키 = shortcode · views 숫자인 줄만 · 읽은 날은 줄 read_at) — TikTok tt_reread 와 같은 방식
    try:
        rfs = sorted(MARKET.glob("ig_reread_*.json"))
        if rfs:
            j = json.loads(rfs[-1].read_text(encoding="utf-8"))
            for k, v in (j.get("items") or {}).items():
                if isinstance(v, dict) and isinstance(v.get("views"), (int, float)) and not isinstance(v.get("views"), bool):
                    rr[str(k)] = (v["views"], str(v.get("read_at") or j.get("read_at") or "")[:10] or None)
    except Exception:
        rr = {}
    rows = []
    for i, (x, src, at) in sorted(U.items(), key=lambda kv: -kv[1][0]["views"])[:MONTH_N]:
        vv, rdd = (rr[i][0], rr[i][1] or at) if i in rr else (x["views"], at)
        rows.append({"t": str(x.get("title") or "")[:200] or "(글 없음)", "u": x["url"], "s": x.get("account"), "n": vv, "nl": "조회수", "img": None, "cv": None, "new": False, "ch": None,
                     "r": None, "p": str(x.get("posted") or "")[:10] or None, "via": src, "rd": rdd or None, "vp": None, "dr": True if i in rr else None})   # dr = 직접 읽은 값(12/16~)
    return {"date": max(v[2] for v in U.values()) or None, "items": rows}


def _is_ad(v, platform):
    """`ad_suspect: true` 인 줄을 뺄지. 우리 팀은 안 빼고, 좋아요 YouTube 0 · Instagram 3 이하는 숨김(모름)이라 안 빼요(12/16 · keyword_rank/ad_filter.py 와 같음)."""
    if v.get("ad_suspect") is not True or v.get("own"):
        return False
    l = v.get("likes")
    hidden = isinstance(l, (int, float)) and (l == 0 if platform == "youtube" else l <= 3 if platform == "instagram" else False)
    return not hidden


def _market_month(platform, path=None):
    files = [path] if path else sorted(MARKET.glob(f"month_{platform}_*.json"))
    if not files:
        return None
    try:
        d = json.loads(files[-1].read_text(encoding="utf-8"))
    except Exception:
        return None
    vids = sorted((v for v in (d.get("videos") or {}).values() if not _is_ad(v, platform)), key=lambda v: -(v.get("views") or 0))
    keep = ("url", "account", "title", "views", "likes", "posted", "first_seen", "sources", "own", "field", "taste", "stars", "vph", "vph_avg", "age_x")
    return {"month": d.get("month"), "updated": d.get("updated"),
            "items": [dict({k: v.get(k) for k in keep}, title=str(v.get("title") or "")[:200]) for v in vids if str(v.get("url", "")).startswith("https://")]}


def _ipvol(v):
    """이주의 IP 볼륨(키워드 volume 칸): 숫자만 · basis 는 lpi|sample 만 · 숫자가 없으면 None(화면이 칸을 숨김)."""
    if not isinstance(v, dict) or v.get("basis") not in ("lpi", "sample"):
        return None
    ok = lambda k: v.get(k) if isinstance(v.get(k), (int, float)) and not isinstance(v.get(k), bool) and v.get(k) >= 0 else None
    n, w = ok("videos_7d"), ok("views_7d")
    if n is None and w is None:
        return None
    return {"n": n, "v": w, "pn": ok("prev_videos_7d"), "pv": ok("prev_views_7d"), "b": v["basis"], "vm": ok("views_missing")}


def _iptr(t):
    """이주의 IP 관심도(위키백과 조회수 · 키워드 traffic 칸): ratio 가 있을 때만."""
    if not isinstance(t, dict) or not isinstance(t.get("ratio"), (int, float)) or isinstance(t.get("ratio"), bool):
        return None
    ser = [x for x in (t.get("series7") if isinstance(t.get("series7"), list) else []) if isinstance(x, (int, float)) and not isinstance(x, bool) and x >= 0][:14]
    pn = t.get("players_now")
    return {"r": round(float(t["ratio"]), 2), "l": ser, "pn": pn if isinstance(pn, (int, float)) and not isinstance(pn, bool) else None, "pg": str(t.get("players_game") or "")[:40] or None}


def _brief():
    """🏠 주간 브리프 5칸 카드(디자인 11장 · 2026-12-08): 키워드 세션이 올린 공개용 사본 data/market/brief_YYYY-MM-DD.json(①~④ · 우리 팀 카드 없음).
    https 썸네일만 · 칸마다 플랫폼 줄 · 줄마다 위 3."""
    files = sorted(MARKET.glob("brief_*.json"))
    if not files:
        return None
    try:
        d = json.loads(files[-1].read_text(encoding="utf-8"))
    except Exception:
        return None
    https = lambda u: u if isinstance(u, str) and u.startswith("https://") else None

    def local(p, rep=False):  # thumb_local: 공개 사본 안 상대 경로(brief_thumbs/… 또는 data/market/brief_thumbs/… · covers/…) · 파일이 있을 때만 · 빌드가 같은 자리로 복사
        if isinstance(p, str) and not p.startswith("data/market/"):
            p = "data/market/" + p.lstrip("/")  # 공개 json 은 data/market 기준(brief_thumbs/… · covers/…) · 둘 다 받아요
        if not isinstance(p, str) or ".." in p or not re.fullmatch(r"data/market/(brief_thumbs|covers%s)/[\w./\-]+\.(jpg|jpeg|png|webp)" % ("|thumbs" if rep else ""), p):
            return None
        return p if (db.ROOT / p).is_file() else None
    secs = []
    for S in d.get("sections") or []:
        rows = []
        for P in (S.get("platforms") or []) if isinstance(S, dict) else []:
            items = [{"t": x.get("title"), "o": x.get("title_orig"), "u": https(x.get("url")), "p": str(x.get("published") or x.get("posted") or "")[:10] or None, "first": str(d.get("generated") or "")[:10] or None, "img": https(x.get("thumb")), "il": local(x.get("thumb_local")),
                      "n": x.get("metric"), "nl": x.get("metric_label"), "why": x.get("why"), "taste": x.get("taste"),
                      # IP 카드 표본 설명(12/14 사용자 지시 · 키워드 세션 sample_total · share · ext_*): 있을 때만 화면이 작은 회색 한 줄로 보여요
                      "dl": x.get("delta") if S.get("key") == "ip" and x.get("delta_comparable") is True and isinstance(x.get("delta"), (int, float)) and not isinstance(x.get("delta"), bool) else None,   # 이주의 IP: 건수 순 · 지난주 대비 보조(12/14 사용자 결정)
                      "nw": True if S.get("key") == "ip" and x.get("new") is True and x.get("delta_comparable") is True else None,   # 표본 총수 차이 20% 이내(delta_comparable)일 때만 지난주 대비 표시
                      "ex": ({k: x.get(k) for k in ("ext_videos_7d", "ext_views_7d", "share", "sample_total", "coverage", "ext_source") if isinstance(x.get(k), (int, float, str)) and not isinstance(x.get(k), bool) and x.get(k) != ""} or None) if S.get("key") == "ip" else None,
                      "h": _cnh(https(x.get("url"))) if P.get("platform") == "china" else None,
                      "vol": _ipvol(x.get("volume")) if S.get("key") == "ip" else None, "tr": _iptr(x.get("traffic")) if S.get("key") == "ip" else None,   # 이주의 IP 볼륨 · 관심도(12/21 · 키워드 volume · traffic)
                      # 밈 · 음원 대표 영상(12/8 총괄 · rep:[{url, thumb_local, title, views}] · 그 태그 · 음원을 쓴 실제 영상 1~3개) → 카드를 누르면 미리보기 창
                      "rep": [{"u": https(r.get("url")), "il": local(r.get("thumb_local"), True), "t": str(r.get("title") or "")[:200], "n": r.get("views") if isinstance(r.get("views"), (int, float)) else None}
                              for r in (x.get("rep") if isinstance(x.get("rep"), list) else [])[:3] if isinstance(r, dict) and https(r.get("url"))]}
                     for x in (P.get("items") or [])[:10 if S.get("key") in ("sounds", "ip", "videos") else 3] if isinstance(x, dict) and x.get("title") and not x.get("team")]  # ④ 음원 · ② IP · ① 영상 1~10위(옆으로 넘기기 · 12/8 · 영상 12/21)
            if os.environ.get("MOCK_COPY") == "1" and os.environ.get("ACCESS_PATH", "").startswith("local-test") and P.get("platform") == "tiktok" and S.get("key") in ("memes", "sounds"):
                _mock_rep(items, S.get("key"))  # 로컬 미리보기 전용(배포에선 안 돎)
            if items and P.get("platform") in ("youtube", "tiktok", "instagram", "china"):
                rows.append({"p": P["platform"], "items": items})
        if rows:
            secs.append({"key": S.get("key"), "title": S.get("title"), "crit": S.get("crit") or S.get("period"), "rows": rows})
    return {"week": d.get("week"), "generated": d.get("generated"), "sections": secs} if secs else None


def _mock_rep(items, key):
    """로컬 미리보기 전용: 첫 카드엔 대표 영상 3개(trends.db TikTok 영상 + 브리프 그림), 둘째 카드엔 1개, 셋째는 없음(rep 없을 때 창 확인)."""
    conn = db.connect(readonly=True)
    try:
        vids = [(r[0], r[1]) for r in conn.execute("SELECT url, title FROM items WHERE platform='tiktok' AND kind='video' AND url LIKE 'https://www.tiktok.com/@%/video/%' ORDER BY date DESC, rank LIMIT 4")]
    finally:
        conn.close()
    pics = sorted((MARKET / "brief_thumbs").glob("*/*.jpg"))[:4]
    for n, x in zip((3, 1), items):
        x["rep"] = [{"u": u, "il": f"data/market/{pics[i].relative_to(MARKET)}" if i < len(pics) and i != 1 else None, "t": t or "(예시 영상)", "n": 1234567 - i * 100000}
                    for i, (u, t) in enumerate(vids[:n])]
        if key == "memes" and n == 3:
            x["il"], x["img"] = None, None  # 그림 없는 카드(ph) → rep 그림으로 채워지는지 확인


def _xtrial():
    """🏠 'X에서 먼저 뜬 것'(2주 시험 · 12/10~12/21 · 사용자 승인 12/8 · 형식 market_ext/x_읽는법.md 3절).
    가장 최근 data/market/x_YYYY-MM-DD.json 에서 fit 상 → 중 · 좋아요 많은 순 최대 8개. 새 탭 없이 🏠 브리프 아래 한 줄.
    heat = IP · 밈 이름(소문자 · # 뺌) → 가장 큰 ♥ (위 브리프 같은 이름 카드에 'X에서도 화제' 표시용 · 모든 fit)."""
    files = sorted(MARKET.glob("x_[0-9][0-9][0-9][0-9]-*.json"))
    if not files:
        return None
    for f in reversed(files):  # 막힌 날 파일(items 없음 · 깨짐)은 건너뛰고 앞 회차 유지(12/17)
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if isinstance(d, dict) and d.get("items"):
            break
    else:
        return None
    xurl = lambda u: u.split("?")[0] if isinstance(u, str) and re.fullmatch(r"https://(x|twitter)\.com/\w{1,30}/status/\d{5,25}", u.split("?")[0]) else None
    pbs = lambda u: u if isinstance(u, str) and u.startswith("https://pbs.twimg.com/") else None

    def local(p):  # cover_local: data/market 기준 상대 경로 · 파일이 있을 때만(빌드가 같은 자리로 복사)
        if not isinstance(p, str):
            return None
        p = p if p.startswith("data/market/") else "data/market/" + p.lstrip("/")
        return p if ".." not in p and re.fullmatch(r"data/market/(covers|thumbs|brief_thumbs|x_covers)/[\w./\-]+\.(jpg|jpeg|png|webp)", p) and (db.ROOT / p).is_file() else None
    n = lambda v: v if isinstance(v, (int, float)) and v >= 0 else None
    items, heat = [], {}
    for x in d.get("items") or []:
        if not isinstance(x, dict) or not (u := xurl(x.get("url"))):
            continue
        ip = str(x.get("ip") or "").strip()
        if ip and n(x.get("likes")) is not None:
            k = ip.lower().lstrip("#").replace(" ", "")
            heat[k] = max(heat.get(k, 0), x["likes"])
        if x.get("fit") in ("상", "중"):
            items.append({"u": u, "t": str(x.get("text_ko") or "")[:120], "h": re.sub(r"[^\w]", "", str(x.get("handle") or ""))[:30],
                          "lk": n(x.get("likes")), "v": n(x.get("views")), "d": str(x.get("posted") or "")[:10], "why": str(x.get("why") or "")[:120],
                          "ip": ip[:40], "fit": x["fit"], "il": local(x.get("cover_local")), "img": pbs(x.get("cover")),
                          "vid": x.get("media") == "video"})
    items.sort(key=lambda x: (x["fit"] != "상", -(x["lk"] or 0)))
    return {"date": d.get("date"), "items": items[:8], "heat": heat} if items or heat else None


def _meme_rising():
    """🏠 · TikTok ② '새로 퍼지는 밈'(12/16 사용자 승인 · 키워드 세션 data/market/meme_rising.json):
    [{term, variants, tier rising|new, meaning, first_seen, accounts_7d, videos_7d, examples:[{platform,url,title,views,thumb}]}] ({"items":[…]} 도 받음).
    화면용 · rising 먼저(파일 순서 유지) · 대표 영상 3개 · 그림은 https 또는 data/market 안 파일 · 없거나 비면 None(칸 숨김)."""
    try:
        d = json.loads((MARKET / "meme_rising.json").read_text(encoding="utf-8"))
    except Exception:
        return None
    L = d.get("items") if isinstance(d, dict) else d
    if not isinstance(L, list):
        return None
    txt = lambda v, k: v.strip()[:k] if isinstance(v, str) else ""
    num = lambda v: round(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0 else None

    def pic(e):
        for p in (e.get("thumb_local"), e.get("thumb")):
            if not isinstance(p, str) or not p:
                continue
            if p.startswith("https://"):
                return p
            q = p if p.startswith("data/market/") else "data/market/" + p.lstrip("/")
            if ".." not in q and re.fullmatch(r"data/market/(covers|thumbs|brief_thumbs|meme_thumbs)/[\w./\-]+\.(jpg|jpeg|png|webp)", q) and (db.ROOT / q).is_file():
                return "../" + q
        return ""
    out = []
    for x in L:
        if not isinstance(x, dict) or not txt(x.get("term"), 80):
            continue
        if "확실하지 않" in txt(x.get("meaning"), 240):
            continue   # 뜻을 모르는 말은 카드를 숨김(12/21 공신력 · 다른 칸의 숨김 규칙과 같게)
        evd = x.get("evidence") if isinstance(x.get("evidence"), dict) else {}
        a7, v7 = num(evd.get("accounts_7d", x.get("accounts_7d"))), num(evd.get("videos_7d", x.get("videos_7d")))
        ex = [{"u": e["url"], "t": txt(e.get("title"), 200), "n": num(e.get("views")), "img": pic(e)}
              for e in (x.get("examples") if isinstance(x.get("examples"), list) else [])
              if isinstance(e, dict) and isinstance(e.get("url"), str) and e["url"].startswith("https://")][:3]
        out.append({"t": txt(x.get("term"), 80), "tier": x.get("tier") if x.get("tier") in ("new", "back") else "rising", "m": txt(x.get("meaning"), 240),
                    "v": [txt(v, 60) for v in (x.get("variants") if isinstance(x.get("variants"), list) else []) if txt(v, 60)][:6],
                    "first": txt(x.get("first_seen"), 10), "ac": a7, "v7": v7, "vn": num(x.get("videos")), "ex": ex,
                    "conf": x.get("confidence") if x.get("confidence") in ("high", "medium", "low") else "",
                    "tt": txt(x.get("team_try"), 160), "uf": True if evd.get("user_flagged") is True else None})
    out.sort(key=lambda x: (x["tier"] != "rising", x["conf"] == "low" and not x["uf"]))   # 지켜보는 중(low)은 맨 뒤
    return out[:60] if (out or L == []) else None   # 파일이 있고 새 기준으로 0개면 [] → 화면이 '근거 있는 새 밈 없음' 한 줄(12/21)


def _cn_who():
    """🏠 학습 칸 '채널 이름 알아보기'(12/8 총괄 · 사용자 지시): 빌리 · 도우인 회차 파일에서 UID · user 주소 → 이름.
    키 = "b:<UID>"(author_uid · spaces[].uid · space.bilibili.com/<UID>) · "d:<user id>"(author_url · creators[].url · douyin.com/user/<id>).
    공개 순위에서 읽은 것만 · 빌리 · 도우인 서버는 부르지 않아요(API 금지 규칙)."""
    who = {}
    bu = re.compile(r"https?://(?:space\.bilibili\.com/(?:[a-z]{2}(?:-[a-z]{2,4})?/)?|m\.bilibili\.com/space/)(\d{1,20})", re.I)
    du = re.compile(r"https?://(?:www\.)?douyin\.com/user/([\w-]{6,120})")
    nm = lambda v: str(v).strip()[:60] if isinstance(v, str) and v.strip() else None

    def walk(o):
        if isinstance(o, list):
            for v in o:
                walk(v)
            return
        if not isinstance(o, dict):
            return
        a = nm(o.get("author"))
        if a and o.get("author_uid") and re.fullmatch(r"\d{1,20}", str(o["author_uid"])):
            who["b:" + str(o["author_uid"])] = a
        if a and isinstance(o.get("author_url"), str) and (m := du.match(o["author_url"])):
            who["d:" + m.group(1)] = a
        n = nm(o.get("name"))
        if n:
            if o.get("uid") and re.fullmatch(r"\d{1,20}", str(o["uid"])):
                who["b:" + str(o["uid"])] = n
            u = o.get("url")
            if isinstance(u, str):
                if (m := bu.match(u)):
                    who["b:" + m.group(1)] = n
                elif (m := du.match(u)):
                    who["d:" + m.group(1)] = n
        for v in o.values():
            if isinstance(v, (list, dict)):
                walk(v)
    for src in ("bilibili", "douyin"):
        for f in sorted(MARKET.glob(f"{src}_*.json"))[-62:]:
            try:
                walk(json.loads(f.read_text(encoding="utf-8")))
            except Exception:
                pass
    return who


def _spytrend():
    files = sorted(MARKET.glob("spytrend_*.json"))
    if not files:
        return None
    try:
        d = json.loads(files[-1].read_text(encoding="utf-8"))
    except Exception:
        return None
    return {"at": d.get("collected_at"), "reels": ((d.get("reels") or {}).get("items") or [])[:12],
            "hashtags": ((d.get("hashtags") or {}).get("items") or [])[:15], "hashtag_country": (d.get("hashtags") or {}).get("country")}


BILI_NAME = {"all": "全站 전체", "douga": "动画 애니", "game": "游戏 게임", "guochuang": "国创 중국산 애니", "weekly": "每周必看 이번 주 추천"}


# 줄 숫자: 재생(plays · views) → 热度(heat · 도우인 热点榜 화제어) → 이름 없는 숫자(count · 视频总榜 · '재생'이라 쓰지 않음)
def _cn_num(x):
    for k in ("plays", "views", "heat", "count"):
        if x.get(k) is not None:
            return x.get(k)
    return None


def _cn_label(x):
    return "재생" if x.get("plays") is not None or x.get("views") is not None else "热度" if x.get("heat") is not None else ""


def _dd(x):
    """도우인 hot · hot_videos 는 {page, items:[…]} 모양이거나(12/8) 그냥 목록(12/14)일 수 있어요 → 늘 {page, items} 로."""
    if isinstance(x, dict):
        return x
    return {"items": x} if isinstance(x, list) else {}


def _items(x):
    return [i for i in (_dd(x).get("items") or []) if isinstance(i, dict)]


def _dy_id(u):
    m = re.search(r"/video/(\d+)", str(u or ""))
    return m.group(1) if m else None


def _dy_plays(d):
    """도우인 재생 수(2026-12-08 · 총괄 검토 market_ext/도우인_조회수_검토.md): tophub 목록의 plays(N次播放) 만 진짜 재생 수.
    영상 번호(/video/<id>) → 재생 수. 视频总榜(videos_all) 의 이름 없는 count 는 쓰지 않아요."""
    out = {}
    for L in d.get("lists") or []:
        for x in (L.get("items") or []) if isinstance(L, dict) else []:
            if isinstance(x, dict) and isinstance(x.get("plays"), (int, float)) and _dy_id(x.get("url")):
                out[_dy_id(x["url"])] = max(out.get(_dy_id(x["url"]), 0), x["plays"])
    return out


def _cn_posted(v, dt):
    """올린 날 → 'YYYY-MM-DD'. '2026-12-07 11:07' · '11月23日' · '3天前' · '5小时前' 를 읽음(읽은 날 dt 기준) · 모르면 None"""
    if not v or not isinstance(v, str):
        return None
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", v)
    if m:
        return m.group(0)
    import datetime as _dt
    base = _dt.date.fromisoformat(dt[:10])
    m = re.match(r"(?:(\d{4})年)?(\d{1,2})月(\d{1,2})日", v)
    if m:
        y = int(m.group(1) or base.year)
        if not m.group(1) and int(m.group(2)) > base.month:
            y -= 1
        return f"{y}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    m = re.match(r"(\d+)\s*(天|小时|分钟)前", v)
    if m:
        return (base - _dt.timedelta(days=int(m.group(1)) if m.group(2) == "天" else 0)).isoformat()
    if v.startswith("昨天"):
        return (base - _dt.timedelta(days=1)).isoformat()
    return None


def _cnfmt(n):
    return f"{n / 1e8:.1f}억" if n >= 1e8 else f"{n / 1e4:.1f}만" if n >= 1e4 else f"{n:,}"


def _cn_months():
    return sorted({f.stem.split("_")[-1][:7] for src in ("bilibili", "douyin") for f in MARKET.glob(f"{src}_*.json")}, reverse=True)


def _cn_files(src, month=None):
    """회차 파일(매일 9시(놓치면 13시) 쌓임 · 도우인 원본은 월 · 목) 중 그 달(기본: 가장 새 파일이 든 달)의 것들 → [(날짜, 자료)]"""
    out = []
    for f in sorted(MARKET.glob(f"{src}_*.json")):
        try:
            out.append((f.stem.split("_")[-1], json.loads(f.read_text(encoding="utf-8"))))
        except Exception:
            pass
    if not out:
        return []
    mo = month or out[-1][0][:7]
    return [(dt, d) for dt, d in out if dt[:7] == mo]


def _cn_field(f):
    return bool(f) and f is not False


# ◆ AI 설명 쪽(2026-12-08 · 총괄 · 사용자 요청): 빌리·도우인 영상 줄을 누르면 원본 대신 우리 사이트 china/?v=<해시> 를 새 탭에.
# 해시 = sha1(원본 https 주소의 ? 앞) 앞 16자(키워드 세션 china_explain.json 의 키 · covers/<키>.jpg|.webp 와 같은 규칙) · 원본 주소는 쿼리에 안 넣어요.
CN_VIDEO = re.compile(r"https://(www\.|m\.)?(bilibili\.com/(video|bangumi)/|douyin\.com/(video|hot)/)")  # hot = 도우인 热榜 화제(12/8 · 설명 kind topic)


def _thumbs():
    """목록 줄 썸네일 색인(2026-12-08 · 총괄 · 사용자 지시): 키워드 세션 data/market/thumbs_index.json
    {items:{<줄 url 또는 name:<플랫폼>:<이름>>:{img}}} → {키: 그림} · 그림 = https(i.ytimg 등) 또는 data/market 기준 thumbs/ · covers/ 상대 경로(파일이 있을 때만)."""
    try:
        I = json.loads((MARKET / "thumbs_index.json").read_text(encoding="utf-8")).get("items") or {}
    except Exception:
        return {}
    out = {}
    for k, v in I.items():
        im = v.get("img") if isinstance(v, dict) else None
        if not isinstance(k, str) or not isinstance(im, str):
            continue
        if im.startswith("https://"):
            out[k] = im
        elif ".." not in im and re.fullmatch(r"(thumbs|covers)/[\w.\-]+\.(jpg|jpeg|png|webp)", im) and (MARKET / im).is_file():
            out[k] = im
    # 빌리 · 도우인 줄 표지(12/8 · 디자인 제안): 키워드 세션 covers/<키>.jpg|.webp(키 = sha1(주소 ? 앞) 16자 · 미리보기 키와 같음)가 있으면
    #   'cover:<키>' 로 알려 줘서 화면이 그 줄 그림으로 먼저 씀(파일이 없으면 지금처럼 사본 표지 · 로고 칸)
    cd = MARKET / "covers"
    if cd.is_dir():
        for f in sorted(cd.iterdir()):  # 같은 키에 .jpg · .webp 가 다 있으면 뒤의 .webp
            if f.is_file() and re.fullmatch(r"[0-9a-f]{16}\.(jpg|webp)", f.name):
                out[f"cover:{f.stem}"] = f"covers/{f.name}"
    return out


def _cnh(u):
    import hashlib
    return hashlib.sha1(u.split("?")[0].encode("utf-8")).hexdigest()[:16] if isinstance(u, str) and CN_VIDEO.match(u) else None


def _vkey(u):
    """미리보기 창 키 주소(화면 cvKeyUrl 과 같음): YouTube watch 는 v= 를 남기고, 그 밖은 ? 앞."""
    m = re.match(r"https://(?:www\.|m\.)?youtube\.com/watch\?(?:.*&)?v=([\w-]{11})", u or "") or re.match(r"https://youtu\.be/([\w-]{11})", u or "")
    return f"https://www.youtube.com/watch?v={m.group(1)}" if m else str(u or "").split("?")[0]


def _vplat(u):
    if not isinstance(u, str):
        return None
    for k, p in (("youtube.com", "youtube"), ("youtu.be", "youtube"), ("tiktok.com", "tiktok"), ("instagram.com", "instagram"), ("bilibili.com", "bilibili"), ("douyin.com", "douyin")):
        if k in u:
            return p
    return None


def _cn_explain():
    """설명 쪽 자료(data/cnx.enc): 이번 달 + 지난달 빌리 · 도우인 영상 줄 + 키워드 세션 china_explain.json(있으면).
    {h: {s(bilibili|douyin), t, tk, a, n, nl, p, c(표지 · data/market/covers/…), u, x(설명)}} · 팀 자료 없음(공개 순위만)."""
    https = lambda u: u if isinstance(u, str) and u.startswith("https://") else None
    try:
        E = json.loads((MARKET / "china_explain.json").read_text(encoding="utf-8"))
    except Exception:
        E = {}
    EI = E.get("items") if isinstance(E.get("items"), dict) else {k: v for k, v in E.items() if isinstance(v, dict) and re.fullmatch(r"[0-9a-f]{8,40}", k)}
    EI = {k[:16]: v for k, v in EI.items()}

    def cover(p):
        if not isinstance(p, str):
            return None
        p = p if p.startswith("data/market/") else "data/market/" + p.lstrip("/")
        return p if ".." not in p and re.fullmatch(r"data/market/(covers|brief_thumbs)/[\w./\-]+\.(jpg|jpeg|png|webp)", p) and (db.ROOT / p).is_file() else None

    out = {}
    files = []
    for src in ("bilibili", "douyin"):
        allf = sorted(MARKET.glob(f"{src}_*.json"))[-62:]
        for f in allf:
            try:
                files.append((src, f.stem.split("_")[-1], json.loads(f.read_text(encoding="utf-8"))))
            except Exception:
                pass

    def put(src, dt, x, n=None, nl=None):
        if not isinstance(x, dict):
            return
        u = https(x.get("url"))
        h = _cnh(u)
        if not h:
            return
        e = out.setdefault(h, {"s": src, "u": u})
        if "douyin.com/hot/" in u:
            e["k"] = "topic"   # 热榜 화제 · 미리보기 창은 영상 대신 풀이
        e["t"] = x.get("title") or e.get("t")
        e["tk"] = x.get("title_ko") or e.get("tk")
        e["a"] = x.get("author") or e.get("a")
        if isinstance(n, (int, float)) and n >= (e.get("n") or 0):
            e["n"], e["nl"] = n, nl
        posted = x.get("published") or x.get("posted")
        if isinstance(posted, str) and posted[:4].isdigit():
            e["p"] = posted[:10]
        e.setdefault("first", dt)
        e["c"] = cover(x.get("cover_local")) or e.get("c")
        for k in ("duration",):
            if x.get(k):
                e["d"] = str(x[k])

    for src, dt, d in files:
        if src == "bilibili":
            for P in (d.get("pages") or {}).values():
                for x in (P.get("items") or []) if isinstance(P, dict) else []:
                    put(src, dt, x, x.get("views") if isinstance(x, dict) else None, "재생")
            for x in d.get("videos") or []:
                put(src, dt, x, x.get("views") if isinstance(x, dict) else None, "재생")
        else:
            plays = _dy_plays(d)
            for x in (d.get("videos") or []) + (_items(d.get("hot_videos"))):
                if isinstance(x, dict):
                    pl = plays.get(_dy_id(x.get("url")))
                    put(src, dt, x, pl if pl is not None else x.get("likes"), "재생" if pl is not None else "좋아요")
            for L in d.get("lists") or []:
                for x in (L.get("items") or []) if isinstance(L, dict) else []:
                    put(src, dt, x, x.get("plays") if isinstance(x, dict) else None, "재생")
            for x in _items(d.get("hot")):
                put(src, dt, x, x.get("heat") if isinstance(x, dict) else None, "热度")
    keep = ("ko_title", "ko_desc", "what", "why", "context", "genre", "made_at", "summary")  # team_hint(우리 팀에 쓸 점)는 뺌(12/8 사용자 지시)
    for h, v in EI.items():
        x = {k: str(v[k]) for k in keep if v.get(k)}
        if not x:
            continue
        x.update(_explain_basis(v))
        e = out.get(h)
        if e is None:
            u = https(v.get("url"))
            if _cnh(u) != h:
                continue
            e = out[h] = {"s": "douyin" if "douyin.com" in u else "bilibili", "u": u, "t": v.get("title")}
        if v.get("kind") == "topic":
            e["k"] = "topic"
        e["x"] = x
    # 모든 페이지 미리보기(12/8 · 사용자 지시): 키워드 세션의 다른 플랫폼 영상 설명(data/market/*_explain.json · china_explain 과 같은 모양)
    # 키 = sha1(주소 ? 앞)[:16] · 단 YouTube watch 는 https://www.youtube.com/watch?v=<번호> 로 맞춤(화면 cvKeyUrl 과 같음)
    for f in sorted(MARKET.glob("*_explain.json")):
        if f.name == "china_explain.json":
            continue
        try:
            V = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        VI = V.get("items") if isinstance(V, dict) and isinstance(V.get("items"), dict) else {}
        for v in VI.values():
            if not isinstance(v, dict):
                continue
            u = https(v.get("url"))
            plat = _vplat(u)
            x = {k: str(v[k]) for k in keep if v.get(k)}
            if not plat or not x:
                continue
            x.update(_explain_basis(v))
            h = hashlib.sha1(_vkey(u).encode("utf-8")).hexdigest()[:16]
            e = out.setdefault(h, {"s": plat, "u": u, "t": v.get("title")})
            e["x"] = x
            if not e.get("c"):
                e["c"] = cover(v.get("cover_local"))
    for e in out.values():
        if not e.get("first"):
            e.pop("first", None)
    for h, e in out.items():  # 표지: cover_local 이 없어도 키워드 세션의 covers/<키>.jpg|.webp 가 있으면 씀
        e["c"] = e.get("c") or cover(f"covers/{h}.webp") or cover(f"covers/{h}.jpg")
    return {"made": E.get("updated") or E.get("made_at"), "items": out}


def _explain_basis(v):
    """설명 근거 칸(12/16 · 키워드 세션): basis · hook_3s · ai_made.is_ai · top_comments(2~3줄) → 있는 것만. 화면 cnxParts 가 읽음."""
    out = {}
    if v.get("basis") in ("video+comments", "video", "frames+comments", "frames", "title"):
        out["basis"] = v["basis"]
    hk = v.get("hook_3s")
    if isinstance(hk, str) and hk.strip():
        out["hook"] = hk.strip()[:300]
    ai = v.get("ai_made")
    if isinstance(ai, dict) and ai.get("is_ai") is True and v.get("basis") not in ("frames+comments", "frames"):
        out["ai"] = True
        ev = ai.get("evidence")
        if isinstance(ev, str) and ev.strip():
            out["ai_ev"] = " ".join(ev.split())[:140]   # AI 제작 근거 한 줄(12/21 설명란 통일안)
    tc = v.get("top_comments")
    cs = [c.get("text") if isinstance(c, dict) else c for c in (tc if isinstance(tc, list) else [])]
    cs = [" ".join(c.split())[:200] for c in cs if isinstance(c, str) and c.strip()][:3]
    if cs:
        out["tc"] = cs
    return out


def _cn_alltime(src):
    """① '전체 기간(2024~)'(12/8 총괄 · 계획 ops_check/개선제안/전체기간_누적_2026-12-08.md): 키워드 data/market/alltime_<bilibili|douyin>.json
    (bilibili_* 날짜 파일 읽기와 겹치지 않게 이름 앞에 alltime_ · 칸은 자료형식_data_market.md) → 화면용 짧은 줄 {t, tk, u, a, n, p, y, ag, il/img}.
    metric = views(빌리 재생) | likes(도우인 좋아요). 없으면 None(화면 '모으는 중')."""
    f = MARKET / f"alltime_{src}.json"
    if not f.exists() and os.environ.get("MOCK_COPY") == "1" and os.environ.get("ACCESS_PATH", "").startswith("local-test"):  # 로컬 예시(배포엔 없음)
        L = [v for v in (_china_month() or {}).get(src) or [] if v.get("u")]
        return {"updated": "예시", "metric": "views" if src == "bilibili" else "likes", "pct": 40 if src == "bilibili" else None,
                "items": [{"t": "[예시] " + str(v.get("t") or ""), "tk": v.get("tk") or "", "u": v.get("u"), "a": v.get("a") or "", "n": max(1, (v.get("n") or v.get("lk") or 1000)) * (20 - i),
                           "p": f"{2024 + i % 3}-0{1 + i % 9}-15", "y": str(2024 + i % 3), "ag": i % 3 != 2, "il": v.get("c") or ""} for i, v in enumerate(L[:90])]}
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        return None
    https = lambda u: u if isinstance(u, str) and u.startswith("https://") else ""
    metric = d.get("metric") if d.get("metric") in ("views", "likes", "plays") else ("views" if src == "bilibili" else "likes")
    out = []
    for v in (d.get("items") or [])[:1000]:
        if not isinstance(v, dict) or not https(v.get("url") or v.get("u")):
            continue
        n = next((v.get(k) for k in ("n", metric, "views", "likes") if isinstance(v.get(k), (int, float))), None)
        p = str(v.get("posted") or "")[:10]
        out.append({"t": str(v.get("title") or "")[:160], "tk": str(v.get("title_ko") or "")[:120], "u": https(v.get("url") or v.get("u")),
                    "a": str(v.get("author") or "")[:60], "n": n, "p": p, "y": str(v.get("year") or p[:4] or "")[:4], "ag": bool(v.get("anime_game")),
                    "il": _mc_loc(v.get("cover_local")) if v.get("cover_local") else "", "img": "" if v.get("cover_local") else https(v.get("cover"))})
    out.sort(key=lambda x: -(x["n"] or 0))
    pct = d.get("pct")
    return {"updated": str(d.get("updated") or "")[:16], "metric": metric, "pct": pct if isinstance(pct, (int, float)) else None, "items": out}


def _china_month(mo=None):
    """◆ 빌리·도우인 ① 이번 달 TOP(2026-12-08 · 사용자 지시): 이번 달 회차 파일을 합쳐 같은 영상은 하나로.
    빌리빌리 = 재생 수 · 도우인 영상 = 재생 수(tophub plays · 영상 번호로 원본 줄에도 · 없으면 n 없음 + 좋아요 lk) · 도우인 화제 = 热度.
    p = 올린 날(모르면 없음 → 화면은 first(처음 본 날) + '~') · 목록은 다 남겨요(화면에서 기간 · 정렬 · 우리 분야를 고른 뒤 위 10)."""
    https = lambda u: u if isinstance(u, str) and u.startswith("https://") else None
    acc = {"bilibili": {}, "douyin": {}, "douyin_hot": {}}
    month = None

    def put(bucket, key, x, n, src_name, dt, lk=None, posted=None):
        if not key or (n is None and lk is None) or not x.get("title"):
            return
        b = acc[bucket].setdefault(key, {"t": x.get("title"), "tk": None, "g": None, "u": https(x.get("url")), "a": x.get("author"), "n": None, "lk": None,
                                         "f": False, "seen": set(), "from": set(), "first": dt, "p": None})
        if n is not None:
            b["n"] = max(b["n"] or 0, n)
        if lk is not None:
            b["lk"] = max(b["lk"] or 0, lk)
        b["f"] = b["f"] or _cn_field(x.get("field"))
        b["seen"].add(dt)
        b["from"].add(src_name)
        b["a"] = b["a"] or x.get("author")
        b["u"] = b["u"] or https(x.get("url"))
        b["tk"] = b["tk"] or x.get("title_ko")
        b["g"] = b["g"] or x.get("genre")
        if posted and (not b["p"] or posted < b["p"]):
            b["p"] = posted
        for kk in ("vph", "vph_avg", "age_x"):  # 키워드가 차이로 낸 시간당(있으면 · 늦은 회차가 덮음 · 12/8 밤)
            if isinstance(x.get(kk), (int, float)):
                b[kk] = x[kk]

    for dt, d in _cn_files("bilibili", mo):
        month = max(month or "", dt[:7])
        for k, P in (d.get("pages") or {}).items():
            if k == "guochuang" or not isinstance(P, dict):  # 国创 은 시리즈 순위(영상 아님) → ②에서만
                continue
            for x in P.get("items") or []:
                if isinstance(x, dict):
                    put("bilibili", x.get("bv") or x.get("url"), x, x.get("views"), BILI_NAME.get(k, k).split(" ")[0], dt,
                        posted=_cn_posted(x.get("published") or x.get("posted"), dt))
        for x in d.get("videos") or []:
            if isinstance(x, dict):  # 늘린 판 영상 10개는 모두 우리 분야 중에서 고름(field 칸 없음)
                put("bilibili", x.get("bv") or x.get("url"), dict(x, field=x.get("field", True)), x.get("views"), "영상", dt,
                    posted=_cn_posted(x.get("published") or x.get("posted"), dt))
    for dt, d in _cn_files("douyin", mo):
        month = max(month or "", dt[:7])
        plays = _dy_plays(d)
        for x in d.get("videos") or []:
            if isinstance(x, dict):
                put("douyin", _dy_id(x.get("url")) or x.get("url"), x, plays.get(_dy_id(x.get("url"))), "영상", dt, x.get("likes"), _cn_posted(x.get("posted"), dt))
        for x in _items(d.get("hot_videos")):
            if isinstance(x, dict):
                put("douyin", _dy_id(x.get("url")) or x.get("url"), x, plays.get(_dy_id(x.get("url"))), "热点视频", dt, x.get("likes"), _cn_posted(x.get("posted"), dt))
        for L in d.get("lists") or []:  # tophub 재생 수 목록(总 · 游戏 · 二次元 · 剧情 · 创意)
            for x in (L.get("items") or []) if isinstance(L, dict) else []:
                if isinstance(x, dict) and isinstance(x.get("plays"), (int, float)) and _dy_id(x.get("url")):
                    put("douyin", _dy_id(x["url"]), x, x["plays"], "tophub", dt, posted=_cn_posted(x.get("posted"), dt))
        for x in _items(d.get("hot")):
            if isinstance(x, dict) and not x.get("pinned"):
                put("douyin_hot", x.get("title"), x, x.get("heat"), "热榜", dt)
    out = {"month": month}
    for k, m in acc.items():
        for v in m.values():  # 도우인 · 빌리 올린 날을 모르면 도우인 영상 번호 >>32(시간당 평균용 · 12/8 밤)
            if not v["p"] and k == "douyin" and _id_pub(_dy_id(v["u"])):
                v["p"] = datetime.fromtimestamp(_id_pub(_dy_id(v["u"])) + 9 * 3600, timezone.utc).strftime("%Y-%m-%d")
        rows = sorted(m.values(), key=lambda v: (v["n"] is None, -(v["n"] or 0), -(v["lk"] or 0)))
        out[k] = [{kk: vv for kk, vv in {"t": v["t"], "tk": v["tk"], "g": v["g"], "u": v["u"], "h": _cnh(v["u"]), "a": v["a"], "n": v["n"], "lk": v["lk"], "f": v["f"], "times": len(v["seen"]),
                   "from": sorted(v["from"]), "first": v["first"], "p": v["p"],
                   "vph": v.get("vph"), "vpa": v.get("vph_avg"), "ax": v.get("age_x")}.items() if vv is not None} for v in rows]
    return out if month else None


def _china_fans(mo=None):
    """◆ 빌리·도우인 ③ 우리 취향 계정: 이번 달 회차 파일에서 우리 분야 영상을 올린 계정을 모아요.
    나온 횟수(서로 다른 우리 분야 영상 수) · 최고 숫자(빌리빌리 재생 · 도우인 좋아요/재생) · 팔로워 · 최근 영상 링크."""
    https = lambda u: u if isinstance(u, str) and u.startswith("https://") else None
    acc = {"bilibili": {}, "douyin": {}}

    def put(src, name, x, n, nl, dt, followers=None, url=None):
        if not name:
            return
        a = acc[src].setdefault(name, {"name": name, "url": None, "vids": set(), "best": 0, "bl": nl, "fol": None, "last": None, "face": "", "cov": ""})
        # 그림(12/8 총괄 표지 일감): ① 작성자 얼굴 우리 사본(비서1 author_face → 키워드 author_face_local) ② 이 계정 이번 달 영상 중 표지 사본이 있는 첫 것 ③ 화면 글자 타일
        a["face"] = a["face"] or _mc_loc(x.get("author_face_local") or x.get("face_local"))
        a["cov"] = a["cov"] or _mc_loc(x.get("cover_local"))
        a["vids"].add(x.get("bv") or x.get("url") or x.get("title"))
        if n is not None and n > a["best"]:
            a["best"], a["bl"] = n, nl
        if followers:
            a["fol"] = max(a["fol"] or 0, followers)
        a["url"] = a["url"] or https(url)
        if not a["last"] or dt >= a["last"][0]:
            a["last"] = (dt, x.get("title_ko") or x.get("title"), https(x.get("url")))

    for dt, d in _cn_files("bilibili", mo):
        for k, P in (d.get("pages") or {}).items():
            if k != "guochuang" and isinstance(P, dict):
                for x in P.get("items") or []:
                    if isinstance(x, dict) and _cn_field(x.get("field")):
                        put("bilibili", x.get("author"), x, x.get("views"), "재생", dt)
        for x in d.get("videos") or []:
            if isinstance(x, dict) and _cn_field(x.get("field", True)):  # 늘린 판 영상 10개는 모두 우리 분야 중에서 고름
                put("bilibili", x.get("author"), x, x.get("views"), "재생", dt, x.get("author_followers"))
    for dt, d in _cn_files("douyin", mo):
        cr = {c.get("name"): c for c in d.get("creators") or [] if isinstance(c, dict)}
        plays = _dy_plays(d)
        for x in d.get("videos") or []:
            if isinstance(x, dict) and _cn_field(x.get("field")):
                c = cr.get(x.get("author")) or {}
                pl = plays.get(_dy_id(x.get("url")))
                put("douyin", x.get("author"), x, pl if pl is not None else x.get("likes"), "재생" if pl is not None else "♥", dt, c.get("followers"), x.get("author_url") or c.get("url"))
        for L in d.get("lists") or []:
            for x in (L.get("items") or []) if isinstance(L, dict) else []:
                if isinstance(x, dict) and _cn_field(x.get("field")):
                    c = cr.get(x.get("author")) or {}
                    put("douyin", x.get("author"), x, x.get("plays"), "재생", dt, c.get("followers"), c.get("url"))
    out = {}
    for src, m in acc.items():
        rows = sorted(m.values(), key=lambda a: (-len(a["vids"]), -a["best"]))[:15]
        out[src] = [{"name": a["name"], "u": a["url"], "times": len(a["vids"]), "best": a["best"], "bl": a["bl"], "fol": a["fol"],
                     "last_t": a["last"][1] if a["last"] else None, "last_u": a["last"][2] if a["last"] else None, "il": a["face"] or a["cov"]} for a in rows]
    return out


def _china(src, path=None):
    """중국 이번 주 참고(빌리빌리 · 도우인): 비서가 주 1번 사람이 보는 순위 페이지에서 읽은 market_ext/{src}_날짜.json 을
    키워드 세션이 data/market/ 으로 올린 것. 형식 market_ext/{src}_읽는법.md(lists:[{key,name,page,items:[{rank,title,url,author,plays,field}]}]).
    파일이 없거나 형식이 다르면 None → 화면에서 그 칩을 숨김."""
    files = [path] if path else sorted(MARKET.glob(f"{src}_*.json"))
    if not files:
        return None
    try:
        d = json.loads(files[-1].read_text(encoding="utf-8"))
    except Exception:
        return None
    https = lambda u: u if isinstance(u, str) and u.startswith("https://") else None
    # 도우인 원본 공개 화면(videos) 의 좋아요 · 댓글 · 저장 · 공유 → 같은 영상 줄에 붙임(주소로 맞춤)
    # 빌리빌리 늘린 판(videos) 은 좋아요 · 동전 · 즐겨찾기 · 공유 · 댓글
    eng = {v.get("url"): {k: v.get(k) for k in ("likes", "coins", "favorites", "comments", "saves", "shares") if v.get(k) is not None}
           for v in (d.get("videos") or []) if isinstance(v, dict) and v.get("url")}

    plays = _dy_plays(d) if src == "douyin" else {}

    def row(x, n, nl):
        # 작은 글씨 덧붙임: 国创 화수 · 구독 / 每周必看 추천 이유 / 작성자 받은 좋아요 합
        xs = [x.get("episodes"), f"구독 {_cnfmt(x['followers'])}" if isinstance(x.get("followers"), (int, float)) and x.get("episodes") else None,
              x.get("reason"), x.get("_x")]
        return {"r": x.get("rank"), "t": x.get("title"), "tk": x.get("title_ko"), "g": x.get("genre"), "u": https(x.get("url")), "a": x.get("author"),
                "h": _cnh(https(x.get("url"))), "n": n, "nl": nl if n is not None else "", "f": x.get("field"), "k": x.get("_k") or eng.get(x.get("url")), "pin": bool(x.get("pinned")),
                "x": " · ".join(str(v) for v in xs if v),
                # 뜨는 속도 v2(12/8 밤): 키워드가 준 시간당 · 올린 시각(도우인은 영상 번호 >>32)
                "vph": x.get("vph"), "vpa": x.get("vph_avg"), "ax": x.get("age_x"),
                "pt": str(x.get("published") or x.get("posted") or "") or (datetime.fromtimestamp(_id_pub(_dy_id(x.get("url"))), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if src == "douyin" and _id_pub(_dy_id(x.get("url"))) else None)}

    lists = []

    def add(key, name, page, via, items, n_of, nl):
        rows = [row(x, n_of(x), nl(x) if callable(nl) else nl) for x in (items or [])[:NOW_N] if isinstance(x, dict) and x.get("title")]
        if rows:
            lists.append({"key": key, "name": name, "page": https(page), "via": via, "items": rows})

    # 도우인 원본 공개 화면(사용자 허락 2026-12-08): 热榜(热度) · 热点视频(좋아요) · 자세히 본 영상(좋아요 · 댓글 · 저장 · 공유)
    H = _dd(d.get("hot"))
    add("hot", "抖音热榜", H.get("page"), "원본", H.get("items"), lambda x: x.get("heat"), "热度")
    HV = _dd(d.get("hot_videos"))
    # 도우인 영상 줄의 큰 숫자 = 재생 수(tophub plays · 영상 번호로 맞춤 · 2026-12-08 사용자 지시) · 없으면 '—' · 좋아요는 작은 글씨(k.likes)
    dy_eng = lambda x: dict(eng.get(x.get("url")) or {}, **({"likes": x["likes"]} if isinstance(x.get("likes"), (int, float)) else {}))
    HV_items = [dict(x, _k=dy_eng(x)) for x in (HV.get("items") or []) if isinstance(x, dict)]
    add("hot_videos", "热点视频", HV.get("page"), "원본", HV_items, lambda x: plays.get(_dy_id(x.get("url"))), "재생")
    # 도우인 tophub 경유 = lists:[{key,name,page,items}] · 빌리빌리 = pages:{all|douga|game:{url,items}}
    raw = d.get("lists") or [{"key": k, "name": BILI_NAME.get(k, k) + (f" 第{v['issue']}期" if v.get("issue") else ""), "page": v.get("url"), "items": v.get("items")}
                             for k, v in (d.get("pages") or {}).items() if isinstance(v, dict)]
    for L in raw:
        if isinstance(L, dict):
            add(L.get("key"), L.get("name"), L.get("page"), "tophub" if src == "douyin" else "",
                L.get("items"), _cn_num, _cn_label)
    # 도우인 원본 话题(해시태그 · 총 재생) · 작성자(팔로워) — 비어 있으면 칩 숨김
    T = d.get("topics") if isinstance(d.get("topics"), dict) else {"items": d.get("topics") if isinstance(d.get("topics"), list) else []}
    add("topics", "话题 해시태그", T.get("page"), "원본",
        [dict(x, title=x.get("title") or x.get("name") or x.get("tag")) for x in (T.get("items") or []) if isinstance(x, dict)], _cn_num, _cn_label)
    add("creators", "작성자", None, "원본",
        [dict(c, rank=i + 1, title=c.get("name"), _x=f"받은 좋아요 {_cnfmt(c.get('total_likes'))}" if c.get("total_likes") else None)
         for i, c in enumerate(d.get("creators") or []) if isinstance(c, dict)], lambda x: x.get("followers"), "팔로워")
    add("videos", "자세히 본 영상", None, "원본" if src == "douyin" else "", [dict(v, rank=i + 1) for i, v in enumerate(d.get("videos") or []) if isinstance(v, dict)],
        (lambda x: plays.get(_dy_id(x.get("url")))) if src == "douyin" else (lambda x: x.get("likes")), "재생" if src == "douyin" else "♥")
    # 빌리빌리 tags_top: 영상 페이지 태그를 많이 나온 순으로(우리 분야 표시)
    tags = []
    for x in (d.get("tags_top") or [])[:20]:
        if isinstance(x, str):
            tags.append({"t": x})
        elif isinstance(x, dict) and (x.get("tag") or x.get("name") or x.get("t")):
            tags.append({"t": x.get("tag") or x.get("name") or x.get("t"), "n": x.get("count") or x.get("n"), "f": x.get("field")})
    # 도우인 '지금': tophub 를 못 읽은 날(lists 가 빔 · 캡차 등)은 lists 가 있는 가장 최근 날의 목록을 그 읽은 시각과 함께(12/16 키워드)
    if src == "douyin" and not path and not d.get("lists"):
        for f in reversed(files[:-1]):
            try:
                o = json.loads(f.read_text(encoding="utf-8"))
            except Exception:
                continue
            n0, have = len(lists), {L["key"] for L in lists}
            for L in o.get("lists") or []:
                if isinstance(L, dict) and L.get("key") not in have:
                    add(L.get("key"), L.get("name"), L.get("page"), "tophub", L.get("items"), _cn_num, _cn_label)
            for L in lists[n0:]:
                L["at"] = o.get("fetched_at") or o.get("collected_at") or f.stem.split("_")[-1]
            if len(lists) > n0:
                break
    # 빌리빌리 '지금'(12/18 총괄): 캡차 · 요일 때문에 이번 파일에 없는 칸은 마지막으로 읽은 날의 목록을 그 읽은 날짜와 함께(weekly 는 월요일만 읽음)
    if src == "bilibili" and not path:
        missing = [k for k in (*BILI_NAME, "videos") if k not in {L["key"] for L in lists}]
        for f in reversed(files[-32:-1]):
            if not missing:
                break
            try:
                o = json.loads(f.read_text(encoding="utf-8"))
            except Exception:
                continue
            for k in list(missing):
                n0 = len(lists)
                if k == "videos":
                    add(k, "자세히 본 영상", None, "", [dict(v, rank=i + 1) for i, v in enumerate(o.get("videos") or []) if isinstance(v, dict)], lambda x: x.get("likes"), "♥")
                elif isinstance(v := (o.get("pages") or {}).get(k), dict):
                    add(k, BILI_NAME[k] + (f" 第{v['issue']}期" if v.get("issue") else ""), v.get("url"), "", v.get("items"), _cn_num, _cn_label)
                if len(lists) > n0:
                    lists[-1].update(at=o.get("fetched_at") or o.get("collected_at") or f.stem.split("_")[-1], kept=f.stem.split("_")[-1])
                    missing.remove(k)
        order = [*BILI_NAME, "topics", "creators", "videos"]
        lists.sort(key=lambda L: order.index(L["key"]) if L["key"] in order else len(order))
    if not lists:
        return None
    return {"date": files[-1].stem.split("_")[-1], "at": d.get("fetched_at") or d.get("collected_at"),
            "source": d.get("source"), "lists": lists, "tags": tags}


def _hypeauditor():
    """Instagram 나라별 인기 계정(HypeAuditor 공개 순위 · 주 1번 · 사용자 요청 2026-12-08): 가장 새 hypeauditor_날짜.json
    lists[{country, category(all · gaming · humor), url, items[50]}] → 목록마다 위 10."""
    files = sorted(MARKET.glob("hypeauditor_*.json"))
    if not files:
        return None
    try:
        d = json.loads(files[-1].read_text(encoding="utf-8"))
    except Exception:
        return None
    https = lambda u: u if isinstance(u, str) and u.startswith("https://") else None
    lists = []
    for L in d.get("lists") or []:
        if not isinstance(L, dict) or not L.get("country"):
            continue
        rows = [{"r": x.get("rank"), "t": x.get("username"), "name": re.sub(r"^[\W_]+|[\ue000-\uf8ff]", "", (x.get("name") or "")).strip(),  # 앞의 인증 표시 · 아이콘 글자 지움 "u": https(x.get("url")),
                 "cats": x.get("categories") or [], "n": x.get("followers"), "eng": x.get("eng_avg"),
                 "f": bool(x.get("field")), "own": bool(x.get("our_team"))}
                for x in (L.get("items") or [])[:NOW_N] if isinstance(x, dict) and x.get("username")]
        if rows:
            lists.append({"c": L["country"], "cat": L.get("category") or "all", "page": https(L.get("url")), "items": rows})
    return {"date": files[-1].stem.split("_")[-1], "lists": lists} if lists else None


HIST_N = 7  # 화면 '날짜 고르기'(② · 2026-12-08 사용자 지시): 최근 7번 수집분


def _hist(conn, p, k, sub, n, label):
    """② 날짜 · 나라 고르기용: {날짜: {나라: {date, items}}} · 최근 HIST_N 날짜 · 나라는 ALL + 그날 있는 나라"""
    out = {}
    for d in kind_dates(conn, p, k, "ALL")[:HIST_N]:
        regs = [r[0] for r in conn.execute("SELECT DISTINCT region FROM items WHERE platform=? AND kind=? AND date=? ORDER BY region", (p, k, d))]
        for reg in ["ALL"] + [r for r in regs if r != "ALL"]:
            t = trends(conn, p, k, d, reg)
            if t["items"] and t["date"] == d:
                out.setdefault(d, {})[reg] = {"date": d, "items": [_row(m, sub, n, label) for m in _keep(t["items"], lambda m: m.get("title"))], **_fresh(conn, p, k, d)}
    return out


def _snap_rows(rows):
    return [{"t": r.get("title"), "u": r.get("url"), "posts": r.get("posts"), "views": r.get("views"), "r": r.get("rank")} for r in _keep(rows, lambda r: r.get("title"))]


def _ytcharts():
    """유튜브 차트(charts.youtube.com 화면 · 비서 2 · 주 1회): 가장 새 ytcharts_날짜.json → 화면용 짧은 모양.
    {date, range, read_at, C:{나라:{s:[Shorts 노래 줄], g:[노래 줄 50]}}, news:[{k, t, u, c}]} · 없으면 None(화면은 칸을 숨김)
    줄 = {r, pr(지난주 · null=새로/다시), nw(NEW), ch(+오름 · -내림), w(머문 주), t, tk(title_ko), a, u, v(주간 조회수 · Shorts 는 null), vt, il(cover_local), cv(https 표지), x(우리 음원 목록에도)}"""
    files = sorted(MARKET.glob("ytcharts_[0-9][0-9][0-9][0-9]-*.json"))
    for f in reversed(files):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        ok = lambda u: u if isinstance(u, str) and re.match(r"^https://(www\.)?(youtube\.com|youtu\.be|music\.youtube\.com|charts\.youtube\.com)/", u) else ""
        img = lambda u: u if isinstance(u, str) and re.match(r"^https://[\w.-]+\.(googleusercontent|ggpht|ytimg)\.com/", u) else ""
        loc = lambda p: p if isinstance(p, str) and ".." not in p and re.fullmatch(r"covers/[\w.\-]+\.(jpg|jpeg|png|webp)", p) and (MARKET / p).is_file() else ""
        C, rng = {}, ""
        for ch in d.get("charts") or []:
            kind = {"shorts_songs": "s", "songs": "g"}.get(ch.get("chart"))
            cc = str(ch.get("country") or "").upper()
            if not kind or not re.fullmatch(r"[A-Z]{2}", cc):
                continue
            rng = rng or str(ch.get("range") or "")
            rows = []
            for r in (ch.get("rows") or [])[: 50]:
                tr = str(r.get("trend") or "")
                m = re.fullmatch(r"(up|down) (\d+)", tr)
                rows.append({"r": r.get("rank"), "pr": r.get("prev_rank"), "nw": tr == "new", "ch": (int(m.group(2)) * (1 if m.group(1) == "up" else -1)) if m else 0,
                             "w": r.get("weeks_on_chart"), "t": str(r.get("title") or "")[:160], "tk": str(r.get("title_ko") or "")[:80], "a": str(r.get("artist") or "")[:120],
                             "u": ok(r.get("url")), "v": r.get("views") if isinstance(r.get("views"), (int, float)) else None, "vt": str(r.get("views_text") or "")[:20],
                             "il": loc(r.get("cover_local")), "cv": img(r.get("cover")), "x": bool(r.get("cross"))})
            C.setdefault(cc, {})[kind] = rows
        if not C:
            continue
        # 같은 cover_local 을 다른 곡 여럿이 쓰면(키 = 주소 ? 앞 → watch 주소가 다 같아짐 · 12/8) 믿지 않고 https 표지를 써요
        cnt = {}
        for c in C.values():
            for rows in c.values():
                for r in rows:
                    if r["il"]:
                        cnt.setdefault(r["il"], set()).add(r["u"])
        for c in C.values():
            for rows in c.values():
                for r in rows:
                    if r["il"] and len(cnt[r["il"]]) > 1:
                        r["il"] = ""
        news = [{"k": str(n.get("kind") or "")[:30], "t": str(n.get("text") or "")[:200], "u": ok(n.get("url")), "c": (str(n.get("country") or "KR").upper()[:2] or "KR")}   # 나라 칸이 없는 옛 줄 = KR(12/14 사용자 지시 · 글로벌 US · KR · IN)
                for n in (d.get("news") or [])[:24] if n.get("text")]
        _cn_seen = {}
        news = [n for n in news if _cn_seen.__setitem__(n["c"], _cn_seen.get(n["c"], 0) + 1) or _cn_seen[n["c"]] <= 5][:15]   # 나라마다 최대 5줄 · 화면은 3줄씩 먼저
        mcr = None
        nc = None
        # 소식 줄 링크(12/15 사용자): ① 글 속 "곡 이름"이 같은 나라 차트 줄과 같으면 그 노래 영상 ② 아니면 분류별 차트 주소(…/TopArtists/us/weekly) ③ 둘 다 안 되면 글자만 · 자료에 url 이 있으면 그것 먼저
        _cats = (("Shorts 인기곡", "TopShortsSongs"), ("인기 뮤직비디오", "TopVideos"), ("인기 아티스트", "TopArtists"), ("인기곡", "TopSongs"))
        for n in news:
            if n["u"]:
                n["uk"] = "c"
                continue
            q_ = re.search(r'"([^"]{2,120})"', n["t"])
            if q_:
                ql_ = q_.group(1).strip().lower()
                for chx in d.get("charts") or []:
                    if str(chx.get("country") or "").upper()[:2] != n["c"]:
                        continue
                    hit_ = next((r for r in chx.get("rows") or [] if str(r.get("title") or "").strip().lower() == ql_ and re.match(r"^https://(www\.)?youtube\.com/watch\?v=[\w-]{11}", str(r.get("url") or ""))), None)
                    if hit_:
                        n["u"], n["uk"] = hit_["url"], "v"
                        break
            if not n["u"]:
                tail_ = n["t"].rsplit("·", 1)[-1]
                cat_ = next((c_ for k_, c_ in _cats if k_ in tail_), "")
                if cat_ and re.fullmatch(r"[A-Z]{2}", n["c"]):
                    n["u"], n["uk"] = f"https://charts.youtube.com/charts/{cat_}/{n['c'].lower()}/weekly", "c"
        for n in news:   # 소식 카드 그림(12/8 검진 ⑩ '기타 0/5'): 글 속 "곡 이름" → 없으면 가수 이름으로 같은 나라 차트 줄의 표지를 빌려요
            rows = [r for L in (C.get(n["c"]) or {}).values() for r in L] + [r for c in C.values() for L in c.values() for r in L]
            q = re.search(r'"([^"]{2,120})"', n["t"])
            ar = re.split(r'의 "|, |\s·\s', n["t"])[0].strip()
            names = {x.strip().lower() for x in [ar, re.sub(r"\s*\(.*?\)", "", ar), *re.findall(r"\(([^)]+)\)", ar)] if len(x.strip()) >= 2}
            hit = None
            if q:
                ql = q.group(1).lower()
                hit = next((r for r in rows if r["t"] and (r["t"].lower() in ql or ql in r["t"].lower()) and (r["il"] or r["cv"])), None)
            if not hit:
                hit = next((r for r in rows if r["a"] and any(nm == r["a"].lower() or nm in re.split(r"\s*[,&×x]\s*|\s+feat\.?\s+", r["a"].lower()) for nm in names) and (r["il"] or r["cv"])), None)
            if not hit and q:   # 표지가 없는 줄이면 그 줄 YouTube 영상 그림(i.ytimg · 받지 않음) · 위 50 밖 곡은 music_charts 줄(노래 100 · 뮤비)까지
                if mcr is None:
                    try:
                        mcr = [{"t": str(r.get("title") or ""), "u": str(r.get("url") or ""), "il": _mc_loc(r.get("cover_local")), "cv": img(r.get("cover"))}
                               for c in json.loads((MARKET / "music_charts.json").read_text(encoding="utf-8")).get("charts") or [] for r in c.get("rows") or []]
                    except Exception:
                        mcr = []
                rows = rows + mcr
                hit = next((r for r in rows if r["t"] and (r["t"].lower() in ql or ql in r["t"].lower()) and re.search(r"[?&]v=([\w-]{11})", r["u"] or "")), None)
            if hit:
                yt = re.search(r"[?&]v=([\w-]{11})", hit["u"] or "")
                n["il"], n["img"] = hit["il"], hit["cv"] or (f"https://i.ytimg.com/vi/{yt.group(1)}/mqdefault.jpg" if yt else "")
            if not n.get("il") and not n.get("img"):   # 차트 줄에 표지가 없던 곡 · 가수는 키워드 세션 news_covers.json {곡 이름 또는 가수 이름: covers/nc_….jpg}(12/15)
                if nc is None:
                    try:
                        nc = json.loads((MARKET / "news_covers.json").read_text(encoding="utf-8")).get("items") or {}
                    except Exception:
                        nc = {}
                for key in ([q.group(1)] if q else []) + [ar, *sorted(names)]:
                    p_ = nc.get(key) or next((v for k_, v in nc.items() if k_.lower() == str(key).lower()), None)
                    if p_ and re.fullmatch(r"covers/[\w.\-]+\.(jpg|jpeg|png|webp)", str(p_)) and (MARKET / p_).is_file():
                        n["il"], n["img"] = p_, ""
                        break
        return {"date": str(d.get("date") or f.stem[9:]), "range": rng, "read_at": str(d.get("read_at") or ""), "C": C, "news": news}
    return None


# 🎵 음악 탭(2026-12-08 · 사용자 지시 '음악 탭 사이트에 올려' · 디자인 design_mockup/music.html): 키워드 세션 data/market/music_charts.json →
# 화면용 짧은 모양 data/mcharts.enc(음악 페이지만 읽음). 곡은 id(sha1 12 · 음악 팀 music.enc 와 같은 키)로 한 번만 · 차트는 [id, 순위, 오르내림, 지난주, 머문 주, 숫자, 숫자 글] 줄.
# 파일이 없거나 못 읽으면 유튜브 차트(ytcharts) + 우리 DB TikTok 음원으로 대신(정보는 줄어요) · 둘 다 없으면 None(화면 '준비 중').
_MC_IMG = re.compile(r"^https://([\w-]+\.)*(mzstatic\.com|ytimg\.com|googleusercontent\.com|ggpht\.com|tiktokcdn[\w-]*\.com|tiktokcdn\.us)/")
_MC_PV = re.compile(r"^https://([\w-]+\.)*(itunes\.apple\.com|apple\.com)/[^\s\"'<>]+\.(m4a|aac|mp3)(\?[^\s\"'<>]*)?$")
_MC_URL = re.compile(r"^https://([\w-]+\.)*(youtube\.com|youtu\.be|tiktok\.com|instagram\.com|music\.apple\.com|itunes\.apple\.com)/")


def _mc_loc(p):
    return p if isinstance(p, str) and ".." not in p and re.fullmatch(r"(covers|thumbs)/[\w.\-]+\.(jpg|jpeg|png|webp)", p) and (MARKET / p).is_file() else ""


def _mc_vids(V):
    out = []
    for v in (V if isinstance(V, list) else [])[:6]:
        if not isinstance(v, dict):
            continue
        u = v.get("url") or v.get("u")
        if not (isinstance(u, str) and re.match(r"^https://([\w-]+\.)*(youtube\.com|youtu\.be|tiktok\.com|instagram\.com|bilibili\.com|douyin\.com)/", u)):
            continue
        img = v.get("thumb") or v.get("img")
        out.append({"u": u, "t": str(v.get("title") or v.get("t") or "")[:120], "n": v.get("views") if isinstance(v.get("views"), (int, float)) else v.get("n") if isinstance(v.get("n"), (int, float)) else None,
                    "il": _mc_loc(v.get("thumb_local") or v.get("il")), "img": img if isinstance(img, str) and _MC_IMG.match(img) else "",
                    "p": (v.get("published") or v.get("p") or "")[:10] if re.match(r"^\d{4}-\d{2}-\d{2}", str(v.get("published") or v.get("p") or "")) else ""})  # 업로드 일자(YYYY-MM-DD · 키워드 vids[].published)
    return out[:3]


def _music_charts(conn, ytc=None):
    f = MARKET / "music_charts.json"
    S, C = {}, {}
    out = None
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
        kinds = {("youtube", "trending"): "yt_t", ("youtube", "top_videos"): "yt_v", ("youtube", "music_videos"): "yt_v", ("youtube", "shorts_songs"): "yt_s", ("youtube", "songs"): "yt_g", ("tiktok", "sounds"): "tt", ("instagram", "ig_reels"): "ig"}
        meta = {}
        SRCN = d.get("sources") if isinstance(d.get("sources"), dict) else {}
        igs = {}

        def igsrc(src, at):   # IG 줄의 출처 이름(화면 '출처' 칸) · 출처별 가장 늦은 날짜는 meta.ig.srcs 로
            src = str(src or "")[:40]
            nm = str((SRCN.get(src) or {}).get("name") or re.sub(r"^ig_", "", src) or "제3자")[:30]
            dt = str(at or "")[:10]
            if dt > igs.get(nm, ""):
                igs[nm] = dt
            else:
                igs.setdefault(nm, "")
            return nm
        tv = {str(c.get("country") or "").upper() for c in d.get("charts") or [] if c.get("chart") == "top_videos" and c.get("rows")}  # 비서 2 '인기 뮤직비디오'(charts.youtube.com · 12/8~)가 있는 나라는 그것을 씀
        for ch in d.get("charts") or []:
            k = kinds.get((ch.get("platform"), ch.get("chart")))
            cc = "WW" if k == "ig" else str(ch.get("country") or "").upper()   # IG 릴스 음원(제3자 모음 · 12/8~)은 나라 없이 '세계' 하나
            if not k or not re.fullmatch(r"[A-Z]{2}", cc) or (ch.get("chart") == "music_videos" and cc in tv):
                continue
            meta.setdefault(k, {"period": str(ch.get("period") or "")[:10], "range": str(ch.get("range") or "")[:40], "date": str(ch.get("date") or "")[:10]})
            ra = str(ch.get("read_at") or "")[:25]   # 그 차트를 실제로 읽은 시각(키워드 12/14 · 날짜만이면 날짜) · 종류별 가장 늦은 것
            if ra and ra > meta[k].get("read_at", ""):
                meta[k]["read_at"] = ra
            L = []
            for r in (ch.get("rows") or [])[:100]:
                sid = str(r.get("id") or "")
                if k == "ig" and r.get("title") and not re.fullmatch(r"[0-9a-f]{12}", sid):
                    import hashlib
                    sid = hashlib.sha1(f"{str(r['title']).lower().strip()} - {str(r.get('artist') or '').lower().strip()}".encode()).hexdigest()[:12]
                if not re.fullmatch(r"[0-9a-f]{12}", sid) or not r.get("title"):
                    continue
                if sid not in S:
                    s = {"t": str(r["title"])[:160], "a": str(r.get("artist") or "")[:120], "tk": str(r.get("title_ko") or "")[:80],
                         "il": _mc_loc(r.get("cover_local")),
                         "cv": next((u for u in (r.get("itunes_cover"), r.get("cover")) if isinstance(u, str) and _MC_IMG.match(u)), ""),
                         "pv": r["preview"] if isinstance(r.get("preview"), str) and _MC_PV.match(r["preview"]) else "",
                         "iu": r["itunes_url"] if isinstance(r.get("itunes_url"), str) and _MC_URL.match(r["itunes_url"]) else "",
                         "u": r["url"] if isinstance(r.get("url"), str) and _MC_URL.match(r["url"]) else "",
                         "m": r.get("mood") if r.get("mood") in ("creepy", "indie", "phonk", "jpop", "meme") else None,
                         "g": str(r.get("genre") or "")[:40], "y": str(r.get("year") or "")[:4],
                         "src": [[x.get("platform"), x.get("chart"), x.get("country"), x.get("rank"), str(x.get("grade") or "")[:8]] for x in (r.get("sources") or [])[:12]
                                 if isinstance(x, dict) and isinstance(x.get("rank"), int)],
                         "vd": _mc_vids(r.get("vids"))}  # 이 곡을 쓴 조회수 위 영상 3(키워드 세션 vids · 없으면 [] → 화면 숨김)
                    S[sid] = s
                chg = r.get("change")
                L.append([sid, r.get("rank"), chg if isinstance(chg, (int, str)) else 0, r.get("prev_rank"), r.get("weeks"),
                          r.get("n") if isinstance(r.get("n"), (int, float)) else None, str(r.get("n_text") or "")[:20],
                          r.get("n_ref") if isinstance(r.get("n_ref"), (int, float)) else None, str(r.get("n_ref_src") or "")[:30]]  # 참고 숫자(다른 출처 · 제3자 · 키워드 12/8~)
                         + ([igsrc(r.get("src") or ch.get("src"), r.get("read_at") or ch.get("read_at") or ch.get("date")),
                             1 if re.search(r"original (audio|sound)|오리지널 오디오|원본 오디오", f"{r.get('title')} {r.get('artist') or ''}", re.I) else 0] if k == "ig" else []))
            if L and k == "ig":   # 출처마다 차트가 따로 와도 한 표로(출처 칸으로 구분)
                C.setdefault(k, {}).setdefault(cc, []).extend(L)
            elif L:
                C.setdefault(k, {})[cc] = L
        st = d.get("status") or {}
        ig = st.get("instagram") or {}
        out = {"from": "music_charts", "meta": meta, "updated": str(d.get("updated") or ""), "at": str(d.get("generated_at") or ""), "moods": d.get("moods") or {},
               "yt_range": str((st.get("youtube") or {}).get("range") or ""), "tt_date": str((st.get("tiktok") or {}).get("date") or ""),
               "ig": {"why": str(ig.get("why") or "")[:400], "next": str(ig.get("next") or "")[:300]}}
        if igs:
            meta.setdefault("ig", {})["srcs"] = sorted(([n, t] for n, t in igs.items()), key=lambda x: x[0].lower())
    except Exception:
        S, C = {}, {}
    if not C:  # 대신: 유튜브 차트 + DB TikTok 음원
        import hashlib
        key = lambda t, a: hashlib.sha1(f"{t.lower().strip()} - {a.lower().strip()}".encode()).hexdigest()[:12]
        for cc, by in ((ytc or {}).get("C") or {}).items():
            for kk, k in (("s", "yt_s"), ("g", "yt_g")):
                L = []
                for r in by.get(kk) or []:
                    sid = key(r["t"], r["a"])
                    S.setdefault(sid, {"t": r["t"], "a": r["a"], "tk": r.get("tk") or "", "il": r.get("il") or "", "cv": r.get("cv") or "", "pv": "", "iu": "", "u": r.get("u") or "", "m": None, "g": "", "y": "", "src": []})
                    L.append([sid, r.get("r"), "new" if r.get("nw") else r.get("ch") or 0, r.get("pr"), r.get("w"), r.get("v"), r.get("vt") or ""])
                if L:
                    C.setdefault(k, {})[cc] = L
        try:
            tt = _now(conn, "tiktok", "sound", "artist", "usage", "사용")
        except Exception:
            tt = None
        if tt and tt.get("items"):
            L = []
            for r in tt["items"][:50]:
                sid = key(str(r["t"]), str(r.get("s") or ""))
                S.setdefault(sid, {"t": str(r["t"])[:160], "a": str(r.get("s") or "")[:120], "tk": "", "il": "", "cv": r.get("cv") or "", "pv": "", "iu": "", "u": r.get("u") or "", "m": None, "g": "", "y": "", "src": []})
                L.append([sid, r.get("r"), "new" if r.get("new") else r.get("ch") or 0, None, None, r.get("n"), ""])
            C.setdefault("tt", {})["ALL"] = L
        if not C:
            return None
        out = {"from": "fallback", "updated": (ytc or {}).get("date") or (tt or {}).get("date") or "", "moods": {}, "yt_range": (ytc or {}).get("range") or "",
               "tt_date": (tt or {}).get("date") or "", "ig": {"why": "", "next": ""}}
    # 같은 cover_local 을 다른 곡 여럿이 쓰면 믿지 않아요(ytcharts 와 같은 까닭)
    cnt = {}
    for sid, s in S.items():
        if s["il"]:
            cnt.setdefault(s["il"], set()).add(sid)
    for s in S.values():
        if s["il"] and len(cnt[s["il"]]) > 1:
            s["il"] = ""
    out.update({"S": S, "C": C})
    return out


def platform_bundle(conn):
    import build_v2
    hist = build_v2_snapshots(conn)
    snap = hist[-1] if hist else {}
    tags = {}
    for key, rows in (snap.get("lists") or {}).items():
        plat, region = key.split(":", 1)
        tags.setdefault(plat, {})[region] = _snap_rows(rows)
    # 스냅샷(TikTok 해시태그 · Instagram 인기 주제) 날짜별: {날짜: {plat: {나라: rows}}}
    snap_hist = {}
    for sn in hist[-HIST_N:]:
        for key, rows in (sn.get("lists") or {}).items():
            plat, region = key.split(":", 1)
            snap_hist.setdefault(sn["at"][:10], {}).setdefault(plat, {})[region] = _snap_rows(rows)
    yt = {k: ("channel", "views", "조회수") for k in ("video", "week", "shorts", "sound")} | {"keyword": (None, "views", "조회수")}
    mm = lambda plat: {f.stem.split("_")[-1]: m for f in sorted(MARKET.glob(f"month_{plat}_*.json")) if (m := _market_month(plat, f))}
    cn_hist = {}
    for src in ("bilibili", "douyin"):
        for f in sorted(MARKET.glob(f"{src}_*.json"))[-HIST_N:]:
            if (v := _china(src, f)):
                cn_hist.setdefault(f.stem.split("_")[-1], {})[src] = v
    gen = build_v2._load(build_v2.RULES / "generic_tags.json", {}).get("tags", [])
    B = {
        "snap_at": snap.get("at"),
        # 장르(IP 분류) 고르기: v2 와 같은 IP 사전(rules/ip_dict.json + 위키데이터 별칭) → 화면에서 제목으로 분류
        "dict": [{"name": d["name"], "cat": d["cat"], "keys": d["keys"]} for d in build_v2.with_aliases(
            build_v2._load(build_v2.RULES / "ip_dict.json", []), build_v2._load(build_v2.RULES / "ip_aliases.json", {}), gen)],
        "youtube": {"now": {k: _now(conn, "youtube", k, *a) for k, a in yt.items()},
                    "hist": {k: _hist(conn, "youtube", k, *a) for k, a in yt.items()}},
        # ◆ 빌리·도우인 탭(2026-12-08 · 사용자 지시): ① 이번 달 TOP · ② 지금 뜨는 것(칩) · ③ 우리 취향 계정 · 새 수집 0
        "china": {"now": {k: v for k in ("bilibili", "douyin") if (v := _china(k))},
                  "month": _china_month(), "fans": _china_fans(), "hist": cn_hist, "alltime": {k: v for k in ("bilibili", "douyin") if (v := _cn_alltime(k)) is not None},
                  "months": {mo: {"month": _china_month(mo), "fans": _china_fans(mo)} for mo in _cn_months()}},
        "tiktok": {"month": _market_month("tiktok"), "months": mm("tiktok"),
                   "now": {"hashtag": tags.get("tiktok") or {},
                           "sound": _now(conn, "tiktok", "sound", "artist", "usage", "사용"),
                           "video": (lambda v: {**v, "items": _tt_outside(conn, v["items"])} if v else v)(_now(conn, "tiktok", "video", "author", "views", "조회수"))},
                   "hist": {"hashtag": {d: v["tiktok"] for d, v in snap_hist.items() if v.get("tiktok")},
                            "sound": _hist(conn, "tiktok", "sound", "artist", "usage", "사용"),
                            "video": _hist(conn, "tiktok", "video", "author", "views", "조회수")}},
        "instagram": {"month": _market_month("instagram"), "months": mm("instagram"), "spytrend": _spytrend(), "hype": _hypeauditor(),
                      "now": {"topics": (tags.get("instagram") or {}).get("GLOBAL") or [], "video": _ig_outside()},
                      "hist": {"topics": {d: v["instagram"].get("GLOBAL") or [] for d, v in snap_hist.items() if v.get("instagram")}}},
    }
    B["cross"] = _cross(B)
    B["brief"] = _brief()
    _cross_rep(B)
    B["cxp"] = _cross_explain()
    # 브리프 카드 → 키워드 조사 잇기(12/8 검진 ⑪ '25/39'): 음원 카드 제목은 '곡 — 가수' · '가수 - 곡 (Official Video)' 처럼 붙어 와서
    # 조사 키(곡 이름만)와 글자가 달라요 → 카드 글자에서 떼어 낸 후보 중 조사가 있는 첫 키를 xk 로(화면은 xk → t → o 순으로 찾음)
    cxk = {str(k).strip().lower(): k for k in (B["cxp"] or {})}
    for s in (B["brief"] or {}).get("sections") or []:
        if s.get("key") == "videos":
            continue
        for r in s.get("rows") or []:
            for i in r.get("items") or []:
                if any(i.get(k) in (B["cxp"] or {}) for k in ("xk", "t", "o") if i.get(k)):
                    continue
                t = str(i.get("t") or "")
                bare = re.sub(r"\s*[(\[（【][^)\]）】]*(official|video|mv|music|lyric|audio|live|from|oficial)[^)\]）】]*[)\]）】]", "", t, flags=re.I).strip()
                cands = [bare, *re.split(r"\s+[—–]\s+", bare)[:1], *re.split(r"\s+[-/]\s+", bare)[1:2], re.sub(r"\s*\((feat|ft)\.?[^)]*\)", "", bare, flags=re.I).strip()]
                hit = next((cxk[c.strip().lower()] for c in cands if c and c.strip().lower() in cxk), None)
                if hit:
                    i["xk"] = hit
    B["thumbs"] = _thumbs()  # 목록 줄 썸네일 색인(①·② · 12/8)
    for e in B.get("cross") or []:  # 같이 뜨는 것 창 '이 IP를 다룬 영상' 그림(12/8 총괄 일감 7): 줄 그림이 없거나 서명 주소면 썸네일 색인(우리 사본)에서 찾아요
        for V in (e.get("vids") or {}).values():
            for v in V:
                if v.get("il"):
                    continue
                im = B["thumbs"].get(v["u"]) or B["thumbs"].get(v["u"].split("?")[0])
                if im and not im.startswith("https://"):
                    v["il"] = "data/market/" + im
                elif im and not v.get("img"):
                    v["img"] = im
    B["cnwho"] = _cn_who()  # 🏠 학습 칸 빌리 · 도우인 채널 이름(12/8)
    B["srcst"] = _srcst()  # 바깥 출처마다 '언제 기준'(키워드 세션 sources_status.json · 조회수 신뢰도 ③ · 12/8)
    B["xtrial"] = _xtrial()  # 🏠 X 2주 시험 한 줄(12/10~12/21)
    B["meme"] = _meme_rising()  # 🏠 · TikTok ② 새로 퍼지는 밈(12/16)
    B["ytc"] = _ytcharts()  # YouTube ② Shorts 노래 · 🏠 유튜브 차트 소식(12/8 · 사용자 승인 · 키워드 세션 ytcharts_날짜.json)
    fill_age_x()  # 뜨는 속도 v2: 같은 나이 칸 가운데값 대비 배수(🔥 n배)
    B["vph"] = _vph_market()
    B["ttr"] = _tt_refresh()
    B["vat"] = _views_at_market()
    B["today"] = _today_youtube()
    return B


VPH_METRIC = {"views": "v", "plays": "p", "likes": "l", "likes+comments": "c"}


def _vph_market():
    """data/market/vph.json(키워드 세션 · 자료형식_data_market.md 'vph.json'): 바깥 자료 모든 영상의 시간당.
    화면용 {"플랫폼:영상 키": [vph|None, vph_avg|None, age_x|None, 값 종류(v·p·l·c), 확인 중 1|0]} · 없거나 깨지면 {}."""
    try:
        d = json.loads((MARKET / "vph.json").read_text(encoding="utf-8"))
    except Exception:
        return {}
    num = lambda x: round(x) if isinstance(x, (int, float)) and not isinstance(x, bool) and x >= 0 else None
    out = {}
    for k, v in (d.get("items") or {}).items():
        if not isinstance(v, dict) or not re.fullmatch(r"(youtube|tiktok|douyin|bilibili|instagram):[\w-]{3,40}", str(k)):
            continue
        a, b = num(v.get("vph")), num(v.get("vph_avg"))
        if a is None and b is None:
            continue
        ax = v.get("age_x")
        out[k] = [a, b, round(ax, 1) if isinstance(ax, (int, float)) and ax >= 0 else None, VPH_METRIC.get(v.get("vph_metric"), "v"), 1 if v.get("vph_check") else 0]
    return out


def _today_youtube():
    """data/market/today_youtube_날짜시각.json(월별 세션 · 하루 여러 번 · 12/15 사용자 지시 '오늘'): 가장 최근 파일 하나만 ·
    화면용 {at, items:[{id, t, ch, p(올린 시각), n(조회수), at(읽은 시각), vph(평균), vr(vph_recent · 최근 두 번 읽은 차이), g(gain_24h), gh(gain_h), sh(쇼츠), cc(나라), rc(읽은 횟수)}]} · 칸 이름은 몇 가지를 받아 줌 · 없거나 깨지면 None.
    올린 지 7일 안만 · 300개 자르기 = 최근 24시간 오른 순(score_24h → gain_24h → vph_recent×24 → 평균 vph×min(24, 나이)) · 화면 `todayGain` 과 같은 기준(12/16 사용자)."""
    fs = sorted(MARKET.glob("today_youtube_*.json"))
    if not fs:
        return None
    try:
        d = json.loads(fs[-1].read_text(encoding="utf-8"))
    except Exception:
        return None
    L = d.get("items") if isinstance(d.get("items"), list) else d.get("videos")
    if isinstance(L, dict):
        L = list(L.values())
    num = lambda x: x if isinstance(x, (int, float)) and not isinstance(x, bool) and x >= 0 else None
    seen = {}
    for x in L or []:
        if not isinstance(x, dict):
            continue
        i = str(x.get("id") or "")
        if not re.fullmatch(r"[\w-]{11}", i) or num(x.get("views")) is None or _is_ad(x, "youtube"):
            continue
        at = str(x.get("views_at") or x.get("read_at") or "")[:25]
        if i in seen and seen[i]["at"] > at:
            continue
        sh = x.get("is_short", x.get("short"))
        seen[i] = {"id": i, "t": str(x.get("title") or "")[:200], "ch": str(x.get("channel") or "")[:80], "p": str(x.get("published") or "")[:25],
                   "n": round(x["views"]), "at": at,
                   **{o: (round(x[k], 1) if num(x.get(k)) is not None else None) for o, k in (("vph", "vph"), ("vr", "vph_recent"), ("g", "gain_24h"), ("gh", "gain_h"), ("sc", "score_24h"))}, "ge": x.get("gain_est") is True,
                   "sh": bool(sh) if sh is not None else None, "cc": str(x.get("country") or "")[:4],
                   "rc": int(x.get("read_count") or x.get("reads") or x.get("읽은 횟수") or 0)}
    return {"at": str(d.get("updated") or d.get("fetched_at") or d.get("read_at") or "")[:25], "items": sorted((v for v in seen.values() if _today_age(v["p"]) is None or _today_age(v["p"]) <= 7 * 24), key=lambda v: -_today_gain(v))[:300]}


def _today_age(p):
    try:
        return (datetime.now(timezone.utc) - datetime.fromisoformat(str(p).replace("Z", "+00:00"))).total_seconds() / 3600
    except Exception:
        return None


def _today_gain(v):
    if v["sc"] is not None:
        return v["sc"]
    if v["g"] is not None:
        return v["g"]
    if v["vr"] is not None:
        return v["vr"] * 24
    h = _today_age(v["p"])
    return (v["vph"] or 0) * (24 if h is None else min(24, max(h, 0.1)))


def _views_at_market():
    """바깥 순위 줄의 조회수 읽은 시각(키워드 세션 `views_at` · 자료형식_data_market.md · 12/15): vosscore · buzzlytics 각 종류의 가장 새 파일 items[] +
    month_{플랫폼} videos{} → 화면용 {"플랫폼:영상 키": [조회수, 읽은 시각]} · 같은 영상은 조회수 큰(=새) 쪽 · 칸이 없는 줄은 건너뜀 · 없으면 {}(그대로)."""
    rx = {"tiktok": re.compile(r"/video/(\d{8,25})"), "youtube": re.compile(r"(?:[?&]v=|/shorts/|youtu\.be/)([\w-]{11})"), "instagram": re.compile(r"instagram\.com/(?:[\w.]+/)?(?:p|reels?)/([\w-]+)")}
    fam = {}
    for f in sorted(MARKET.glob("vosscore_*.json")) + sorted(MARKET.glob("buzzlytics_*.json")) + sorted(MARKET.glob("month_*.json")):
        fam[re.sub(r"_\d{4}-\d{2}(-\d{2})?\.json$", "", f.name)] = f   # 이름순 = 날짜순 → 같은 종류는 가장 새 파일이 이김
    out = {}
    for f in fam.values():
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        L = d.get("items") if isinstance(d.get("items"), list) else list((d.get("videos") or {}).values())
        for x in L:
            if not isinstance(x, dict) or not isinstance(x.get("views"), (int, float)) or isinstance(x.get("views"), bool) or not x.get("views_at"):
                continue
            u = str(x.get("url") or "")
            for p, r in rx.items():
                m = r.search(u)
                if m:
                    k = f"{p}:{m.group(1)}"
                    if k not in out or x["views"] > out[k][0]:
                        out[k] = [round(x["views"]), str(x["views_at"])[:25]]
                    break
    return out


def _tt_refresh():
    """data/market/tt_refresh_날짜.json(계정 추적이 매일 읽은 TikTok 영상 숫자 · 자료형식_data_market.md · 12/15): 가장 최근 날짜 파일 우선 ·
    화면용 {영상번호: [조회, 좋아요, 댓글, 공유, 읽은 시각]} · 없거나 깨지면 {}(그러면 지금 그대로)."""
    out = {}
    num = lambda x: round(x) if isinstance(x, (int, float)) and not isinstance(x, bool) and x >= 0 else None
    for f in sorted(MARKET.glob("tt_refresh_*.json")):   # 날짜 오름차순: 뒤(새 파일)가 앞을 덮어씀
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        for v in d.get("videos") or []:
            i = str((v or {}).get("id") or "")
            if not re.fullmatch(r"\d{8,25}", i) or num(v.get("views")) is None:
                continue
            at = str(v.get("read_at") or d.get("read_at") or d.get("date") or "")
            if i in out and out[i][4] > at:
                continue
            out[i] = [num(v.get("views")), num(v.get("likes")), num(v.get("comments")), num(v.get("shares")), at, num(v.get("vph"))]   # vph = 계정 추적이 두 읽기(12시간~7일 간격) 증가분으로 잰 진짜 시간당 · 없으면 None
    return out


def build_v2_snapshots(conn):
    import build_v2
    return build_v2.merged_snapshots(conn, build_v2._load(build_v2.KR_HISTORY, {"snapshots": [], "ip": []}))


def add_moved(path):
    """옛 주소(df3) 안내(3단계 · static/moved.html)를 그 화면 끝에 붙여요. 옛 주소에서만 보여요."""
    snip = (db.ROOT / "static" / "moved.html").read_text(encoding="utf-8")
    t = path.read_text(encoding="utf-8")
    i = t.rfind("</body>")
    path.write_text(t[:i] + snip + t[i:] if i >= 0 else t + snip, encoding="utf-8")


def _mock_copy(base, B):
    """로컬 미리보기 전용 예시 사본(2026-12-08 · 총괄 승인 · MOCK_COPY=1 + ACCESS_PATH 가 local-test 로 시작할 때만).
    배포에서는 절대 안 돌아요. 계정 추적 보기 사본(③ · 🏠 학습 칸)과 월별 인기 영상(YouTube ①)이 로컬에선 CORS · 파일이 없어 안 열려서,
    같은 암호 방식의 '예시' 파일을 <비공개 경로>/mock_copy/ 와 monthly/data/ 에 만들어요. 내용 = 지금 공개 순위 줄을 빌린 예시(팀 자료 아님 · own 0)."""
    import gzip
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from datetime import datetime
    pw = os.environ.get("SITE_PASSWORD", "").strip()
    if not pw or _KEY is None:
        print("예시 사본: SITE_PASSWORD 가 없어 건너뜀")
        return
    it = 100000

    def v1(path, obj):
        salt, iv = os.urandom(16), os.urandom(12)
        k = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=it).derive(pw.encode("utf-8"))
        ct = AESGCM(k).encrypt(iv, gzip.compress(json.dumps(obj, ensure_ascii=False).encode("utf-8")), None)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"v1.{base64.b64encode(salt).decode()}.{base64.b64encode(iv + ct).decode()}", encoding="utf-8")

    now = datetime.now().strftime("%Y-%m-%dT%H:%M")
    ym = now[:7]
    def rows(p):
        P = B.get(p) or {}
        out = []
        for L in (P.get("now") or {}).values():
            for x in (L.get("items") if isinstance(L, dict) else L) or []:
                if isinstance(x, dict) and x.get("u") and x.get("t"):
                    out.append(x)
        return out[:12]
    data, chans = {}, []
    for p in ("youtube", "tiktok", "instagram"):
        R = rows(p)
        data[p] = {ym: [{"title": "[예시] " + str(x["t"]), "url": x["u"], "channel": x.get("s") or "예시 채널", "published": now[:10], "thumb": x.get("img"),
                         "gain": 100000 - i * 7000, "total": (100000 - i * 7000) * 12, "metric": "views", "taste": round(2.6 - i * 0.2, 1), "own": i == 9,
                         "like_us": None if i == 9 else [3, 1, 2, 0, 2, 1, 3, 0, 1][i], "like_us_why": [] if i == 9 else ["roblox", "예시태그", "story"][: [3, 1, 2, 0, 2, 1, 3, 0, 1][i]]} for i, x in enumerate(R[:10])]}
        chans += [{"title": f"[예시] {p} 채널 {i + 1}", "handle": f"@example_{p}_{i + 1}", "url": f"https://www.{'youtube' if p == 'youtube' else p}.com/", "platform": p,
                   "learned": True, "learned_at": now[:10], "stats": {"subs": 300000 - i * 50000}, "new_7d": [4, 0, 2][i],
                   "recent": [{"url": x["u"], "title": "[예시] " + str(x["t"]), "ko_title": "[예시 한국어] " + str(x["t"])[:20], "thumb": x.get("img"), "published": now[:10], "views": 120000}
                              for x in R[i * 3:i * 3 + 3]] if i < 2 else []} for i in range(3)]
    for p in ("youtube", "tiktok", "instagram"):   # 이름이 보이지 않는 글자뿐인 학습 채널(화면이 @핸들로 바꾸는지 확인용)
        chans.append({"title": "\u3164\u200b", "handle": f"blank_{p}", "url": f"https://www.{'youtube' if p == 'youtube' else p}.com/", "platform": p, "learned": True, "learned_at": now[:10]})
    buzz = {"period": "최근 7일(예시)", "items": [{"tag": f"예시태그{i + 1}", "accounts": 9 - i, "posts": 30 - i * 2, "platforms": ["tiktok", "instagram"], "new": i < 2} for i in range(8)]}
    recs = {p: [dict(v, why=f"[예시] 학습 채널과 태그 {3 - i % 3}개 겹침 · 이번 달 {i + 2}배 빨리 늘어남", own=False) for i, v in enumerate(data[p][ym][:9])] for p in data}
    rep = {"monthly": {"months": [ym], "data": data}, "channels": chans, "buzz": buzz, "recs": recs}
    sug = [{"platform": p, "id": f"ex_{p}_{i}", "name": (f"[예시] 닮은 {p} 채널 {i + 1}" if i != 1 else "\u3164"), "handle": f"similar_{p}_{i + 1}",
            "url": f"https://www.{'youtube' if p == 'youtube' else p}.com/@similar_{p}_{i + 1}", "score": 0.9 - i * 0.1,
            "sources": ["feed", "tags"], "source_labels": ["학습 채널 피드", "겹친 태그"], "why": [f"[예시] 학습 채널 {i + 2}곳과 태그 {3 - i % 3}개 겹침", "<b>글자뿐</b>"],
            "evidence": [], "stars_avg": 2.1, "like_us_avg": 1.5, "n_videos": 12 + i, "top_views": 300000 - i * 20000, "field": i % 2 == 0,
            "first_seen": now[:10], "state": "added" if i == 3 else "new"} for p in ("youtube", "tiktok", "instagram") for i in range(5)]
    M = base / "mock_copy"
    M.mkdir()
    (M / "lock.json").write_text(json.dumps({"iter": it, "built": now}), encoding="utf-8")
    for p in ("youtube", "tiktok", "instagram"):
        v1(M / "data" / f"report_{p}.enc", dict(rep, suggest={"at": now, "rule": "예시", "n": 5, "items": [x for x in sug if x["platform"] == p]}))
    v1(M / "data" / "report.enc", rep)
    v1(M / "data" / "suggest.enc", {"at": now, "rule": "예시", "items": sug, "n_total": len(sug), "by_platform": {"youtube": 5, "tiktok": 5, "instagram": 5}})
    # ◆ ③ 빌리 · 도우인 추적 채널(12/8 총괄 · 계정 추적 형식 오기 전 예시): 공개 순위 영상을 작성자별로 묶은 '[예시]' 채널
    cm = ((B.get("china") or {}).get("month") or {})
    cch = []
    for src in ("bilibili", "douyin"):
        by = {}
        for v in cm.get(src) or []:
            if v.get("a") and str(v.get("u", "")).startswith("https://"):
                by.setdefault(v["a"], []).append(v)
        for i, (a, vs) in enumerate(list(by.items())[:5]):
            cch.append({"platform": src, "title": "[예시] " + a, "handle": a, "url": "https://space.bilibili.com/" if src == "bilibili" else "https://www.douyin.com/",
                        "thumb": None, "stats": {"subs": 1200000 - i * 150000}, "learned": i < 2, "learned_at": now[:10],
                        "videos": [{"url": v["u"], "title": v.get("tk") or v.get("t"), "thumb": None, "published": v.get("p") or now[:10],
                                    "views": v.get("n"), "likes": v.get("lk"), "like_us": j % 4, "like_us_why": ["动画", "游戏", "剧情"][: j % 4]} for j, v in enumerate(vs[:6])]})
    v1(M / "data" / "report_china.enc", {"platform": "china", "channels": cch})
    v1(M / "data" / "taste_lite.enc", {"version": 1, "made_at": now, "tags": {"roblox": 1.0, "minecraft": 0.9, "anime": 0.6, "애니": 0.6, "game": 0.5, "게임": 0.5, "trailer": 0.8, "游戏": 0.6, "动画": 0.6},
                                      "by_platform": {"tiktok": {"tags": {"fyp": 0.3}}, "china": {"tags": {"pv": 0.9, "테스트": 0.7}}}, "ips": [{"name": "Roblox", "keys": ["로블록스"], "w": 1.2}, {"name": "Marvel", "keys": ["마블", "avengers"], "w": 0.9}],
                                      "length": {"short_w": 0.3}, "cut": [0.8, 1.5, 2.2]})
    v1(M / "data" / "learn.enc", {"learned": [{"name": "\u3164\u2800", "url": "https://www.youtube.com/@angel404", "platform": "youtube", "tab": "youtube", "state": "done", "at": now, "videos_n": 30},
                                              {"name": "https://www.tiktok.com/@nope", "url": "https://www.tiktok.com/@nope", "platform": "tiktok", "tab": "tiktok", "state": "error", "msg": "채널을 찾을 수 없어요", "at": now[:10] + "T08:00"},
                                              {"name": "https://space.bilibili.com/627888730", "url": "https://space.bilibili.com/627888730", "platform": "bilibili", "tab": "china", "state": "queued", "state_ko": "대기", "at": now[:10] + "T07:00"}]
                                             + [{"name": c["title"], "url": c["url"], "platform": c["platform"], "tab": c["platform"], "state": "done", "at": now, "videos_n": 12} for c in chans[:4]],
                                  "learn_gain": {"since": now[:10], "by_platform": {"youtube": 3, "tiktok": 5, "instagram": 1}, "total": 9, "learns": 4, "days": 7, "rule": "예시 숫자예요"},
                                  # 취향 학습에 쓰는 채널 전부(12/8 · 계정 추적 tastelist 모양 · 예시)
                                  "taste_channels": {"rule": "[예시] 기준 · 학습 · 👍 · 시험 · 우리 팀 · 추적", "items":
                                      [{"platform": c["platform"], "id": c.get("id"), "handle": c.get("handle"), "title": c["title"], "url": c["url"], "thumb": None,
                                        "roles": ["학습"], "kind": "학습", "own": False, "in_taste": True, "learned_at": now[:10], "month_gain": 900000 - i * 50000,
                                        "recent_top_views": None, "last_published": f"2026-12-0{(i % 7) + 1}"} for i, c in enumerate(chans)]
                                      + [{"platform": p2, "id": None, "handle": f"@example_{p2}_{k}", "title": f"[예시] {p2} {r} 채널 {k}", "url": f"https://www.youtube.com/@example_{p2}_{k}" if p2 == "youtube" else f"https://www.tiktok.com/@example_{k}",
                                          "thumb": None, "roles": [r], "kind": r, "own": r == "우리 팀", "in_taste": r in ("기준", "👍"), "learned_at": None,
                                          "trial_until": "2026-12-15" if r == "시험" else None, "month_gain": None, "recent_top_views": 50000 * (k + 1), "last_published": f"2026-11-{10 + k}"}
                                         for p2 in ("youtube", "tiktok") for k, r in enumerate(["기준", "기준", "👍", "시험", "우리 팀", "추적", "추적", "추적"])]}})
    v1(M / "data" / "brief.enc", {"files": {"latest": {"updated": now, "text": "[예시] 로컬 미리보기용 주간 브리프 글이에요."}}})
    # 🎵 음악 취향 추천(music.enc · 형식 music_taste/자료형식_music.md · 예시): 공개 차트 곡을 빌린 예시(씨앗 = '[예시]' · 팀 곡 아님)
    mc = _music_charts(None, None) or {"S": {}, "C": {}}
    ids = [sid for L in (mc["C"].get("yt_s") or {}).values() for sid, *_ in L[:12]]
    ids = list(dict.fromkeys(ids))[:14]
    MD = ["creepy", "indie", "phonk", "jpop", "meme", None]
    def minfo(s, est):
        f = [{"label": "가수", "value": s["a"], "source": "Apple Music", "url": s["iu"] or None}] + ([{"label": "장르", "value": s["g"], "source": "Apple Music", "url": None}] if s["g"] else []) \
            + ([{"label": "이 음원 발매", "value": s["y"], "source": "Apple Music", "url": None}] if s["y"] else []) + [{"label": "길이", "value": "3:05", "source": "MusicBrainz", "url": "https://musicbrainz.org/"},
               {"label": "2차창작 쓰임", "value": "[예시] 반전 컷 · 짧은 몽타주", "source": "AI 추정", "url": None}, {"label": "유행한 곳", "value": "YouTube Shorts 노래 US 3위", "source": "우리 대시보드", "url": None}]
        return {"summary": f"[예시] {s['a']}의 곡 · 한 줄 요약", "summary_est": est, "facts": f, "sources": [{"name": "Apple Music", "url": s["iu"] or "https://music.apple.com/"}, {"name": "Wikipedia", "url": "https://en.wikipedia.org/"}], "made_at": now[:10]}
    items = []
    for i, sid in enumerate(ids):
        s = mc["S"][sid]
        tr = [{"platform": "youtube", "chart": "shorts_songs", "country": "US", "rank": i + 1, "source": "YouTube 차트", "grade": "공식"}] if i % 3 == 0 else []
        items.append({"id": sid, "title": s["t"], "artist": s["a"], "cover": s["cv"] or None, "preview": s["pv"] or None, "itunes_url": s["iu"] or None,
                      "yt_search": "https://www.youtube.com/results?search_query=" + s["a"].replace(" ", "+") + "+" + s["t"].replace(" ", "+"),
                      "because": [{"title": f"[예시] 씨앗 곡 {i + 1}", "artist": "예시 가수"}] + ([{"title": "[예시] 씨앗 곡 B", "artist": "예시"}] if i % 2 else []),
                      "why": "[예시] 기타 톤과 템포가 팀 레퍼런스 곡과 닮았어요.", "use": "[예시] 반전 컷 · 감성 스토리 BGM", "mood": MD[i % 6], "score": 90 - i * 3,
                      "trending": tr, "trend_x_taste": bool(tr), "new_artist": i % 4 == 0, "verified": True, "check": "itunes", "trust": "확인됨",
                      "version": "slowed" if i == 2 else "original", "lane": "anime" if i == 4 else None, "info": minfo(s, i % 5 == 1) if i % 4 != 3 else None,
                      "genre": s["g"] or None, "year": s["y"] or None, "first_seen": now[:10] if i < 2 else "2026-12-05", "feedback": "up" if i == 1 else None,
                      "vids": [{"url": s["u"], "title": f"[예시] {s['t']} 를 쓴 영상 {j + 1}", "views": 900000 // (j + 1), "thumb_local": s["il"] or None, "platform": "youtube"} for j in range(3 - i % 3)] if s["u"] and i < 6 else []})
    v1(M / "data" / "music.enc", {"version": 1, "updated": now[:10], "generated_at": now, "seeds": {"count": 0}, "moods": mc.get("moods") or {},
                                  "counts": {"items": len(items), "trend_x_taste": sum(x["trend_x_taste"] for x in items)}, "items": items,
                                  "chart_info": {sid: minfo(mc["S"][sid], False) for sid in ids[:6]}})
    # ① 전체 기간(2024~) alltime.enc(계정 추적 · 12/8 · 형식 오기 전 예시): 공개 순위 줄을 빌려 연도 · 애니·게임 · 우리 팀을 섞음
    at = {}
    for p in ("youtube", "tiktok", "instagram"):
        R = rows(p)
        at[p] = {"pct": {"youtube": 35, "tiktok": 0, "instagram": 100}[p], "metric": "likes" if p == "instagram" else "views",
                 "items": [] if p == "tiktok" else [{"title": "[예시] " + str(x["t"]), "url": x["u"], "channel": x.get("s") or "예시 채널", "published": f"{2024 + i % 3}-{1 + i % 12:02d}-10",
                                                    "views": None if p == "instagram" else 90000000 - i * 6000000, "likes": 2500000 - i * 150000, "thumb": x.get("img"),
                                                    "anime_game": i % 3 != 1, "own": i == 4} for i, x in enumerate(R)]}
    # 표지 따로 파일(12/8 · 계정 추적 ① 안): IG 줄은 thumb 를 빼고 data/alltime_thumbs_instagram.enc {at, thumbs:{id: 그림}} 로
    yimg = [x.get("img") for x in rows("youtube") if x.get("img")]
    ig_th = {}
    for i, v in enumerate(at["instagram"]["items"]):
        v["id"] = f"mockig{i}"
        if yimg:
            ig_th[v["id"]] = yimg[i % len(yimg)]
        v["thumb"] = None
    v1(M / "data" / "alltime.enc", {"version": 1, "at": now, "platforms": at})
    v1(M / "data" / "alltime_thumbs_instagram.enc", {"at": now, "thumbs": ig_th})
    # 월별 인기 영상(YouTube ①): 같은 키(_KEY)로 · meta.json 은 대시보드 lock 과 같은 salt
    lock = json.loads((base / "data" / "lock.json").read_text(encoding="utf-8"))
    if not (base / "monthly").exists():
        (base / "monthly" / "data").mkdir(parents=True)
        (base / "monthly" / "data" / "meta.json").write_text(json.dumps({"salt": lock["salt"], "iter": lock["iter"]}), encoding="utf-8")
        write_json(base / "monthly" / "data" / "manifest.json", {"months": [ym]})
        Y = rows("youtube")
        vid = lambda u: (re.search(r"(?:v=|shorts/)([\w-]{11})", u or "") or [None, None])[1]
        write_json(base / "monthly" / "data" / f"{ym}_ALL.json", {"month": ym, "team": [], "items": [
            {"id": vid(x["u"]) or str(i), "title": "[예시] " + str(x["t"]), "url": x["u"], "channel": x.get("s") or "예시 채널", "published": now[:10] + "T00:00:00Z",
             "thumb": x.get("img"), "views": 5000000 - i * 300000, "short": "/shorts/" in x["u"]} for i, x in enumerate(Y)]})
        write_json(base / "monthly" / "data" / "explain.json", {vid(x["u"]): {"ko": "[예시] 월별 설명 제목", "what": "[예시] 월별 세션 설명(무엇)", "why": "[예시] 왜 뜨나"} for x in Y if vid(x["u"])})
    for p in GUIDE_PAGES:
        f = base / p / "index.html"
        f.write_text(f.read_text(encoding="utf-8").replace('const COPY = "https://ghs-tracker.pages.dev/";', 'const COPY = "../mock_copy/";  // 로컬 예시 사본(MOCK_COPY)', 1), encoding="utf-8")
    print("예시 사본(로컬 미리보기 전용) 만듦: mock_copy/ · monthly/data/")


def main():
    access = os.environ.get("ACCESS_PATH", "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{20,}", access):
        sys.exit("ACCESS_PATH가 없거나 형식이 틀립니다(영문·숫자·-_ 20자 이상).")
    if OUT.exists():
        shutil.rmtree(OUT)
    base = OUT / access
    (base / "data").mkdir(parents=True)

    OUT.joinpath("_headers").write_text(HEADERS, encoding="utf-8")
    OUT.joinpath("robots.txt").write_text("User-agent: *\nDisallow: /\n", encoding="utf-8")
    for ic in ("favicon.ico", "favicon-32.png", "apple-touch-icon-180.png", "icon-192.png", "icon-512.png"):   # 사이트 아이콘(12/15 사용자) · 모든 페이지 head 가 루트 /favicon.ico 등을 가리킴
        shutil.copy(db.ROOT / "static" / ic, OUT / ic)
    shutil.copy(db.ROOT / "static" / "index.html", base / "index.html")
    # 🏠 브리프 · 중국 표지 그림(키워드 세션이 올린 공개 사본 · data/market/brief_thumbs/** · covers/**) → 비공개 경로 안 같은 자리
    for sub in ("brief_thumbs", "covers", "thumbs", "x_covers", "meme_thumbs"):  # thumbs = 목록 줄 썸네일(키워드 세션 thumbs_index.json · 12/8)
        src = MARKET / sub
        if src.is_dir():
            shutil.copytree(src, base / "data" / "market" / sub, ignore=shutil.ignore_patterns("*.json", "*.md", ".*"))
    write_guides(base)

    setup_encryption(base)
    write_root(access)
    conn = with_keyword_rank(db.connect(readonly=True))
    m = meta(conn)
    write_json(base / "data" / "meta.json", m)
    PB = platform_bundle(conn)
    write_json(base / "data" / "platform.json", PB, gz=True)  # 플랫폼 탭 2단계
    _view_coverage(PB)
    write_json(base / "data" / "cnx.json", _cn_explain(), gz=True)  # ◆ AI 설명 쪽(china/?v=<해시>)
    write_json(base / "data" / "mcharts.json", _music_charts(conn, _ytcharts()), gz=True)  # 🎵 음악 탭 ① 인기 음원(12/8 · 없으면 null → 화면 '준비 중')
    if os.environ.get("MOCK_COPY") == "1" and access.startswith("local-test"):  # 로컬 미리보기 전용 예시 사본(배포에선 안 돎)
        _mock_copy(base, platform_bundle(conn))
    count = 0
    for p in PLATFORMS:
        for date in m[p]["dates"]:
            for k in KINDS + (("week",) if p == "youtube" else ()):  # week = YouTube 최근 7일 누적 TOP(collect.py yt_week)
                for region in ["ALL"] + m[p]["regions"]:
                    write_json(base / "data" / p / k / date / f"{region}.json", trends(conn, p, k, date, region))
                    count += 1
    # 통합 시험판(v2): 암호화할 수 있을 때만 만든다(평문 데이터를 올리지 않음).
    if _KEY is not None:
        import gzip
        import build_v2
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        raw = json.dumps(build_v2.bundle(conn, m, trends), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        iv = os.urandom(12)
        blob = iv + AESGCM(_KEY).encrypt(iv, gzip.compress(raw, 9), None)
        (base / "data" / "v2.enc").write_text(base64.b64encode(blob).decode(), encoding="utf-8")
        (base / "v2").mkdir()
        shutil.copy(db.ROOT / "static" / "v2.html", base / "v2" / "index.html")
        print(f"통합 시험판 v2 생성: 데이터 {len(raw) // 1024}KB → 압축·암호화 {len(blob) // 1024}KB")
    else:
        print("통합 시험판 v2 는 건너뜀(SITE_PASSWORD 없음 - 평문으로는 만들지 않음)")
    conn.close()
    # 3단계(2026-12-08): 옛 주소에서 열면 새 주소로 옮긴다는 안내(루트 잠금 · 옛 첫 화면 · v2 · 안내 페이지)
    for page in [OUT / "index.html", base / "index.html", base / "v2" / "index.html"] + [base / g / "index.html" for g in GUIDE_PAGES]:
        if page.exists():
            add_moved(page)
    (db.ROOT / ".deploy_imgs.json").write_text(json.dumps({t: sorted(v) for t, v in IMG_REFS.items()}, ensure_ascii=False), encoding="utf-8")
    print(f"사이트 생성 완료: JSON {count}개 · 그림 참조 {sum(len(v) for v in IMG_REFS.values())}개")


if __name__ == "__main__":
    main()
