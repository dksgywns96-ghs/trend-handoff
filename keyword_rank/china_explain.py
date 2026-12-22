#!/usr/bin/env python3
"""빌리 · 도우인 영상 AI 설명(총괄 지시 · 사용자 요청 2026-12-08).

대시보드 ◆ 빌리·도우인 탭에서 영상을 누르면 나오는 'AI 설명' 쪽의 자료를 만든다.
- 대상: data/market 의 가장 최근 bilibili_ · douyin_ 파일에서 화면에 나오는 영상 줄 전부
  (bilibili.com/video · /bangumi · douyin.com/video 주소). 같은 주소는 한 번 · 이미 설명한 주소는 다시 안 함.
- 하루 새로 최대 300개 · 30개씩 묶어 이 맥의 `claude -p`(추가 요금 없음)에 물음.
- 이미 읽어 둔 글자(제목 · 원제 · 소개 · 태그 · 작성자 · 숫자)만 씀. 빌리빌리 · 도우인 API · 페이지는 새로 열지 않음
  (claude 에는 웹 검색만 허락 · 프롬프트에도 두 사이트는 열지 말라고 적음 · 모르면 '확실하지 않음').
- 결과: data/market/china_explain.json
  {"version":1, "updated":"…", "items": {키: {url, ko_title, ko_desc, what, why, context, genre, made_at}}}
  키 = sha1(물음표 앞 주소)[:16] (covers/<키>.jpg 와 같은 규칙). 30일 지난 것은 지움.
- claude 는 잠금 없이 돌리고, 쓰기 · commit · push 만 설명 작업과 같은 잠금 안에서 한다.
보통 market_upload.py 가 빌리 · 도우인 파일을 올린 바로 뒤에 부른다(caffeinate 안).
로그: keyword_rank/history/china_explain.log
"""
import fcntl
import hashlib
import json
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = Path.home() / "trend-explain-repo"
OUT_REL = "data/market/china_explain.json"
LOG = HERE / "history" / "china_explain.log"
CLAUDE = "/opt/homebrew/bin/claude"
MODEL = "sonnet"
BATCH = 30
PARALLEL = 2  # 12/15 3 → 2(몰림 줄이기)
DAY_MAX = 1000  # 12/8 총괄: 9시 읽기 뒤 30분 안에 새 줄 모두(빌리 · 도우인 하루 새 줄 약 400~600) · claude -p 비용 0
KEEP_DAYS = 30
URL_RE = re.compile(r"bilibili\.com/(video|bangumi)|douyin\.com/video")
HOT_RE = re.compile(r"douyin\.com/(hot/\d+|search/[^/?#]+)")  # 热点榜 검색 주소도(12/8 · 브리프 도우인 카드의 오래 가는 주소) · 도우인 热榜 검색어(브리프 밈 칸에 쓰인 것만 · kind=topic)
GENRES = ["게임", "애니·만화", "영화·드라마", "캐릭터·완구", "음악", "방송·스포츠", "AI", "기타"]
FIELDS = ("ko_title", "ko_desc", "what", "why", "context", "genre")
# 프롬프트에 넘길 칸(이미 읽어 둔 글자만)
PASS = ("heat_text", "title", "title_ko", "author", "field", "source", "rank", "partition", "tags", "hashtags", "reason", "desc",
        "description", "duration", "published", "posted", "views_text", "views", "plays", "danmaku_text", "likes_text",
        "likes", "coins_text", "favorites_text", "shares_text", "shares", "comments", "saves", "count_text",
        "episodes", "followers_text", "author_followers_text", "related")

PROMPT = """너는 한국 유튜브 · 틱톡 기획팀을 돕는 중국 트렌드 해설가야.
아래는 중국 빌리빌리 · 도우인 인기 영상 목록에서 이미 읽어 둔 글자(제목 · 소개 · 태그 · 작성자 · 숫자)야.
각 영상을 한국 기획자가 바로 이해하게 쉬운 한국어로 풀어 줘.

규칙
- 빌리빌리(bilibili.com · b23.tv) · 도우인(douyin.com · iesdouyin.com) 사이트나 그 API 는 절대 열지 마. 영상 주소도 열지 마.
- 모르는 용어 · 밈 · 인물이 있으면 웹 검색은 해도 돼(다른 사이트만 · 꼭 필요할 때만 · 영상마다 하지 말고 꼭 필요한 것만).
- 지어내지 마. 근거가 없으면 그 칸에 '확실하지 않음' 이라고 써.

칸(모두 한국어 · 따옴표 · 마크다운 없이)
- ko_title: 제목의 자연스러운 한국어 번역(60자 안)
- ko_desc: 원문 소개 · 태그를 한국어로(소개가 없으면 태그만 · 둘 다 없으면 빈칸 · 200자 안)
- what: 무슨 영상인지 2~3줄
- why: 왜 뜨는지 한 줄 · 주어진 숫자(조회 · 좋아요 · 탄막 · 순위 등)를 근거로
- context: 밈 · 인물 · 지역 · 용어 풀이(필요 없으면 빈칸)
- genre: {genres} 중 하나
  (AI = 생성형 AI로 만든 영상이거나 AI · 챗봇 · 모델 · 도구 · AI 로봇이 주제인 영상 · 게임 · 애니 같은 다른 장르와 겹치면 AI 가 분명할 때만 AI))

답은 JSON 배열만: [{{"i": 번호, "ko_title": "...", "ko_desc": "...", "what": "...", "why": "...", "context": "...", "genre": "..."}}]
i 는 그대로 돌려주고 모든 영상에 답해.

kind 가 "topic" 인 줄은 영상이 아니라 도우인 热榜(실시간 인기 검색어)야. 그 줄은 이렇게 써:
- what: 이 검색어가 무슨 화제인지 2~3줄 / why: 왜 뜨는지 한 줄(heat_text 熱度 숫자 · 순위 근거) /
  ko_desc: 빈칸

영상:
{items}
"""


