#!/usr/bin/env python3
"""주간 기획 브리프 · 매주 월 10:00 (launchd com.ghs.weekly-brief) · 맥 전용.

이미 모은 자료만 읽어서(고치지 않음) 기획 회의용 한 장을 만든다.
- 계정 추적 `account_tracker/data/tracker.db`: 경쟁 · 우리 채널의 평소의 N배 영상, 이번 달 TOP, 팔로잉 TikTok 해시태그 신호
- 대시보드 `~/trend-explain-repo/data/trends.db` + `music_mood.json`: 최근 7일 음원(분위기 꼬리표)
- 키워드 랭킹 자료(같은 저장소 data/): 키워드 · AI 설명 · 유행 IP · Roblox 게임 · 교차 검증
- 월별 인기 영상 `youtube_monthly/cache/*_ganim.v2.json`: 게임 · 애니 TOP 변화
글은 이 맥의 `claude -p` 가 쓴다(추가 요금 없음 · API 0). 결과: `weekly_brief/latest.md` + `YYYY-MM-DD.md`(git 밖).
실패하면 지난 latest.md 를 그대로 둔다. 팀 자료가 있으니 공개 저장소 · 외부 서버에 올리지 않는다.
"""
import argparse
import fcntl
import json
import re
import sqlite3
import statistics
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUT = ROOT / "weekly_brief"
REPO = Path.home() / "trend-explain-repo"
TRACKER = ROOT / "account_tracker" / "data" / "tracker.db"
MONTHLY = ROOT / "youtube_monthly" / "cache"
CLAUDE = "/opt/homebrew/bin/claude"
MODEL = "sonnet"
NONE = "아직 없음"
GENERIC = {"fyp", "foryou", "foryoupage", "fy", "fypシ", "viral", "trending", "tiktok", "xyzbca", "parati", "explore", "capcut"}


def ro(path):
    c = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10)
    c.row_factory = sqlite3.Row
    return c


def jload(p):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return None


def yt_url(vid, short):
    return f"https://www.youtube.com/{'shorts/' if short else 'watch?v='}{vid}"


