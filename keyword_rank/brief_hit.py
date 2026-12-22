#!/usr/bin/env python3
"""브리프 적중 점검(주 1회 · 총괄 결정 2026-12-08).

지난주 주간 브리프(공개 사본 data/market/brief_YYYY-MM-DD.json)의 카드가
 ① 이번 주에도 순위에 남았나(맞힘) — 지난 7일 순위 자료(trends.db · 키워드 랭킹 · 유행 IP · 바깥 순위 · 이번 달 누적 · 새 브리프)에서 찾음
 ② 우리 팀이 그 주제로 실제 올렸나 — 계정 추적 DB 의 우리 팀(own) 영상 제목 · 태그(브리프 날짜부터 7일 · IP · 밈 · 음원 칸만)
를 세어 `ops_check/개선제안/브리프적중_YYYY-MM-DD.md` 에 남긴다.
- 팀 자료는 맥 안에서만 읽음 · 파일에는 숫자와 (공개) 카드 이름만 적고 팀 영상 제목은 적지 않음.
- 비용 0 · API 0 · claude 안 부름. 비교할 지난 브리프가 없으면 그 한 줄만 남기고 끝.
- launchd `com.ghs.brief-hit`(월 10:00 · ops_check/catchup.py 로 감쌈).
"""
import argparse
import json
import re
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path

import china_explain as cx
import video_explain as ve

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
REPO = Path.home() / "trend-explain-repo"
MARKET = REPO / "data" / "market"
TRACKER = ROOT / "account_tracker" / "data" / "tracker.db"
OUT_DIR = ROOT / "ops_check" / "개선제안"
SEC = {"videos": "영상", "ip": "IP", "memes": "밈", "sounds": "음원"}
GENERIC = {"funny", "meme", "memes", "edit", "viral", "trend", "trending", "shorts", "music", "animation", "anime", "cartoon"}


def norm(s):
    return re.sub(r"[^0-9a-z぀-ヿ㐀-鿿가-힣]", "", str(s or "").lower())


def terms(sec, it):
    """카드 → 찾을 낱말(정규화 · 4자 이상 · 너무 흔한 말 빼고)."""
    out = []
    for raw in (it.get("title"), it.get("title_orig")):
        if not raw or raw == "None":
            continue
        s = str(raw)
        if sec == "sounds":
            s = re.split(r"\s+[—–-]\s+|\(feat", s, flags=re.I)[0]
        s = re.sub(r"\(.*?\)", "", s)  # '#태그 (한국어 풀이)' → '#태그'
        n = norm(s)
        if len(n) >= 4 and n not in GENERIC:
            out.append(n)
    return list(dict.fromkeys(out))


def load_brief(d):
    p = MARKET / f"brief_{d}.json"
    return json.loads(p.read_text()) if p.exists() else None


def pick_last(today):
    """오늘 기준 5~13일 전 브리프(지난주 것)."""
    best = None
    for f in sorted(MARKET.glob("brief_2*.json")):
        d = f.stem.split("_")[1]
        try:
            dd = date.fromisoformat(d)
        except ValueError:
            continue
        if 5 <= (today - dd).days <= 13:
            best = d
    return best


def this_week(today, new_brief):
    """이번 주(지난 7일) 순위 자료 → (주소 키 집합, 글자 덩어리)."""
    since = (today - timedelta(days=7)).isoformat()
    keys, texts = set(), []

    def add(url=None, *txt):
        if url:
            keys.add(ve.key_of(url))
        texts.extend(norm(t) for t in txt if t)
    db = REPO / "data" / "trends.db"
    if db.exists():
        c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        for title, url, extra in c.execute("select title, url, extra from items where date>=? and date<=?",
                                           (since, today.isoformat())):
            try:
                ex = json.loads(extra or "{}")
            except ValueError:
                ex = {}
            add(url, title, ex.get("music"), ex.get("artist"))
        c.close()
    try:
        h = json.loads((REPO / "data" / "keyword_rank" / "history.json").read_text())
    except (OSError, ValueError):
        h = {}
    for snap in (h.get("snapshots") or []) + (h.get("ip") or []):
        if str(snap.get("at", ""))[:10] < since:
            continue
        for items in (snap.get("lists") or {}).values():
            for it in items:
                add(it.get("url"), it.get("title"), it.get("key"))
    for f in MARKET.glob("*_*.json"):
        m = re.match(r"(vosscore|buzzlytics)_.*_(\d{4}-\d\d-\d\d)\.json$", f.name)
        if m and m[2] >= since:
            for it in (json.loads(f.read_text()).get("items") or []):
                add(it.get("url"), it.get("title"))
    for pre in ("bilibili", "douyin"):
        for f in MARKET.glob(f"{pre}_*.json"):
            if f.stem.split("_")[-1] >= since:
                for r in cx._rows(json.loads(f.read_text())):
                    add(r.get("url"), r.get("title"), r.get("title_ko"))
    for f in MARKET.glob("month_*_*.json"):
        for it in ((json.loads(f.read_text()).get("videos") or {}).values()):
            if str(it.get("last_seen", ""))[:10] >= since:
                add(it.get("url"), it.get("title"))
    for sec in (new_brief or {}).get("sections") or []:
        for p in sec.get("platforms") or []:
            for it in p.get("items") or []:
                add(it.get("url"), it.get("title"), it.get("title_orig"))
    return keys, "\n".join(texts)