def log(msg):
    line = f"{datetime.now():%F %T} {msg}"
    print(line, flush=True)
    LOG.parent.mkdir(exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def key_of(url):
    return hashlib.sha1(str(url).split("?")[0].encode()).hexdigest()[:16]


def _rows(x):
    if isinstance(x, dict):
        if isinstance(x.get("title"), str) and isinstance(x.get("url"), str) and (URL_RE.search(x["url"]) or HOT_RE.search(x["url"])):
            yield x
        for v in x.values():
            yield from _rows(v)
    elif isinstance(x, list):
        for v in x:
            yield from _rows(v)


def brief_urls(repo=REPO):
    """이번 주 브리프의 ◆(빌리 · 도우인) 카드 영상 주소(먼저 설명 · 총괄 12/8)."""
    fs = sorted((repo / "data" / "market").glob("brief_2*.json"))
    try:
        b = json.loads(fs[-1].read_text()) if fs else {}
    except (OSError, ValueError):
        return []
    out = []
    for sec in b.get("sections") or []:
        for p in sec.get("platforms") or []:
            if p.get("platform") == "china":
                out += [it["url"] for it in p.get("items") or [] if URL_RE.search(str(it.get("url") or ""))
                        or HOT_RE.search(str(it.get("url") or ""))]
    return out


def latest_videos(repo=REPO):
    """가장 최근 빌리 · 도우인 파일의 영상 줄 → {키: 합친 줄}(같은 주소의 여러 줄은 칸을 합침).
    브리프 ◆ 카드 영상은 지난 7일 파일에서도 찾아 넣는다."""
    out = {}
    want = {key_of(u) for u in brief_urls(repo)}
    for p in ("bilibili", "douyin"):
        fs = sorted(f for f in (repo / "data" / "market").glob(f"{p}_2*.json") if re.fullmatch(rf"{p}_\d{{4}}-\d\d-\d\d\.json", f.name))[-7:]
        for n, f in enumerate(reversed(fs)):  # 최신 파일 먼저(칸은 최신 것이 이김)
            try:
                obj = json.loads(f.read_text())
            except (OSError, ValueError):
                continue
            for r in _rows(obj):
                k = key_of(r["url"])
                if n and k not in want:
                    continue  # 지난 파일은 브리프 카드에 쓰인 것만(최신 파일은 热榜 화제까지 모두 · 12/8 총괄)
                m = out.setdefault(k, {"url": r["url"].split("?")[0], "platform": "빌리빌리" if p == "bilibili" else "도우인"})
                if HOT_RE.search(r["url"]):
                    m["kind"] = "topic"
                for fld in PASS:
                    v = r.get(fld)
                    if v in (None, "", [], {}) or fld in m:
                        continue
                    if fld == "related" and isinstance(v, list):
                        v = [str(x.get("title") if isinstance(x, dict) else x)[:40] for x in v[:5]]
                    m[fld] = v if not isinstance(v, str) else v[:400]
    try:  # ① TOP 전체 기간(alltime_bilibili.json · 12/8 밤) 줄도 같은 설명 길로
        al = json.loads((repo / "data" / "market" / "alltime_bilibili.json").read_text())
        for r in _rows(al):
            m = out.setdefault(key_of(r["url"]), {"url": r["url"].split("?")[0], "platform": "빌리빌리"})
            for fld in PASS:
                v = r.get(fld)
                if v not in (None, "", [], {}) and fld not in m:
                    m[fld] = v if not isinstance(v, str) else v[:400]
    except (OSError, ValueError):
        pass
    return out


def order(vids, keys, repo=REPO):
    """설명 순서: 브리프 ◆ 카드 영상 → ◆ 탭 ① 위쪽(순위 작은 것) → 나머지."""
    first = {key_of(u): i for i, u in enumerate(brief_urls(repo))}

    def rk(k):
        try:
            return int(vids[k].get("rank") or 999)
        except (TypeError, ValueError):
            return 999
    return sorted(keys, key=lambda k: (0, first[k]) if k in first else (1, rk(k)))


def load(repo=REPO):
    try:
        d = json.loads((repo / OUT_REL).read_text())
        if isinstance(d.get("items"), dict):
            return d
    except (OSError, ValueError):
        pass
    return {"version": 1, "updated": "", "items": {}}


def _ask(batch):
    items = "\n".join(json.dumps({"i": i, **{k: v for k, v in b.items() if k != "url"}}, ensure_ascii=False)
                      for i, b in enumerate(batch))
    prompt = PROMPT.format(genres=" / ".join(GENRES), items=items)
    with tempfile.TemporaryDirectory() as tmp:  # 상위 폴더 CLAUDE.md 를 읽지 않게 빈 폴더에서
        r = subprocess.run([CLAUDE, "-p", "--model", MODEL, "--tools", "WebSearch", "--allowedTools", "WebSearch",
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


def git(repo, *a):
    return subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True, timeout=300)


def lock_wait(max_s=3600):
    lock = open(HERE / "history" / ".explain_job.lock", "w")
    t0 = time.time()
    while True:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return lock
        except OSError:
            if time.time() - t0 > max_s:
                lock.close()
                return None
            time.sleep(20)


def run(repo=REPO, push=True, limit=None):
    """새 영상 설명 → 잠금 안에서 pull · 합치기 · commit · push. (새로 만든 수, 걸린 초) 돌려줌."""
    t0 = time.time()
    vids = latest_videos(repo)
    have = load(repo)["items"]
    today = datetime.now().strftime("%Y-%m-%d")
    used = sum(1 for v in have.values() if str(v.get("made_at", "")).startswith(today))
    todo = [vids[k] for k in order(vids, [k for k in vids if k not in have], repo)]
    cap = max(0, DAY_MAX - used) if limit is None else limit
    todo = todo[:cap]
    if not todo:
        return 0, 0
    log(f"영상 {len(vids)}개 · 설명 있음 {len([k for k in vids if k in have])} · 오늘 이미 {used} · 이번에 {len(todo)}")
    made = {}
    batches = [todo[i:i + BATCH] for i in range(0, len(todo), BATCH)]

    def one(b):
        for attempt in (1, 2):
            try:
                return _ask(b)
            except Exception as e:  # noqa: BLE001
                log(f"  묶음 실패({attempt}/2): {type(e).__name__}: {str(e)[:80]}")
        return {}
    with ThreadPoolExecutor(PARALLEL) as ex:
        for res in ex.map(one, batches):
            now = datetime.now().isoformat(timespec="seconds")
            for k, e in res.items():
                e["url"] = vids[k]["url"]
                if vids[k].get("kind") == "topic":
                    e["kind"] = "topic"
                e["made_at"] = now
                made[k] = e
            log(f"  묶음 끝 · 지금까지 {len(made)}/{len(todo)}")
    if not made:
        log("새 설명 0개 · 쓰지 않음")
        return 0, round(time.time() - t0)
    lock = lock_wait() if push else None
    if push and lock is None:
        log("잠금을 못 얻어 이번엔 못 올림(다음 실행 때 다시 만듦)")
        return 0, round(time.time() - t0)
    try:
        if push and git(repo, "pull", "-q", "--rebase", "--autostash", "origin", "main").returncode:
            log("pull 실패 · 이번엔 못 올림")
            return 0, round(time.time() - t0)
        doc = load(repo)
        cut = (datetime.now() - timedelta(days=KEEP_DAYS)).isoformat()
        items = {k: v for k, v in doc["items"].items() if str(v.get("made_at", "")) >= cut}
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
        git(repo, "add", "--", OUT_REL)
        git(repo, "commit", "-q", "-m", f"market: 빌리·도우인 AI 설명 {len(made)}개({datetime.now():%m-%d %H:%M})")
        for _ in range(3):
            if git(repo, "push", "-q", "origin", "main").returncode == 0:
                log(f"올림 · 새 설명 {len(made)}개 · 모두 {len(items)}개 · {took}초")
                return len(made), took
            git(repo, "pull", "-q", "--rebase", "origin", "main")
        log("push 실패 · 다음 올리기 때 같이(commit 은 남김)")
        return len(made), took
    finally:
        if lock:
            lock.close()


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true", help="올리지 않고 파일만")
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()
    n, s = run(push=not a.dry, limit=a.limit)
    print(f"새 설명 {n}개 · {s}초")
