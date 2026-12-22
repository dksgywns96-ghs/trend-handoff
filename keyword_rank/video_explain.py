#!/usr/bin/env python3
"""YouTube · TikTok · Instagram · 🏠 영상 한국어 설명(총괄 지시 · 사용자 요청 2026-12-08).

대시보드 플랫폼 탭 · 🏠 의 영상 · 게시물을 누르면 뜨는 미리보기 창 아래 '한국어 설명' 자료를 만든다.
- 대상: 화면에 나오는 영상 줄(브리프 카드 · 대시보드 순위 · 바깥 순위 · 이번 달 누적). 새 주소만 · 이미 설명한 주소는 다시 안 함.
- 이미 모은 글자(제목 · 계정 · 숫자 · 어느 목록 몇 위)만 씀. YouTube API · Apify · 영상 페이지는 부르지 않음.
  claude 에는 웹 검색만 허락(모르는 밈 · 인물 풀이용) · 프롬프트에 영상 사이트는 열지 말라고 적음.
- 하루 새로 최대 1000개(12/22 상향) · 30개씩 묶어 이 맥의 `claude -p`(추가 요금 없음) · 설명 작업(trend-explain) 끝에 돈다.
- 우리 팀 영상(own · team 표시 · ghs 계정)은 뺀다.
- 결과: data/market/video_explain.json — 형식은 루트 `자료형식_data_market.md`.
  키 = sha1(주소 ? 앞)[:16], 단 YouTube /watch 는 `…/watch?v=<id>` 까지.
로그: keyword_rank/history/video_explain.log
"""
import hashlib
import json
import re
import sqlite3
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import china_explain as cx  # git · lock_wait 를 같이 씀

HERE = Path(__file__).resolve().parent
REPO = Path.home() / "trend-explain-repo"
MARKET_REL = "data/market"
OUT_REL = "data/market/video_explain.json"
LOG = HERE / "history" / "video_explain.log"
BATCH = 30
PARALLEL = 2  # 12/15 3 → 2(몰림 줄이기)
DAY_MAX = 1000  # 12/22 사용자 "상향" 승인 · 300→1000 · claude -p 라 추가 요금 0
KEEP_DAYS = 30
VIDEO_RE = re.compile(r"youtube\.com/(watch\?|shorts/)|youtu\.be/|tiktok\.com/@[^/]+/video/|instagram\.com/(p|reels?)/")
TEAM_RE = re.compile(r"^@?ghs", re.I)
GENRES = cx.GENRES
FIELDS = ("ko_title", "what", "why", "context", "genre")
PLAT = {"youtube": "YouTube", "tiktok": "TikTok", "instagram": "Instagram"}

PROMPT = """너는 한국 유튜브 · 틱톡 기획팀을 돕는 해외 트렌드 해설가야.
아래는 YouTube · TikTok · Instagram 인기 영상 목록에서 이미 모아 둔 글자(제목 · 계정 · 숫자 · 어느 목록 몇 위)야.
각 영상을 한국 기획자가 바로 이해하게 쉬운 한국어로 풀어 줘.

규칙
- youtube.com · youtu.be · tiktok.com · instagram.com 페이지나 영상 주소는 절대 열지 마.
- 모르는 용어 · 밈 · 인물 · 게임이 있으면 웹 검색은 해도 돼(다른 사이트만 · 꼭 필요할 때만).
- 지어내지 마. 제목만으로 알 수 없으면 그 칸에 '확실하지 않음' 이라고 써.
- 해시태그에 있는 말만으로 영상 내용을 쓰지 마(해시태그는 화면과 다를 수 있음). 확인 안 되는 이름 · 작품은 '확실하지 않음'.

칸(모두 한국어 · 따옴표 · 마크다운 없이)
- ko_title: 제목의 자연스러운 한국어 번역(60자 안 · 이미 한국어면 그대로 · 해시태그는 빼도 돼)
- what: 무슨 영상인지 1~2줄(제목 · 계정으로 짐작되는 만큼만)
- why: 왜 뜨는지 한 줄 · 주어진 숫자(조회 · 좋아요 · 순위 · 목록)를 근거로
- context: 밈 · 인물 · 노래 · 게임 · 용어 풀이(필요 없으면 빈칸)
- genre: {genres} 중 하나
  (AI = 생성형 AI로 만든 영상이거나 AI · 챗봇 · 모델 · 도구 · AI 로봇이 주제인 영상 · 게임 · 애니 같은 다른 장르와 겹치면 AI 가 분명할 때만 AI))

답은 JSON 배열만: [{{"i": 번호, "ko_title": "...", "what": "...", "why": "...", "context": "...", "genre": "..."}}]
i 는 그대로 돌려주고 모든 영상에 답해.

영상:
{items}
"""


