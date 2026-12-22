#!/usr/bin/env python3
"""Roblox 게임 트렌드: 우리가 이미 모은 자료만 읽어서 게임별 등장 수를 센다 → data/roblox_trend.json

    python3 roblox_trend.py
    python3 roblox_trend.py --export-tracker <tracker.db>   # 맥: 계정 추적의 Roblox 영상만 data/roblox_tracker_rows.json 으로
    python3 roblox_trend.py --tracker ~/Downloads/트렌드\\ 분석/account_tracker/data/tracker.db   # 맥에서만(있으면 읽기만)

- Roblox 서버는 부르지 않는다(Roblox 이용약관의 데이터 수집 금지 조항 · 2026-12-07 총괄 결정). 네트워크 요청 0.
- 읽는 곳(모두 읽기만):
    data/trends.db                 YouTube 인기 영상 · 인기 키워드 · 쇼츠 순위(kind=shorts 가 생기면) · TikTok 해시태그 · 영상
    data/keyword_rank/history.json TikTok 해시태그 순위(키워드 랭킹)
    account_tracker tracker.db     (--tracker 를 주고 파일이 있을 때만) 추적 채널 영상 제목 · 태그
- 게임 이름은 rules/roblox_games.json(사람이 관리). 사전에 없는 이름은 new_candidates 로만 보여 주고 사전에 넣지 않는다.
- 실패해도 기존 data/roblox_trend.json 은 지우지 않고 종료 코드 0.
"""
import argparse
import json
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parent
DICT = ROOT / "rules" / "roblox_games.json"
OUT = ROOT / "data" / "roblox_trend.json"
FRESH_DAYS = 7
TRACKER_ROWS = ROOT / "data" / "roblox_tracker_rows.json"  # 맥(계정 추적 수집 뒤 · 설명 작업)이 --export-tracker 로 올리는 유일한 계정 추적 몫
SHORT = 3  # 이 길이 이하 별칭(mm2 · dti …)은 'roblox' 가 같이 있을 때만 센다

SOURCE_LABEL = {
    "youtube_video": "YouTube 인기 영상", "youtube_shorts": "YouTube 쇼츠 순위", "youtube_keyword": "YouTube 인기 키워드",
    "tiktok_hashtag": "TikTok 해시태그", "tiktok_video": "TikTok 인기 영상", "tracker_video": "추적 채널 영상",
}


def words(s):
    return " " + re.sub(r"[^\w]+", " ", (s or "").lower().replace("'", "")).strip() + " "


def squash(s):
    return re.sub(r"[^\w]+", "", (s or "").lower().replace("'", ""))


class Matcher:
    def __init__(self, games):
        self.games = []
        for g in games:
            al = []
            for a in g.get("aliases") or [g["name"]]:
                w, q = words(a), squash(a)
                if q:
                    al.append((w, q, len(q) <= SHORT))
            self.games.append((g["name"], bool(g.get("roblox_only")), al))

    def find(self, text):
        """제목 · 해시태그에서 게임 이름 찾기. 띄어 쓴 이름은 낱말 단위로, 붙여 쓴 해시태그는 8자 이상만 포함 검사."""
        w, q = words(text), squash(text)
        has_rb = "roblox" in q or "로블록스" in q
        tokens = w.split()
        hit = []
        for name, only, al in self.games:
            if only and not has_rb:
                continue
            for aw, aq, short in al:
                if short and not has_rb:
                    continue
                if aw in w or (len(aq) >= 8 and any(aq in t for t in tokens)):
                    hit.append(name)
                    break
        return hit


def read_db(path, since):
    rows = []
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    q = """select date, platform, kind, region, rank, title, url, extra from items
           where date >= ? and ((platform='youtube' and kind in ('video','shorts','keyword'))
                                or (platform='tiktok' and kind in ('keyword','video')))"""
    for d, plat, kind, reg, rank, title, url, extra in con.execute(q, (since,)):
        try:
            ex = json.loads(extra or "{}")
        except ValueError:
            ex = {}
        src = {"video": f"{plat}_video", "shorts": "youtube_shorts", "keyword": f"{plat}_keyword"}[kind]
        if src == "tiktok_keyword":
            src = "tiktok_hashtag"
        rows.append({"date": d, "source": src, "region": reg, "rank": rank, "title": title or "", "url": url,
                     "views": ex.get("views"), "channel": ex.get("channel") or ex.get("author"),
                     "thumb": ex.get("thumb") or ex.get("cover")})
    con.close()
    return rows