# ---------- 계정 추적 ----------
def tracker(today):
    if not TRACKER.exists():
        return {"상태": NONE}
    c = ro(TRACKER)
    out = {}
    rows = c.execute("""
        select v.video_id, v.channel_id, v.title, v.published, v.is_short, ch.title as chan, ch.own,
               (select views from video_daily d where d.video_id=v.video_id order by date desc limit 1) as views
        from videos v join channels ch on ch.channel_id=v.channel_id
        where ch.active=1 and coalesce(v.live,0)=0""").fetchall()
    by_ch = defaultdict(list)
    for r in rows:
        if r["views"] is not None:
            by_ch[r["channel_id"]].append(r)
    since = (today - timedelta(days=14)).isoformat()
    spikes = []
    for ch, vs in by_ch.items():
        if len(vs) < 6:
            continue
        med = statistics.median(v["views"] for v in vs)
        if med < 1000:
            continue
        for v in vs:
            if (v["published"] or "") >= since and v["views"] >= 3 * med:
                spikes.append({"채널": v["chan"], "우리팀": bool(v["own"]), "제목": v["title"], "조회수": v["views"],
                               "평소의_배수": round(v["views"] / med, 1), "올린날": (v["published"] or "")[:10],
                               "링크": yt_url(v["video_id"], v["is_short"])})
    spikes.sort(key=lambda x: -x["평소의_배수"])
    out["YouTube_평소의_N배(최근14일)"] = spikes[:10] or NONE
    month = today.strftime("%Y-%m")
    top = sorted((r for r in rows if r["views"] and (r["published"] or "").startswith(month)), key=lambda r: -r["views"])
    out["YouTube_이번달_TOP"] = [{"채널": r["chan"], "우리팀": bool(r["own"]), "제목": r["title"], "조회수": r["views"],
                                  "링크": yt_url(r["video_id"], r["is_short"])} for r in top[:8]] or NONE

    # TikTok: 평소의 N배 + 팔로잉 계정들이 이번 주 많이 쓴 해시태그(지난주와 비교)
    tt = c.execute("""
        select t.video_id, t.handle, t.title, t.published, t.url, a.own,
               (select views from tt_video_daily d where d.video_id=t.video_id order by date desc limit 1) as views
        from tt_videos t join tt_accounts a on a.handle=t.handle where a.active=1""").fetchall()
    by_h = defaultdict(list)
    for r in tt:
        if r["views"] is not None:
            by_h[r["handle"]].append(r)
    tsp = []
    for h, vs in by_h.items():
        if len(vs) < 6:
            continue
        med = statistics.median(v["views"] for v in vs)
        if med < 1000:
            continue
        for v in vs:
            if (v["published"] or "") >= since and v["views"] >= 3 * med:
                tsp.append({"계정": h, "우리팀": bool(v["own"]), "제목": (v["title"] or "")[:80], "조회수": v["views"],
                            "평소의_배수": round(v["views"] / med, 1), "링크": v["url"]})
    tsp.sort(key=lambda x: -x["평소의_배수"])
    out["TikTok_평소의_N배(최근14일)"] = tsp[:8] or NONE
    w1, w2 = (today - timedelta(days=7)).isoformat(), (today - timedelta(days=14)).isoformat()
    now, prev = defaultdict(set), defaultdict(set)
    for r in tt:
        p = r["published"] or ""
        for tag in {t.lower() for t in re.findall(r"#(\w+)", r["title"] or "")} - GENERIC:
            if p >= w1:
                now[tag].add(r["handle"])
            elif p >= w2:
                prev[tag].add(r["handle"])
    sig = [{"해시태그": "#" + t, "이번주_계정수": len(a), "지난주_계정수": len(prev.get(t, ())),
            "링크": f"https://www.tiktok.com/tag/{t}"}
           for t, a in now.items() if len(a) >= 3 and len(a) >= 2 * max(1, len(prev.get(t, ())))]
    sig.sort(key=lambda x: -x["이번주_계정수"])
    out["TikTok_팔로잉_해시태그_신호"] = sig[:10] or NONE
    c.close()
    return out


# ---------- 대시보드 음원 ----------
def music(today):
    db = REPO / "data" / "trends.db"
    if not db.exists():
        return NONE
    mood = jload(REPO / "data" / "music_mood.json") or {}
    songs, ids = mood.get("songs") or {}, mood.get("ids") or {}
    c = ro(db)
    rows = c.execute("""select region, rank, external_id, title, url, extra, date from items
                        where kind='sound' and date >= ? order by date desc, region, rank""",
                     ((today - timedelta(days=7)).isoformat(),)).fetchall()
    if not rows:  # 음원은 매주 월요일 수집이라 7일 안에 없으면 가장 최근 수집 날짜
        last = c.execute("select max(date) from items where kind='sound'").fetchone()[0]
        rows = c.execute("""select region, rank, external_id, title, url, extra, date from items
                            where kind='sound' and date=? order by region, rank""", (last,)).fetchall() if last else []
    c.close()
    out, seen = [], set()
    for r in rows:
        if r["external_id"] in seen:
            continue
        seen.add(r["external_id"])
        try:
            ex = json.loads(r["extra"] or "{}")
        except ValueError:
            ex = {}
        m = songs.get(ids.get(r["external_id"], ""), {})
        out.append({"나라": r["region"], "순위": r["rank"], "곡": r["title"], "가수": ex.get("artist"),
                    "분위기": m.get("mood"), "우리팀_레퍼런스곡": bool(m.get("team_match")), "날짜": r["date"],
                    "링크": r["url"]})
    tagged = [x for x in out if x["분위기"] or x["우리팀_레퍼런스곡"]]
    return {"분위기_꼬리표_곡": tagged[:20] or NONE, "나라별_1~3위": [x for x in out if x["순위"] <= 3][:15] or NONE}