def log(msg):
    LOG.parent.mkdir(exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n")


def key_src(url):
    """YouTube watch · youtu.be → https://www.youtube.com/watch?v=<id> (대시보드와 같은 규칙) · 나머지는 ? 앞."""
    u = str(url)
    base = u.split("?")[0]
    if base.endswith("/watch") and "youtube.com" in base:
        v = (parse_qs(urlsplit(u).query).get("v") or [""])[0]
        return f"https://www.youtube.com/watch?v={v}"
    m = re.match(r"https?://(?:www\.)?youtu\.be/([\w-]{11})", base)
    if m:
        return f"https://www.youtube.com/watch?v={m[1]}"
    return base


def key_of(url):
    return hashlib.sha1(key_src(url).encode()).hexdigest()[:16]


def _j(p, default=None):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return default


def _latest(market, pat):
    fs = sorted(market.glob(pat))
    return fs[-1] if fs else None


def collect(repo=REPO):
    """화면 영상 줄 → {키: 합친 줄}. 'brief' 값이 있으면 브리프 카드(먼저 설명)."""
    market = repo / MARKET_REL
    out = {}

    def add(url, plat, where, rank=None, brief=None, own=False, **kw):
        url = str(url or "")
        if not VIDEO_RE.search(url):
            return
        try:  # 광고 추정은 설명 대기열에 안 넣음(12/16 사용자 지시)
            import ad_filter
            if ad_filter.is_ad(url):
                return
        except Exception:  # noqa: BLE001
            pass
        acc = str(kw.get("account") or "")
        if own is True or str(own).lower() == "true" or TEAM_RE.match(acc):
            return
        k = key_of(url)
        m = out.setdefault(k, {"url": url, "platform": PLAT.get(plat, plat), "where": []})
        if brief is not None:
            m["brief"] = min(m.get("brief", 99), brief)
        try:
            r = int(rank)
            m["best_rank"] = min(m.get("best_rank", 999), r)
            where = f"{where} {r}위"
        except (TypeError, ValueError):
            pass
        if len(m["where"]) < 4 and where not in m["where"]:
            m["where"].append(where)
        for f, v in kw.items():
            if v not in (None, "", [], {}) and f not in m:
                m[f] = v if not isinstance(v, str) else v[:300]

    # 1) 이번 주 브리프 카드(YouTube · TikTok · Instagram 영상만)
    b = _j(_latest(market, "brief_2*.json") or "", {}) or {}
    n = 0
    for sec in b.get("sections") or []:
        for p in sec.get("platforms") or []:
            if p.get("platform") in PLAT:
                for it in p.get("items") or []:
                    n += 1
                    add(it.get("url"), p["platform"], f"이번 주 브리프 {sec.get('key', '')}", brief=n,
                        own=it.get("team"), title=it.get("title"), title_orig=it.get("title_orig"),
                        metric=f"{it.get('metric_label', '')} {it.get('metric', '')}".strip(), reason=it.get("why"))
                    for r in (it.get("rep") or [])[:3]:  # 카드를 누르면 보이는 대표 영상(IP 카드 등)도 설명 대상(12/14)
                        if isinstance(r, dict) and r.get("url") and r.get("url") != it.get("url"):
                            add(r.get("url"), p["platform"], f"이번 주 브리프 {sec.get('key', '')} 대표", brief=n,
                                title=r.get("title"), metric=str(r.get("views") or r.get("n") or "")[:40])
    # 1-2) 총괄 · 검사 직원이 화면 빌드로 찾은 설명 빈칸 목록(ops_check/기록/missing_expl_날짜.json · 12/15)
    mf = _latest(Path(__file__).resolve().parent.parent / "ops_check" / "기록", "missing_expl_2*.json")
    for k_, e_ in ((_j(mf, {}) or {}) if mf else {}).items():
        u_ = (e_ or {}).get("u") if isinstance(e_, dict) else None
        if u_:
            pl_ = "youtube" if "youtube.com" in u_ or "youtu.be" in u_ else "tiktok" if "tiktok.com" in u_ else "instagram" if "instagram.com" in u_ else None
            if pl_ in PLAT:
                add(u_, pl_, "설명 빈칸 목록", title=(e_ or {}).get("t"))
    # 2) 대시보드 순위(trends.db 가장 최근 날짜)
    db = repo / "data" / "trends.db"
    if db.exists():
        c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        for plat, kind in c.execute("select distinct platform, kind from items where kind != 'keyword'").fetchall():
            d = c.execute("select max(date) from items where platform=? and kind=?", (plat, kind)).fetchone()[0]
            if not d or d < (datetime.now() - timedelta(days=21)).strftime("%Y-%m-%d"):
                continue
            for region, rank, title, url, extra in c.execute(
                    "select region, rank, title, url, extra from items where platform=? and kind=? and date=?", (plat, kind, d)):
                try:
                    ex = json.loads(extra or "{}")
                except ValueError:
                    ex = {}
                add(url, plat, f"대시보드 {plat} {kind} {region}", rank, title=title,
                    account=ex.get("channel") or ex.get("author"), views=ex.get("views"), likes=ex.get("likes"),
                    posted=ex.get("published"), music=ex.get("music"))
        c.close()
    # 3) 바깥 순위(vosscore · buzzlytics) · Spytrend 릴스
    for src in ("vosscore", "buzzlytics"):
        seen = set()
        for f in sorted(market.glob(f"{src}_*_*_*.json"), reverse=True):
            m = re.match(rf"{src}_(\w+?)_(\w+?)_\d{{4}}-\d\d-\d\d\.json$", f.name)
            if not m or (m[1], m[2]) in seen:
                continue
            seen.add((m[1], m[2]))
            for it in (_j(f, {}) or {}).get("items") or []:
                add(it.get("url"), m[1], f"{src} {m[1]} {m[2]}", it.get("rank"), own=it.get("own"),
                    title=it.get("title"), account=it.get("account"), views=it.get("views"), likes=it.get("likes"),
                    comments=it.get("comments"), posted=it.get("posted"))
    sp = _j(_latest(market, "spytrend_2*.json") or "", {}) or {}
    for k in ("reels", "reels_kr"):
        for it in (sp.get(k) or {}).get("items") or []:
            add(it.get("url"), "instagram", f"Spytrend {k}", it.get("rank"), title=it.get("title") or it.get("card_title"),
                account=it.get("account"), views=it.get("views"), likes=it.get("likes"), posted=it.get("taken_at"),
                country=it.get("country"))
    # 4) 이번 달 누적(계정 추적에서 모은 것 · own 은 뺌)
    for plat in PLAT:
        f = _latest(market, f"month_{plat}_*.json")
        for it in ((_j(f, {}) or {}).get("videos") or {}).values() if f else []:
            add(it.get("url"), plat, f"이번 달 {plat}", own=it.get("own"), title=it.get("title"),
                account=it.get("account"), views=it.get("views"), likes=it.get("likes"), posted=it.get("posted"))
    # 5) 계정 추적 목록(이번 달 추천 · 월별 · 넓게 모으기 · 전체 기간 TOP · 12/14 사용자 지시) — 맥에 있는 보고서 · 내보내기 파일에서 읽음
    tr = repo.parent / "Downloads" / "트렌드 분석" / "account_tracker"
    if not tr.exists():
        tr = HERE.parent / "account_tracker"
    rep = _j(tr / "web" / "report.json", {}) or {}

    def tadd(plat, where, rows, **flag):
        for i, it in enumerate(rows if isinstance(rows, list) else [], 1):
            if not isinstance(it, dict) or not it.get("title"):
                continue
            tot = it.get("total") or it.get("views")
            add(it.get("url"), plat, where, i, own=it.get("own"), title=it.get("title"),
                account=it.get("channel") or it.get("author"), views=tot, likes=it.get("likes"),
                comments=it.get("comments"), posted=it.get("published"), **flag)
    for plat, rows in (rep.get("recs") or {}).items():
        if plat in PLAT:
            tadd(plat, f"계정 추적 이번 달 추천 {plat}", rows)
    for plat, months in ((rep.get("monthly") or {}).get("data") or {}).items():
        if plat in PLAT and isinstance(months, dict):
            for m in sorted(months, reverse=True)[:1]:
                tadd(plat, f"계정 추적 {m} 월별 TOP {plat}", months[m], monthly=True)
    for plat, months in ((rep.get("wide") or {}).get("data") or {}).items():
        if plat in PLAT and isinstance(months, dict):
            for m in sorted(months, reverse=True)[:3]:
                tadd(plat, f"계정 추적 넓게 모으기 {plat}", months[m], wide=True)
    at = _j(tr / "data" / "alltime_export.json", {}) or {}
    for plat, v in (at.get("platforms") or {}).items():
        if plat in PLAT:
            tadd(plat, f"계정 추적 전체 기간 TOP {plat}", (v or {}).get("items"))
    return {k: v for k, v in out.items() if v.get("title") or v.get("title_orig")}


def order(vids, keys):
    """브리프 카드 → 계정 추적 이번 달 추천 → 월별 TOP(12/19 검사 일감) → 넓게 모으기(12/20 검사 일감) → 순위 위쪽 → 나머지."""
    def tier(v):
        if any(w.startswith("계정 추적 이번 달 추천") for w in v.get("where") or []):
            return 1
        return 2 if v.get("monthly") else 3 if v.get("wide") else 4
    return sorted(keys, key=lambda k: (0, vids[k]["brief"]) if "brief" in vids[k]
                  else (tier(vids[k]), vids[k].get("best_rank", 999)))


def load(repo=REPO):
    d = _j(repo / OUT_REL, None)
    if isinstance(d, dict) and isinstance(d.get("items"), dict):
        d["items"] = {key_of(v.get("url") or k): v for k, v in d["items"].items()}  # 키 규칙이 바뀌어도 url 로 다시 맞춤
        return d
    return {"version": 1, "updated": "", "items": {}}


def _ask(batch):
    items = "\n".join(json.dumps({"i": i, **{k: v for k, v in b.items() if k not in ("url", "brief", "best_rank", "monthly", "wide")}},
                                 ensure_ascii=False) for i, b in enumerate(batch))
    prompt = PROMPT.format(genres=" / ".join(GENRES), items=items)
    with tempfile.TemporaryDirectory() as tmp:  # 상위 폴더 CLAUDE.md 를 읽지 않게 빈 폴더에서
        r = subprocess.run([cx.CLAUDE, "-p", "--model", cx.MODEL, "--tools", "WebSearch", "--allowedTools", "WebSearch",
                            "--strict-mcp-config", "--no-session-persistence", "--output-format", "json"],
                           input=prompt, capture_output=True, text=True, timeout=1500, cwd=tmp)
    if r.returncode:
        raise RuntimeError(f"claude 종료 코드 {r.returncode}")
    res = json.loads(r.stdout)
    if res.get("is_error"):
        raise RuntimeError("claude 오류")
    text, dec = res.get("result", ""), json.JSONDecoder()
    for m in re.finditer(r"\[", text):
        try:
            arr, _ = dec.raw_decode(text, m.start())
        except ValueError:
            continue
        if isinstance(arr, list) and any(isinstance(x, dict) for x in arr):
            out = {}
            for x in arr:
                try:
                    i = int(x.get("i"))
                except (TypeError, ValueError, AttributeError):
                    continue
                if not 0 <= i < len(batch):
                    continue
                e = {f: str(x.get(f) or "").strip()[:600] for f in FIELDS}
                if e["genre"] not in GENRES:
                    e["genre"] = "기타"
                if e["ko_title"] and e["what"]:
                    out[key_of(batch[i]["url"])] = e
            return out
    raise ValueError("claude 결과에서 JSON 을 찾지 못했어요.")


def run(repo=REPO, push=True, limit=None):
    """새 영상 설명 → 잠금 안에서 pull · 합치기 · commit · push. (새로 만든 수, 걸린 초)."""
    import fcntl
    rl = open(HERE / "history" / "video_explain.run.lock", "w")  # 같은 작업이 겹쳐 돌면 같은 영상을 두 번 묻기 때문
    try:
        fcntl.flock(rl, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        log("다른 설명 작업이 돌고 있어 이번엔 건너뜀")
        return 0, 0
    try:
        return _run(repo, push, limit)
    finally:
        rl.close()


def _run(repo, push, limit):
    t0 = time.time()
    vids = collect(repo)
    have = load(repo)["items"]
    today = datetime.now().strftime("%Y-%m-%d")
    used = sum(1 for v in have.values() if str(v.get("made_at", "")).startswith(today) and v.get("basis", "title") == "title")
    cap = max(0, DAY_MAX - used) if limit is None else limit
    todo = [vids[k] for k in order(vids, [k for k in vids if k not in have])][:cap]
    alias = {}  # 같은 YouTube 영상의 /shorts/ID ↔ watch?v=ID 는 설명을 두 키 다 둠(12/15 · 화면이 어느 주소로든 찾게)
    for k, v in vids.items():
        if k in have or v["platform"] != "youtube":
            continue
        m_ = re.search(r"youtube\.com/shorts/([\w-]{11})|youtube\.com/watch\?v=([\w-]{11})", v["url"])
        if m_:
            vid_ = m_[1] or m_[2]
            for other in (f"https://www.youtube.com/watch?v={vid_}", f"https://www.youtube.com/shorts/{vid_}"):
                ko = key_of(other)
                if ko != k and ko in have:
                    alias[k] = {**have[ko], "url": v["url"]}
                    break
    todo = [t for t in todo if key_of(t["url"]) not in alias]
    if not todo and not alias:
        return 0, 0
    log(f"영상 {len(vids)}개 · 설명 있음 {len([k for k in vids if k in have])} · 오늘 이미 {used} · 이번에 {len(todo)}")
    made = dict(alias)

    def one(b):
        for attempt in (1, 2):
            try:
                return _ask(b)
            except Exception as e:  # noqa: BLE001
                log(f"  묶음 실패({attempt}/2): {type(e).__name__}: {str(e)[:80]}")
        return {}
    with ThreadPoolExecutor(PARALLEL) as ex:
        for res in ex.map(one, [todo[i:i + BATCH] for i in range(0, len(todo), BATCH)]):
            now = datetime.now().isoformat(timespec="seconds")
            for k, e in res.items():
                made[k] = {"url": vids[k]["url"], "platform": vids[k]["platform"], **e, "made_at": now}
            log(f"  묶음 끝 · 지금까지 {len(made)}/{len(todo)}")
    if not made:
        log("새 설명 0개 · 쓰지 않음")
        return 0, round(time.time() - t0)
    lock = cx.lock_wait() if push else None
    if push and lock is None:
        log("잠금을 못 얻어 이번엔 못 올림(다음 실행 때 다시 만듦)")
        return 0, round(time.time() - t0)
    try:
        pull_ok = not push or cx.git(repo, "pull", "-q", "--rebase", "--autostash", "origin", "main").returncode == 0
        if not pull_ok:  # 연결이 끊겨도 만든 설명은 잃지 않게: 파일 · 커밋은 남기고 올리기만 다음으로(12/15)
            log("pull 실패 · 파일 · 커밋만 하고 올리기는 다음 올리기 때")
        cut = (datetime.now() - timedelta(days=KEEP_DAYS)).isoformat()
        items = {k: v for k, v in load(repo)["items"].items() if str(v.get("made_at", "")) >= cut}
        items.update(made)
        for v in items.values():  # '우리 팀 쓸 점'은 사용자 결정(12/8)으로 만들지 · 싣지 않음
            v.pop("team_hint", None)
        doc = {"version": 1, "updated": datetime.now().isoformat(timespec="seconds"), "items": items}
        out = repo / OUT_REL
        tmp = out.with_suffix(".tmp")
        tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        tmp.replace(out)
        took = round(time.time() - t0)
        if not push:
            log(f"새 설명 {len(made)}개 · 모두 {len(items)}개 · {took}초(올리지 않음)")
            return len(made), took
        cx.git(repo, "add", "--", OUT_REL)
        cx.git(repo, "commit", "-q", "-m", f"market: 영상 한국어 설명 {len(made)}개({datetime.now():%m-%d %H:%M})")
        for _ in range(3 if pull_ok else 0):
            if cx.git(repo, "push", "-q", "origin", "main").returncode == 0:
                log(f"올림 · 새 설명 {len(made)}개 · 모두 {len(items)}개 · {took}초")
                return len(made), took
            cx.git(repo, "pull", "-q", "--rebase", "origin", "main")
        log("push 실패 · 다음 올리기 때 같이(commit 은 남김)")
        return len(made), took
    finally:
        if lock:
            lock.close()


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true", help="올리지 않고 파일만")
    ap.add_argument("--count", action="store_true", help="대상 수만 보기(claude 안 부름)")
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()
    if a.count:
        v = collect()
        h = load()["items"]
        from collections import Counter
        print(len(v), "개 ·", Counter(x["platform"] for x in v.values()), "· 브리프", sum("brief" in x for x in v.values()),
              "· 설명 있음", sum(k in h for k in v))
    else:
        n, s = run(push=not a.dry, limit=a.limit)
        print(f"새 설명 {n}개 · {s}초")