def team_text(start, end):
    """우리 팀(own) 영상 제목 · 태그(브리프 날짜 ~ 7일 뒤) → 정규화 글자 목록. 맥 안에서만."""
    if not TRACKER.exists():
        return None
    c = sqlite3.connect(f"file:{TRACKER}?mode=ro", uri=True)
    a, b = start.isoformat(), (end + timedelta(days=1)).isoformat()
    rows = []
    for q in ("select v.title, v.tags from videos v join channels c on c.channel_id=v.channel_id where c.own=1 and v.published>=? and v.published<?",
              "select v.title, '' from tt_videos v join tt_accounts a on a.handle=v.handle where a.own=1 and v.published>=? and v.published<?",
              "select m.caption, '' from ig_media m join ig_accounts a on a.handle=m.handle where a.own=1 and m.published>=? and m.published<?"):
        try:
            rows += c.execute(q, (a, b)).fetchall()
        except sqlite3.Error:
            pass
    c.close()
    return [norm(f"{t} {g}") for t, g in rows]


def run(today=None, brief=None, out_dir=OUT_DIR, pull=True):
    today = today or date.today()
    if pull:
        lock = cx.lock_wait(600)
        if lock:
            try:
                cx.git(REPO, "pull", "-q", "--rebase", "--autostash", "origin", "main")
            finally:
                lock.close()
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"브리프적중_{today.isoformat()}.md"
    last = brief or pick_last(today)
    b = load_brief(last) if last else None
    if not b:
        out.write_text(f"- {today} · 비교할 지난주 브리프가 없어요(공개 사본 brief_*.json 이 5~13일 전 것 없음).\n", encoding="utf-8")
        return out
    nb = None
    for f in sorted(MARKET.glob("brief_2*.json")):
        if f.stem.split("_")[1] > last:
            nb = json.loads(f.read_text())
    keys, blob = this_week(today, nb)
    bday = date.fromisoformat(last)
    team = team_text(bday, bday + timedelta(days=7))
    stat, hits, used, rows = {}, [], [], []
    for sec in b.get("sections") or []:
        k = sec.get("key")
        if k not in SEC:
            continue
        for p in sec.get("platforms") or []:
            for it in p.get("items") or []:
                if str(it.get("team")).lower() == "true":
                    continue
                ts = terms(k, it)
                url = it.get("url")
                if k == "videos":
                    hit = bool(url and ve.key_of(url) in keys)
                else:
                    hit = any(t in blob for t in ts) or bool(url and ve.key_of(url) in keys)
                use = None
                if k != "videos" and team is not None:
                    use = any(t in x for t in ts for x in team)
                s = stat.setdefault(k, [0, 0, 0, 0])  # 카드 · 맞힘 · 팀 확인 대상 · 팀 사용
                s[0] += 1
                s[1] += hit
                if use is not None:
                    s[2] += 1
                    s[3] += use
                name = f"{SEC[k]}·{p.get('platform')}·{it.get('title')}"
                rows.append(f"| {SEC[k]} | {p.get('platform')} | {it.get('title')} | {'✅' if hit else '—'} | "
                            f"{'' if use is None else ('✅' if use else '—')} |")
                (hits.append(name) if hit else None)
                (used.append(name) if use else None)
    n = sum(s[0] for s in stat.values())
    h = sum(s[1] for s in stat.values())
    m = sum(s[2] for s in stat.values())
    u = sum(s[3] for s in stat.values())
    per = " · ".join(f"{SEC[k]} {s[1]}/{s[0]}" for k, s in stat.items())
    team_part = (f"우리 팀이 그 주제로 올림 {u}/{m}(IP · 밈 · 음원 칸)" if team is not None
                 else "우리 팀 사용은 계정 추적 DB 가 없어 못 셈")
    line = (f"- {today} · 지난주 브리프({last}) 카드 {n}개 · 이번 주에도 순위에 남음 {h}/{n}({per}) · {team_part}"
            f"{' · 팀 영상 ' + str(len(team)) + '개 비교' if team is not None else ''}")
    body = [line, "", "| 칸 | 플랫폼 | 카드 | 이번 주에도 순위 | 우리 팀이 올림 |", "|---|---|---|---|---|", *rows, "",
            "- 맞힘 = 지난 7일 순위 자료(대시보드 · 키워드 랭킹 · 유행 IP · 바깥 순위 · 이번 달 누적 · 새 브리프)에 같은 영상 주소 · 같은 이름이 다시 나옴.",
            "- 우리 팀이 올림 = 브리프 날짜부터 7일 안 우리 팀 영상 제목 · 태그에 카드 이름이 들어 있음(영상 칸은 세지 않음 · 팀 영상 제목은 여기 적지 않음).",
            "- 만든 곳: keyword_rank/brief_hit.py(월 10:00 · 비용 0)."]
    out.write_text("\n".join(body) + "\n", encoding="utf-8")
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--today", help="YYYY-MM-DD(시험용)")
    ap.add_argument("--brief", help="비교할 브리프 날짜(시험용)")
    ap.add_argument("--out", help="결과 폴더(시험용)")
    ap.add_argument("--no-pull", action="store_true")
    a = ap.parse_args()
    p = run(today=date.fromisoformat(a.today) if a.today else None, brief=a.brief,
            out_dir=Path(a.out) if a.out else OUT_DIR, pull=not a.no_pull)
    print(p.read_text().splitlines()[0])