# ---------- 키워드 랭킹 ----------
def keywords():
    d = REPO / "data"
    out = {}
    h = jload(d / "keyword_rank" / "history.json") or {}
    ex = jload(d / "explain.json") or {}
    snap = (h.get("snapshots") or [None])[-1]
    if snap:
        kw = []
        for lk, items in (snap.get("lists") or {}).items():
            for it in items[:6]:
                e = ex.get(it.get("key")) or {}
                kw.append({"목록": lk, "순위": it.get("rank"), "키워드": it.get("title"), "뜻": e.get("ko") or e.get("summary"),
                           "링크": it.get("url")})
        out["키워드_순위(" + snap.get("at", "")[:10] + ")"] = kw
    ip = jload(d / "ip_explain.json") or {}
    items = sorted((ip.get("items") or {}).items(), key=lambda kv: kv[1].get("rank") or 99)
    out["유행_IP"] = [{"IP": k, "분류": v.get("cat"), "왜": v.get("why"), "언제": v.get("when"), "아이디어": v.get("idea"),
                     "근거": v.get("seen_in"), "링크": [t.get("url") for t in (v.get("videos") or [])][:2] or
                     [f"https://www.tiktok.com/tag/{t['tag'].lstrip('#')}" for t in (v.get("tags") or []) if t.get("tag")][:1]}
                    for k, v in items[:8]] or NONE
    rb = jload(d / "roblox_trend.json") or {}
    out["Roblox_게임(우리_자료)"] = [{"게임": x.get("name"), "언급": x.get("mentions"), "지난번": x.get("prev_mentions"),
                                   "흐름": x.get("trend"), "예시": [(v.get("title"), v.get("url")) for v in (x.get("videos") or [])[:2]]}
                                  for x in (rb.get("items") or [])[:10]] or NONE
    cc = {}
    for f in sorted((d / "crosscheck").glob("*.json")):
        j = jload(f) or {}
        if j.get("items"):
            cc[j.get("label") or f.stem] = [(x.get("rank"), x.get("name") or x.get("title"), x.get("url")) for x in j["items"][:5]]
    out["교차_검증"] = cc or NONE
    return out