def read_history(path, since):
    rows = []
    h = json.loads(path.read_text(encoding="utf-8"))
    for s in h.get("snapshots", []):
        d = s["at"][:10]
        if d < since:
            continue
        for name, items in s["lists"].items():
            plat, reg = name.split(":")
            if plat != "tiktok":
                continue
            for it in items:
                rows.append({"date": d, "source": "tiktok_hashtag", "region": reg, "rank": int(it["rank"]),
                             "title": it.get("title") or it["key"], "url": it.get("url"), "views": it.get("views")})
    return rows


def read_tracker(path, since):
    rows = []
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    q = """select v.video_id, v.title, v.tags, v.published, v.is_short, c.title, c.country,
                  (select views from video_daily d where d.video_id=v.video_id order by d.date desc limit 1)
           from videos v left join channels c on c.channel_id=v.channel_id
           where substr(v.published,1,10) >= ? and coalesce(c.own, 0) = 0"""  # 팀 채널 자료는 빼요
    for vid, title, tags, pub, short, ch, country, views in con.execute(q, (since,)):
        rows.append({"date": (pub or "")[:10], "source": "tracker_video", "region": country or "?", "rank": None,
                     "title": f"{title or ''} {tags or ''}", "show": title,
                     "url": f"https://www.youtube.com/{'shorts/' if short else 'watch?v='}{vid}",
                     "views": views, "channel": ch})
    con.close()
    return rows


STOP = set("""roblox the a an and or of in to i my we you me is it this that with for on at but vs new
best how get got all one top part ep episode full game games gameplay funny moments update codes code
live shorts short video challenge free mode ending real hard easy trolling troll pro noob hacker vs
when what why who im its our your his her their from by be was are can will just like into out up down
not no so do did make made every first last day days night 1 2 3 4 5 10 100 1000 de da do em o e la el
um uma eu meu minha no na com por para que mas animation animations animação animacao animações animacoes
animator moonanimator edit edits meme memes trend trending fight fyp foryou viral sad funny story pls""".split())


def new_candidates(rows, matcher, limit=30):
    """'roblox' 가 든 영상 제목에서, 사전에 없는데 서로 다른 제목 2개 이상에 반복되는 1~3낱말 이름."""
    seen = defaultdict(set)
    example = {}
    for r in rows:
        if r["source"] not in ("youtube_video", "youtube_shorts", "tracker_video", "tiktok_video"):
            continue
        t = r.get("show") or r["title"]
        if "roblox" not in squash(t) or matcher.find(t):
            continue
        for seg in re.split(r"[|\-–—:!?\[\]()#,.\"“”/]+", t):
            ws = [w for w in re.findall(r"[^\W_]\w*", seg.lower().replace("'", "").replace("’", "")) if w != "roblox"]
            for n in (3, 2, 1):
                for i in range(len(ws) - n + 1):
                    g = ws[i:i + n]
                    if g[0] in STOP or g[-1] in STOP or (n == 1 and len(g[0]) < 5) or any(x.isdigit() for x in g[:1]):
                        continue
                    k = " ".join(g)
                    seen[k].add(squash(t))  # 같은 제목을 두 번 올린 건 한 번으로
                    example.setdefault(k, {"title": t[:120], "url": r["url"]})
    out = [(k, len(v)) for k, v in seen.items() if len(v) >= 2]
    out.sort(key=lambda x: (-x[1], -len(x[0])))
    picked = []
    for k, n in out:  # 긴 이름에 포함된 짧은 이름(같은 수)은 뺀다
        if any(k in p and n <= pn for p, pn in picked):
            continue
        picked.append((k, n))
        if len(picked) >= limit:
            break
    return [{"name": k, "videos": n, "example": example[k]} for k, n in picked]


def age_days(at):
    try:
        t = datetime.fromisoformat(str(at).replace("Z", "+00:00"))
        if t.tzinfo is None:
            t = t.replace(tzinfo=KST)
        return (datetime.now(KST) - t).total_seconds() / 86400
    except ValueError:
        return None


def export_tracker(path):
    """맥 전용: tracker.db 에서 'roblox' 가 든 최근 60일 영상만 뽑아 저장소 파일로 둔다(공개 영상 제목 · 링크 · 조회수만)."""
    since = (datetime.now(KST).date() - timedelta(days=60)).isoformat()
    rows = [r for r in read_tracker(path, since) if "roblox" in squash(r["title"]) or "로블록스" in r["title"]]
    doc = {"source": "account_tracker", "fetched_at": datetime.now(KST).isoformat(timespec="seconds"), "rows": rows}
    TRACKER_ROWS.parent.mkdir(parents=True, exist_ok=True)
    tmp = TRACKER_ROWS.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(TRACKER_ROWS)
    print(f"계정 추적 Roblox 영상 {len(rows)}개를 {TRACKER_ROWS.name} 에 저장")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tracker", help="account_tracker 의 tracker.db (있으면 읽기만)")
    ap.add_argument("--days", type=int, default=14)
    ap.add_argument("--export-tracker", help="맥 전용: tracker.db 의 Roblox 영상을 data/roblox_tracker_rows.json 으로 내보내고 끝")
    a = ap.parse_args()
    if a.export_tracker:
        try:
            if Path(a.export_tracker).expanduser().exists():
                export_tracker(Path(a.export_tracker).expanduser())
            else:
                print("경고: tracker.db 없음 · 기존 파일 유지")
        except Exception as e:  # noqa: BLE001
            print(f"경고: 내보내기 실패 ({type(e).__name__}) · 기존 파일 유지")
        return 0
    try:
        matcher = Matcher(json.loads(DICT.read_text(encoding="utf-8"))["games"])
        since0 = (datetime.now(KST).date() - timedelta(days=60)).isoformat()
        rows, used = [], []
        if (ROOT / "data" / "trends.db").exists():
            rows += read_db(ROOT / "data" / "trends.db", since0); used.append("trends.db")
        hist = ROOT / "data" / "keyword_rank" / "history.json"
        if hist.exists():
            rows += read_history(hist, since0); used.append("keyword_rank/history.json")
        inputs = {}
        tracker_rows, picked = [], None
        if a.tracker and Path(a.tracker).expanduser().exists():
            try:
                tracker_rows, picked = read_tracker(Path(a.tracker).expanduser(), since0), "account_tracker(tracker.db)"
            except sqlite3.Error as e:
                print("경고: account_tracker 읽기 실패", type(e).__name__)
        if picked is None:  # Actions: 맥이 올린 계정 추적 몫(--export-tracker) · 없거나 오래되면 건너뜀
            label = TRACKER_ROWS.name
            if not TRACKER_ROWS.exists():
                inputs[label] = "없음 · 건너뜀"
            else:
                try:
                    t = json.loads(TRACKER_ROWS.read_text(encoding="utf-8"))
                    got, at = [r for r in t.get("rows", []) if (r.get("date") or "") >= since0], t.get("fetched_at", "")
                    age = age_days(at)
                    if age is None or age > FRESH_DAYS:
                        inputs[label] = f"{str(at)[:10] or '날짜 없음'} · {FRESH_DAYS}일보다 오래됨 · 건너뜀"
                    else:
                        inputs[label] = f"{str(at)[:10]} · 영상 {len(got)}개 · 사용"
                        tracker_rows, picked = got, label
                except (OSError, ValueError, TypeError) as e:
                    inputs[label] = f"읽기 실패({type(e).__name__}) · 건너뜀"
        rows += tracker_rows
        if picked:
            used.append(picked)
        dated = [r["date"] for r in rows if r["date"] and r["source"] != "tracker_video"]
        if not dated:
            raise RuntimeError("읽을 자료가 없어요")
        end = date.fromisoformat(max(dated))
        half = max(1, a.days // 2)
        cur_from, prev_from = end - timedelta(days=half - 1), end - timedelta(days=a.days - 1)

        games = defaultdict(lambda: {"cur": 0, "prev": 0, "sources": Counter(), "regions": Counter(), "top": []})
        for r in rows:
            try:
                d = date.fromisoformat(r["date"])
            except ValueError:
                continue
            if d < prev_from or d > end:
                continue
            for name in matcher.find(r["title"]):
                g = games[name]
                if d >= cur_from:
                    g["cur"] += 1
                    g["sources"][r["source"]] += 1
                    g["regions"][r["region"]] += 1
                    if r["source"] != "tiktok_hashtag" and r.get("url"):
                        g["top"].append(r)
                else:
                    g["prev"] += 1
        items = []
        for name, g in games.items():
            if not g["cur"] and not g["prev"]:
                continue
            best, seen = [], set()
            for r in sorted(g["top"], key=lambda r: -(r.get("views") or 0)):
                if r["url"] in seen:
                    continue
                seen.add(r["url"])
                best.append({"title": (r.get("show") or r["title"])[:140], "url": r["url"], "views": r.get("views"),
                             "channel": r.get("channel"), "region": r["region"], "source": r["source"],
                             "date": r["date"], "thumb": r.get("thumb")})
                if len(best) >= 3:
                    break
            items.append({"name": name, "mentions": g["cur"], "prev_mentions": g["prev"],
                          "change": g["cur"] - g["prev"],
                          "trend": "new" if g["cur"] and not g["prev"] else "up" if g["cur"] > g["prev"] else "down" if g["cur"] < g["prev"] else "same",
                          "regions": dict(g["regions"].most_common()),
                          "sources": {k: v for k, v in g["sources"].most_common()},
                          "videos": best})
        items.sort(key=lambda x: (-x["mentions"], -x["change"], x["name"]))
        for i, it in enumerate(items, 1):
            it["rank"] = i
        win_rows = [r for r in rows if r["date"] and prev_from.isoformat() <= r["date"] <= end.isoformat()]
        doc = {"source": "roblox_trend", "label": "Roblox 게임 (우리 자료 기준)", "kind": "ip",
               "fetched_at": datetime.now(KST).isoformat(timespec="seconds"),
               "window": {"current": [cur_from.isoformat(), end.isoformat()],
                          "previous": [prev_from.isoformat(), (cur_from - timedelta(days=1)).isoformat()]},
               "read_from": used, "inputs": inputs, "kept_previous": False, "source_labels": SOURCE_LABEL,
               "dictionary_size": len(matcher.games),
               "items": items, "new_candidates": new_candidates(win_rows, matcher)}
        if not items and OUT.exists():  # 0개면 기존 결과는 그대로 두고, 확인 시각 · 입력 상태(오래됨 등)만 적는다
            try:
                old = json.loads(OUT.read_text(encoding="utf-8"))
                old.update(inputs=inputs, last_checked_at=datetime.now(KST).isoformat(timespec="seconds"),
                           kept_previous=True)
                tmp = OUT.with_suffix(".tmp")
                tmp.write_text(json.dumps(old, ensure_ascii=False, indent=1), encoding="utf-8")
                tmp.replace(OUT)
            except (OSError, ValueError):
                pass
            print("Roblox 게임 0개 · 기존 결과 유지(입력 상태만 갱신)", inputs)
            return 0
        OUT.parent.mkdir(parents=True, exist_ok=True)
        tmp = OUT.with_suffix(".tmp")
        tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(OUT)
        print(f"Roblox 게임 {len(items)}개 · 새 게임 후보 {len(doc['new_candidates'])}개 · 기간 {cur_from}~{end} · 읽은 곳 {used}")
    except Exception as e:  # noqa: BLE001 — 실패해도 기존 파일 유지
        print(f"경고: roblox_trend 실패 ({type(e).__name__}: {str(e)[:200]}) · 기존 파일 유지")
    return 0


if __name__ == "__main__":
    sys.exit(main())