# ---------- 월별 게임 · 애니 TOP ----------
def monthly(today):
    cur = today.strftime("%Y-%m")
    prev = (today.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    out = {}
    for region in ("ALL", "KR", "US", "JP"):
        a = jload(MONTHLY / f"{cur}_{region}_ganim.v2.json")
        b = jload(MONTHLY / f"{prev}_{region}_ganim.v2.json")
        if not a:
            continue
        before = {x.get("id"): i + 1 for i, x in enumerate((b or {}).get("items") or [])}
        rows = []
        for i, x in enumerate((a.get("items") or [])[:10]):
            p = before.get(x.get("id"))
            rows.append({"순위": i + 1, "지난달": p or "새로", "제목": (x.get("title") or "")[:70], "채널": x.get("channel"),
                         "조회수": x.get("views"), "링크": x.get("url")})
        out[region] = rows
    return out or NONE


PROMPT = """너는 Roblox 애니메이션 쇼츠 채널(스토리형 · 반전 · 밈) 기획팀의 리서처야. 아래 '이번 주 자료'만 보고
월요일 기획 회의용 한 장 브리프를 한국어 마크다운으로 써.

규칙
- 쉬운 한국어. 짧은 문장. 전문 용어 대신 풀어서. 영어는 곡명 · 게임명 · 해시태그만.
- 자료에 있는 사실과 링크만 써. 링크는 자료에 있는 주소를 그대로 [이름](주소) 로. 없는 숫자 · 주소를 지어내지 마.
- '우리팀: true' 인 항목은 '우리 팀'이라고 표시해서 다른 채널과 비교해.
- 값이 "아직 없음"이거나 비어 있으면 그 칸에 "아직 없음" 한 줄만 써.
- 전체 길이는 A4 한 장 정도(대략 60줄 안).

형식(제목 그대로)
# 주간 기획 브리프 · {date}
> 한 줄 요약(이번 주 가장 중요한 것 1~2가지)
## 1. 우리 분야 유행
## 2. 뜨는 게임 · 애니 IP
## 3. 경쟁 채널 '평소의 N배' 영상
## 4. 뜨는 음원 (분위기 꼬리표)
## 5. 월별 게임 · 애니 TOP 변화
## 6. 기획 아이디어 후보 3개
(각 후보: 제목 한 줄 · 왜 지금(근거 링크 1~2개) · 어떻게(Roblox 애니 쇼츠로 30초 구성 한 줄))

이번 주 자료(JSON):
{facts}
"""


def ask(prompt):
    with tempfile.TemporaryDirectory() as tmp:  # 상위 폴더 CLAUDE.md 를 읽지 않게 빈 폴더에서
        r = subprocess.run([CLAUDE, "-p", "--model", MODEL, "--tools", "", "--strict-mcp-config",
                            "--no-session-persistence", "--output-format", "json"],
                           input=prompt, capture_output=True, text=True, timeout=1500, cwd=tmp)
    if r.returncode:
        raise RuntimeError(f"claude 종료 코드 {r.returncode}")
    res = json.loads(r.stdout)
    if res.get("is_error"):
        raise RuntimeError("claude 오류")
    text = (res.get("result") or "").strip()
    i = text.find("# 주간 기획 브리프")
    if i < 0:
        raise ValueError("브리프 형식이 아니에요")
    return text[i:].strip()


def safe(fn, *a):
    try:
        return fn(*a)
    except Exception as e:  # noqa: BLE001  한 자료가 깨져도 나머지로 만든다
        return f"{NONE}(읽기 오류 {type(e).__name__})"


def refresh_repo():
    """대시보드 저장소를 최신으로(월 09:15 음원 수집 반영) · 설명 작업과 겹치지 않게 같은 잠금 · 실패해도 계속."""
    try:
        with open(HERE / "history" / ".explain_job.lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            subprocess.run(["git", "-C", str(REPO), "pull", "-q", "--rebase", "origin", "main"],
                           capture_output=True, timeout=180)
    except (OSError, subprocess.TimeoutExpired):
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--facts-only", action="store_true", help="자료만 모아 보여 주고 글은 안 씀")
    args = ap.parse_args()
    today = date.today()
    if not args.facts_only:
        refresh_repo()
    facts = {"오늘": today.isoformat(), "계정_추적": safe(tracker, today), "음원": safe(music, today),
             "키워드_랭킹": safe(keywords), "월별_게임애니_TOP": safe(monthly, today)}
    blob = json.dumps(facts, ensure_ascii=False, default=str)
    if args.facts_only:
        print(json.dumps(facts, ensure_ascii=False, indent=1, default=str))
        return 0
    try:
        md = ask(PROMPT.format(date=today.isoformat(), facts=blob))
    except Exception as e:  # noqa: BLE001
        print(f"주간 브리프 실패 · 지난 latest.md 그대로: {type(e).__name__} {str(e)[:120]}")
        return 1
    md += f"\n\n---\n<sub>{datetime.now():%Y-%m-%d %H:%M} 자동 작성 · 자료: 계정 추적 · 대시보드 음원 · 키워드 랭킹 · 월별 인기 영상 · 맥 Claude(비용 0)</sub>\n"
    OUT.mkdir(exist_ok=True)
    (OUT / f"{today.isoformat()}.md").write_text(md)
    tmp = OUT / ".latest.tmp"
    tmp.write_text(md)
    tmp.replace(OUT / "latest.md")
    print(f"주간 브리프 완료: weekly_brief/{today.isoformat()}.md · {len(md.splitlines())}줄")
    return 0


if __name__ == "__main__":
    sys.exit(main())
