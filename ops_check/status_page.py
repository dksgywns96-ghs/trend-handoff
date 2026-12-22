"""자동 작업 현황 화면 → 루트 '자동작업_현황.html' (총괄 관리 · 12/18 사용자 요청).
읽기만: launchd 등록 · 따라잡기 기록 · 결과 파일 · 요청장부.md · 제안함.md · 월별 GitHub 실행 1번. 비용 0.
launchd com.ghs.status-page 가 10분마다 다시 만들어요."""
import glob
import html
import json
import os
import plistlib
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from status_info import INFO  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "자동작업_현황.html"
STATE = Path.home() / "Library/Application Support/ghs-catchup"
REC = ROOT / "ops_check/기록"
KST = timezone(timedelta(hours=9))
NOW = datetime.now(KST).replace(tzinfo=None)
D = NOW.date().isoformat()
WEEK = "월화수목금토일"

# catchup 이름 → (쉬운 이름, 사이트)
NAMES = {
    "youtube-today": ("YouTube '오늘' 영상 모으기", "YouTube"),
    "tracker-tiktok": ("TikTok 계정 수집", "계정 추적"),
    "tracker-youtube": ("YouTube 계정 수집", "계정 추적"),
    "tracker-instagram": ("Instagram 계정 수집", "계정 추적"),
    "dashboard-run": ("대시보드 수집 · 배포", "대시보드"),
    "weekly-brief": ("주간 기획 브리프 만들기", "대시보드"),
    "brief-hit": ("지난 브리프 적중 확인", "대시보드"),
    "youtube-monthly-explain": ("월별 영상 한국어 설명", "월별"),
    "trend-explain": ("영상 AI 설명 채우기", "대시보드"),
    "music-taste": ("우리 취향 음악 추천", "음악"),
    "ytdlp-update": ("다운로더 엔진 갱신", "다운로더"),
}
SERVERS = [("com.ghs.account-tracker", "계정 추적 서버"), ("com.ghs.ytdl-server", "영상 다운로더 서버"), ("com.ghs.comment-ext", "댓글 분석 맥 서버")]
PERIODIC = [("com.ghs.account-tracker-snapshot", "계정 추적 보기 사본 올리기", "30분마다"), ("com.ghs.market-upload", "맥에서 읽은 자료 올리기", "30분마다"),
            ("com.ghs.thumb-heal", "빠진 그림 채우기", "30분마다"), ("com.ghs.net-watch", "인터넷 끊김 기록", "1분마다"),
            ("com.ghs.net-wifi-watchdog", "와이파이 자동 재연결", "20초마다")]


def read(p):
    try:
        return Path(p).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def launchctl():
    out = subprocess.run(["launchctl", "list"], capture_output=True, text=True, timeout=30).stdout
    return {c[2]: (c[0], c[1]) for c in (l.split("\t") for l in out.splitlines()[1:]) if len(c) == 3}


def at(hm):
    h, m = map(int, hm.split(":"))
    return NOW.replace(hour=h, minute=m, second=0, microsecond=0)


def row(time, name, site, state, note=""):
    return {"t": time, "name": name, "site": site, "s": state, "note": note}


def waiting(slot, grace=20):
    """기록이 아직 없을 때: 앞일이면 예정 · 조금 지났으면 대기 · 많이 지났으면 기록 없음"""
    if slot > NOW:
        return "todo"
    return "run" if NOW - slot < timedelta(minutes=grace) else "miss"


def catchup_rows(ll):
    rows = []
    for f in glob.glob(str(Path.home() / "Library/LaunchAgents/com.ghs.*.plist")):
        try:
            d = plistlib.load(open(f, "rb"))
        except Exception:  # noqa: BLE001
            continue
        a = [str(x) for x in d.get("ProgramArguments") or []]
        if "--name" not in a or "--slots" not in a:
            continue
        name = a[a.index("--name") + 1]
        slots = a[a.index("--slots") + 1].split(",")
        if "--weekday" in a and int(a[a.index("--weekday") + 1]) != NOW.isoweekday():
            continue
        label, site = NAMES.get(name, (name, "기타"))
        runs, key = {}, None
        for line in read(STATE / f"{name}.log").splitlines():
            m = re.match(r"(\S+ (\d\d:\d\d):\d\d) (.*)", line)
            if not m:
                continue
            msg = m.group(3)
            k = re.match(r"실행 · 예정 (\S{10})T(\d\d:\d\d)", msg)
            if k:
                key = k.group(2) if k.group(1) == D else None
                if key:
                    runs[key] = ("run", f"{m.group(2)} 시작")
            elif key and msg.startswith("성공"):
                runs[key] = ("ok", f"{m.group(2)} 끝")
                key = None
            elif key and (msg.startswith("실패") or msg.startswith("너무 오래")):
                runs[key] = ("bad", msg.split(" · 마지막 줄:")[0][:120])
        running = ll.get(d.get("Label"), ("-", "0"))[0] != "-"
        try:
            last = datetime.fromisoformat(json.loads(read(STATE / f"{name}.json"))["last_ok"])
            last = f"{last:%m/%d %H:%M}"
        except (ValueError, KeyError, TypeError):
            last = ""
        for hm in slots:
            if hm in runs:
                s, note = runs[hm]
                if s == "run" and not running:
                    s, note = "miss", note + " · 끝난 기록 없음"
            else:
                s, note = waiting(at(hm)), ""
                if s == "miss" and any(k > hm for k in runs):
                    s, note = "skip", "다음 회차가 대신함"
                elif s == "miss" and running:
                    s, note = "run", "앞 작업이 도는 중"
            rows.append(dict(row(hm, label, site, s, note), last=last, key=name))
    return rows


BILI = {"all": "종합 순위", "douga": "애니 순위", "game": "게임 순위", "guochuang": "중국 애니 순위", "weekly": "이번 주 추천"}
DOUYIN_LEARN = ("MS4wLjABAAAA9Kur7g5Pj", "MS4wLjABAAAASNV3Lq7KH")


def lack(path, data):
    """일부만 된 읽기에서 빠진 것(쉬운 말)"""
    out = []
    if "bilibili_" in path:
        pages = data.get("pages") or {}
        want = ["all", "douga", "game", "guochuang"] + (["weekly"] if NOW.isoweekday() == 1 or D < "2026-12-19" else [])
        out += [BILI[k] for k in want if not (pages.get(k) or {}).get("items")]
        empty = sum(not c.get("videos") for c in data.get("spaces") or [])
        if empty:
            out.append(f"채널 영상 목록 {empty}곳")
    elif "douyin_" in path:
        urls = " ".join(str(c.get("url") or c.get("author_url") or "") for c in data.get("creators") or [])
        n = sum(u not in urls for u in DOUYIN_LEARN)
        if D >= "2026-12-19":  # 12/19부터 하루 1곳씩 번갈아(사용자 지시 12/18)
            n = 1 if n == len(DOUYIN_LEARN) else 0
        if n:
            out.append(f"학습 계정 {n}곳")
    return out


def result_row(name, site, path, hm="09:00", key=""):
    p = ROOT / path
    if not p.exists():
        return dict(row(hm, name, site, waiting(at(hm), 150), "" if at(hm) > NOW else "결과 파일이 아직 없음"), key=key)
    t = datetime.fromtimestamp(p.stat().st_mtime)
    try:
        data = json.loads(read(p))
        blocked = data.get("blocked") or []
    except (ValueError, AttributeError):
        data, blocked = {}, []
    if blocked:
        blocked = blocked if isinstance(blocked, list) else [blocked]
        miss = lack(path, data)
        why = [re.sub(r"https?://\S+", "", str(b.get("what") if isinstance(b, dict) else b)).strip()[:110] for b in blocked]
        r = dict(row(hm, name, site, "part", f"{t:%H:%M} 저장 · " + ("빠진 것: " + " · ".join(miss) if miss else f"막힌 곳 {len(blocked)}")), key=key)
        r["why"] = why[:4]
        return r
    return dict(row(hm, name, site, "ok", f"{t:%H:%M} 저장"), key=key)


def app_rows():
    rows = [result_row("빌리빌리 읽기 (비서)", "중국", f"market_ext/bilibili_{D}.json", key="bilibili"),
            result_row("도우인 읽기 (비서)", "중국", f"market_ext/douyin_{D}.json", key="douyin"),
            result_row("유튜브 차트 읽기 (비서)", "YouTube", f"market_ext/ytcharts_{D}.json", key="ytcharts"),
            result_row("Instagram 개인 계정 읽기 (비서)", "Instagram", f"market_ext/instagram_personal_{D}.json", key="ig-personal"),
            result_row("추천 피드 보기 (비서)", "계정 추적", f"market_ext/feed_recs_{D}.json", key="feed-recs")]
    if NOW.isoweekday() in (1, 4) and D <= "2026-12-21":
        rows.append(result_row("X 인기 게시물 읽기 (시험)", "대시보드", f"market_ext/x_{D}.json", key="x"))
    morning = REC / f"{D}.md"
    rows.append(row("09:40", "아침 점검", "점검", "ok" if morning.exists() else waiting(at("09:40"), 40),
                    f"{datetime.fromtimestamp(morning.stat().st_mtime):%H:%M} 끝" if morning.exists() else ""))
    done = []
    for f in glob.glob(str(REC / f"health_{D}_*.md")):
        m = re.search(r"_(\d\d)(\d\d)\.md$", f)
        if m:
            done.append(at(f"{m.group(1)}:{m.group(2)}"))
    for hm in ("10:50", "13:50", "18:50"):
        hit = [t for t in done if at(hm) - timedelta(minutes=2) <= t < at(hm) + timedelta(minutes=90)]
        rows.append(row(hm, "건강 검진 (검사 직원)", "점검", "ok" if hit else waiting(at(hm), 30), f"{max(hit):%H:%M} 끝" if hit else ""))
    return rows


def github_row():
    hm = "08:50"
    try:
        r = subprocess.run(["/opt/homebrew/bin/gh", "run", "list", "-R", "dksgywns96-ghs/youtube-monthly", "--workflow", "daily-build", "-L", "6",
                            "--json", "conclusion,status,createdAt"], capture_output=True, text=True, timeout=40)
        runs = json.loads(r.stdout)
    except Exception:  # noqa: BLE001
        return dict(row(hm, "월별 인기 영상 만들기 (GitHub)", "월별", "part", "GitHub 확인 못 함"), key="github-monthly")
    for x in runs:  # 새것부터
        t = datetime.fromisoformat(x["createdAt"].replace("Z", "+00:00")).astimezone(KST)
        if t.date().isoformat() != D:
            continue
        s = "run" if x["status"] != "completed" else "ok" if x["conclusion"] == "success" else "bad"
        return dict(row(hm, "월별 인기 영상 만들기 (GitHub)", "월별", s, f"{t:%H:%M} 실행"), key="github-monthly")
    return dict(row(hm, "월별 인기 영상 만들기 (GitHub)", "월별", waiting(at(hm), 90)), key="github-monthly")


def always_rows(ll):
    out = []
    for label, name in SERVERS:
        pid = ll.get(label, (None, None))[0]
        out.append((name, "항상 켜짐", "ok" if pid and pid != "-" else "bad", "켜져 있음" if pid and pid != "-" else "꺼져 있음"))
    for label, name, every in PERIODIC:
        if label not in ll:
            out.append((name, every, "bad", "등록 안 됨"))
            continue
        pid, ex = ll[label]
        ok = pid != "-" or ex == "0"
        out.append((name, every, "ok" if ok else "bad", "정상" if ok else f"마지막 실행 오류({ex})"))
    return out


def table(path, n):
    for line in read(path).splitlines():
        c = [x.strip() for x in line.strip().strip("|").split("|")]
        if line.startswith("|") and len(c) >= n and not set(c[0]) <= {"-"} and c[0] != "날짜":
            yield c


E = html.escape
BADGE = {"ok": "✓ 완료", "run": "● 진행 중", "todo": "○ 예정", "part": "△ 일부", "bad": "✕ 실패", "miss": "! 기록 없음", "skip": "– 건너뜀"}


def build():
    ll = launchctl()
    rows = sorted(catchup_rows(ll) + app_rows() + [github_row()], key=lambda r: (r["t"], r["site"], r["name"]))
    try:  # 버튼은 rerun.py 허용 목록에 있는 작업에만(12/21)
        import rerun
        okkeys = set(rerun.MAC_JOBS) | set(rerun.GITHUB) | set(rerun.APP_JOBS)
        for r in rows:
            if r.get("key") and r["key"] not in okkeys:
                r["key"] = ""
    except Exception:  # noqa: BLE001
        for r in rows:
            r["key"] = ""
    always = always_rows(ll)
    asks = list(table(ROOT / "요청장부.md", 4))
    # 상태 칸 자리가 줄마다 달라(3번째 뒤 어디든) '보류'로 시작하는 칸을 찾음
    ideas = [(c[2], next(x for x in c[3:] if x.startswith("보류"))) for c in table(ROOT / "ops_check/개선제안/제안함.md", 5) if any(x.startswith("보류") for x in c[3:])]
    n = {k: sum(r["s"] == k for r in rows) for k in BADGE}
    bad = [r for r in rows if r["s"] in ("bad", "miss")]
    part = [r for r in rows if r["s"] == "part"]
    css = read(ROOT / "design_공통스타일.css")

    pops = []

    def pop(title, meta, stats, what, where, fail, why=(), key="", st="", secs=None, ask=None):
        pops.append({"t": title, "m": meta, "st": stats, "what": what, "where": where[0] if where else "",
                     "url": where[1] if where and where[1] else "", "link": where[2] if where else "", "fail": fail, "why": list(why), "key": key, "s": st,
                     "secs": secs or [], "ask": ask})
        return f' data-i="{len(pops) - 1}" role="button" tabindex="0"'

    def info(name):
        what, seen, link, fail = INFO.get(name, ("설명이 아직 없어요.", "", None, ""))
        return what, (seen, link[1] if link else "", link[0] if link else ""), fail

    slots = {}
    for r in rows:
        slots.setdefault(r["name"], []).append(r["t"])

    def tr(r):
        what, where, fail = info(r["name"])
        ts = slots[r["name"]]
        stats = [["예정", r["t"]], ["결과", BADGE[r["s"]]], ["하루", f"{len(ts)}번"]] + ([["마지막 성공", r["last"]]] if r.get("last") else [])
        meta = f'{r["site"]} · ' + (" · ".join(ts) if len(ts) > 1 else f"{ts[0]} 시작") + (f' · {r["note"]}' if r["note"] else "")
        at_ = pop(r["name"], meta, stats, what, where, fail, r.get("why", ()), key=r.get("key", ""), st=r["s"])
        return (f'<div{at_} class="row j" data-s="{r["s"]}" data-site="{E(r["site"])}"><div class="num">{r["t"]}</div>'
                f'<div><div class="title">{E(r["name"])}</div><div class="sub">{E(r["note"])}</div></div>'
                f'<div class="sub site">{E(r["site"])}</div><div><span class="b {r["s"]}">{BADGE[r["s"]]}</span></div></div>')

    lines, marked = [], False
    for r in rows:
        if not marked and at(r["t"]) > NOW:
            lines.append(f'<div class="now">지금 {NOW:%H:%M}</div>')
            marked = True
        lines.append(tr(r))
    if not marked:
        lines.append(f'<div class="now">지금 {NOW:%H:%M} · 오늘 예정은 모두 지났어요</div>')

    check = "".join(f'<li><b>{r["t"]} {E(r["name"])}</b> · {BADGE[r["s"]]} <span class="sub">{E(r["note"])}</span>'
                    + (f' <button type="button" class="btn mini rr" data-k="{E(r["key"])}" data-s="{r["s"]}">↻ 다시 하기</button><span class="sub rmsg"></span>' if r.get("key") else "") + '</li>'
                    for r in bad + part)
    check += "".join(f'<li><b>{E(a[0])}</b> · ✕ {E(a[3])}</li>' for a in always if a[2] == "bad")
    try:  # 학습 칸에서 멈춘 것(12/18 · stuck.py)
        import stuck
        check += "".join(f"<li><b>학습 칸</b> · △ {E(x)}</li>" for x in stuck.problems(NOW.replace(tzinfo=KST)))
    except Exception:  # noqa: BLE001
        check += "<li><b>학습 칸</b> · 확인 못 함</li>"
    sites = sorted({r["site"] for r in rows})
    chips = ['<button class="chip on" data-f="all">전체</button>', '<button class="chip" data-f="left">남은 것</button>',
             '<button class="chip" data-f="bad">문제 · 일부만</button>'] + [f'<button class="chip" data-f="site:{E(s)}">{E(s)}</button>' for s in sites]
    def gr(a):
        what, where, fail = info(a[0])
        stats = [["주기", a[1]], ["상태", a[3]]]
        return (f'<div{pop(a[0], a[1] + " · " + a[3], stats, what, where, fail)} class="row g"><div class="title">{E(a[0])}</div>'
                f'<div class="sub">{E(a[1])}</div><div><span class="b {a[2]}">{E(a[3])}</span></div></div>')

    alwaysrows = "".join(gr(a) for a in always)
    order = {"답필요": 0, "진행": 1, "예정": 2, "끝": 3}
    label = {"답필요": "내 답 필요", "진행": "진행 중", "예정": "예정", "끝": "끝남"}
    def norm(c):  # 12/21: 상태 칸에 '끝(18:15 배포 반영)' · '취소' 처럼 길게 적힌 것을 알약은 짧게, 괄호 속은 메모 앞으로(칸 밖으로 잘리던 것)
        raw = (c[2] or "").strip()
        m = re.match(r"^(진행|예정|답필요|끝|취소)\s*[\(（]?(.*?)[\)）]?$", raw)
        base, note = (m.group(1), m.group(2).strip()) if m else (raw, "")
        shown = "취소" if base == "취소" else label.get(base, base)
        if base == "취소":
            base = "끝"
        memo = c[3] or ""
        if note:
            memo = f"[{note}] {memo}".strip()
        return [c[0], c[1], base, memo, shown]
    asks = [norm(c) for c in asks]
    asks.sort(key=lambda c: order.get(c[2], 9))
    try:
        hold = json.loads((ROOT / "ops_check/개선제안/보류_대화기록.json").read_text(encoding="utf-8")).get("items", [])
    except (OSError, ValueError):
        hold = []
    meta_of = {c[2]: c for c in table(ROOT / "ops_check/개선제안/제안함.md", 5)}

    def idea_li(t, st):
        rec = next((h for h in hold if h.get("key") and h["key"] in t), None)
        if not rec:
            return f"<li>{E(t)} <span class='sub'>{E(st)}</span></li>"
        secs = [["무슨 이야기였나", rec["idea"]], ["내가 말한 것", rec["user"]], ["총괄 답 · 보류한 까닭", rec["answer"]], ["다시 볼 때 · 필요한 결정", rec["next"]]]
        a = pop(t, f"{rec['when']} · {rec['who']}", [["이야기한 때", rec["when"]], ["상태", "보류"]], "", None, None, secs=secs)
        return f"<li{a} class='idea'>{E(t)} <span class='sub'>{E(st)}</span></li>"

    import answer as ANS
    try:
        answers_all = ANS.load()["answers"]
    except Exception:  # noqa: BLE001
        answers_all = []

    def ar(c):
        st = label.get(c[2], c[2])
        ask = None
        if c[2] == "답필요":  # 12/21 사용자 지시: 화면에서 바로 답하기(대화창) · 답은 맥에 저장 → 30분마다 총괄에 전달
            iid = ANS.item_id(c[0], c[1])
            thread = [{"n": a["n"], "text": a["text"], "at": a["at"][5:16].replace("T", " "), "status": a.get("status"),
                       "sent": (a.get("sent_at") or "")[11:16], "replies": [{"at": r["at"][5:16].replace("T", " "), "text": r["text"]} for r in a.get("replies", [])]}
                      for a in answers_all if a.get("item") == iid]
            ask = {"id": iid, "thread": thread}
        return pop(c[1], f"{c[0]} 부탁 · {st}", [["날짜", c[0]], ["상태", st]], c[3] or "메모가 없어요.", None, "", ask=ask)

    askrows = "".join(f'<div{ar(c)} class="row a" data-st="{E(c[2])}"><div class="num">{E(c[0])}</div><div><div class="title">{E(c[1])}</div>'
                      f'<div class="sub">{E(c[3])}</div></div><div><span class="b k{order.get(c[2], 3)}">{E(c[4])}</span></div></div>' for c in asks)
    cnt = {k: sum(c[2] == k for c in asks) for k in order}
    achips = f'<button class="chip on" data-a="open">남은 일 {cnt["답필요"] + cnt["진행"] + cnt["예정"]}</button>' + "".join(
        f'<button class="chip" data-a="{k}">{label[k]} {cnt[k]}</button>' for k in order) + '<input type="search" id="q" placeholder="이미 부탁했는지 찾기 (예: 다운로더)">'

    page = f"""<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>자동 작업 현황</title><style>{css}
.wrap{{max-width:980px}}
h2{{font-size:16px;font-weight:600;margin:28px 0 10px}}
.tiles{{display:grid;grid-template-columns:repeat(4,1fr);gap:10px}}
.tile{{background:var(--card);border:1px solid var(--line);border-radius:var(--radius-lg);padding:12px 16px}}
.tile b{{display:block;font-size:26px;font-variant-numeric:tabular-nums}}
.board .row.j{{grid-template-columns:56px 1fr 90px 96px}}
.board .row.a{{grid-template-columns:56px minmax(0,1fr) 96px}}
.board .row.a>div{{min-width:0}}
li.idea{{cursor:pointer}} li.idea:hover{{color:var(--accent)}}
.board .row.a .sub{{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;overflow-wrap:anywhere}}
.board:has(.row.a){{max-height:70vh;overflow-y:auto;overscroll-behavior:contain;scrollbar-width:thin}}
.board .row.g{{grid-template-columns:1fr 90px 96px}}
.b{{display:inline-block;font-size:12px;font-weight:600;padding:3px 9px;border-radius:999px;white-space:nowrap;border:1px solid var(--line2);color:var(--sub)}}
.b.ok{{color:var(--up)}} .b.run,.b.k1{{color:var(--accent);background:var(--accent-bg);border-color:transparent}}
.b.part,.b.k0{{color:var(--warn);background:var(--warn-bg);border-color:transparent}}
.b.bad,.b.miss{{color:var(--err);background:var(--err-bg);border-color:transparent}}
.now{{padding:4px 16px;font-size:12px;font-weight:600;color:var(--accent);border-top:2px solid var(--accent)}}
.box{{background:var(--card);border:1px solid var(--line);border-radius:var(--radius-lg);padding:10px 16px}}
.box ul{{margin:0;padding-left:18px}}
#q{{margin-left:auto;min-width:240px}}
[hidden]{{display:none!important}}
.row[data-i]{{cursor:pointer}} .row[data-i]:hover{{background:var(--hover)}}
.modal{{position:fixed;inset:0;background:rgba(0,0,0,.55);display:none;align-items:center;justify-content:center;z-index:30;padding:16px}} .modal.on{{display:flex}}
.mbox{{position:relative;background:var(--card);color:var(--ink);border:1px solid var(--line);border-radius:var(--radius-lg);width:min(640px,100%);max-height:92vh;overflow:auto}}
.mbox .x{{position:absolute;right:10px;top:10px;width:34px;padding:0}}
.mbody{{padding:18px 16px}} .mbody h2{{font-size:17px;line-height:1.4;margin:0 40px 4px 0}} .mbody h3{{font-size:13px;color:var(--sub);margin:14px 0 4px}} .mbody p{{margin:0}} .mbody ul{{margin:0;padding-left:18px}}
.mstats{{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:8px;margin:12px 0}}
.mstats div{{background:var(--bg);border:1px solid var(--line);border-radius:var(--radius);padding:8px;text-align:center}} .mstats b{{display:block;font-size:15px}} .mstats span{{font-size:12px;color:var(--sub)}}
.btn.mini{{height:26px;padding:0 10px;font-size:12px;margin-left:8px}} .rmsg{{margin-left:8px}}
.chat{{display:flex;flex-direction:column;gap:6px;max-height:220px;overflow-y:auto;margin:6px 0 8px}}
.bub{{max-width:86%;padding:8px 12px;border-radius:14px;font-size:14px;line-height:1.5;overflow-wrap:anywhere}} .bub small{{display:block;font-size:11px;color:var(--sub);margin-top:3px}}
.bub.me{{align-self:flex-end;background:var(--accent-bg);border-bottom-right-radius:4px}} .bub.ai{{align-self:flex-start;background:var(--bg);border:1px solid var(--line);border-bottom-left-radius:4px}}
.quick{{display:flex;flex-wrap:wrap;gap:6px;margin:4px 0 8px}} .quick .chip{{padding:4px 10px;font-size:13px}}
#ans{{width:100%;box-sizing:border-box;border:1px solid var(--line2);border-radius:var(--radius);padding:8px 10px;font:inherit;background:var(--card);color:inherit;resize:vertical}}
.mbtns{{display:flex;gap:8px;margin-top:16px}} .mbtns .btn{{flex:1;display:inline-flex;align-items:center;justify-content:center;text-decoration:none}}
@media (max-width:640px){{.wrap{{padding:0 12px 32px}} .tiles{{grid-template-columns:repeat(2,1fr)}} .board .row.j{{grid-template-columns:46px 1fr 88px}} .site{{display:none}} #q{{margin:0;width:100%}}}}
</style></head><body><div class="wrap">
<div class="ph"><div><h1>자동 작업 현황</h1><div class="meta">{NOW:%m/%d}({WEEK[NOW.weekday()]}) {NOW:%H:%M} 기준 · 10분마다 새로 만들어요 · 줄을 누르면 설명이 떠요</div></div></div>
<div class="tiles"><div class="tile"><span class="sub">완료</span><b>{n["ok"]}</b></div><div class="tile"><span class="sub">남음 · 진행 중</span><b>{n["todo"] + n["run"]}</b></div>
<div class="tile"><span class="sub">일부만</span><b>{n["part"]}</b></div><div class="tile"><span class="sub">실패 · 기록 없음</span><b>{len(bad)}</b></div></div>
<h2>지금 살펴볼 것</h2><div class="box">{"<ul>" + check + "</ul>" if check else "문제 없어요."}</div>
<h2>오늘 시간표</h2><div class="chips" id="jc">{"".join(chips)}</div><div class="board" id="jobs">{"".join(lines)}</div>
<h2>늘 돌고 있는 것</h2><div class="board">{alwaysrows}</div>
<h2>내가 부탁한 일</h2><div class="chips" id="ac">{achips}</div><div class="board">{askrows}</div>
<h2>보류해 둔 발전 아이디어</h2><div class="box">{"<ul class='ideas'>" + "".join(idea_li(t, st) for t, st in ideas) + "</ul>" if ideas else "없어요."}</div>
</div>
<div class="modal" id="md"><div class="mbox" role="dialog" aria-modal="true" aria-label="작업 설명"><button type="button" class="btn x" id="mx" aria-label="닫기">✕</button><div class="mbody" id="mc"></div></div></div>
<script type="application/json" id="pops">{json.dumps(pops, ensure_ascii=False).replace("<", chr(92) + "u003c")}</script>
<script>
(()=>{{
const $=(s)=>[...document.querySelectorAll(s)];
function jobs(f){{$("#jc .chip").forEach(c=>c.classList.toggle("on",c.dataset.f===f));
 $(".row.j").forEach(r=>{{const s=r.dataset.s;r.hidden=!(f==="all"||(f==="left"&&(s==="todo"||s==="run"))||(f==="bad"&&["bad","miss","part"].includes(s))||f==="site:"+r.dataset.site)}});
 $(".now").forEach(x=>x.hidden=f!=="all");history.replaceState(null,"","#"+encodeURIComponent(f))}}
function asks(f){{const q=document.getElementById("q").value.trim().toLowerCase();$("#ac .chip").forEach(c=>c.classList.toggle("on",!q&&c.dataset.a===f));
 $(".row.a").forEach(r=>{{const s=r.dataset.st;r.hidden=q?!r.textContent.toLowerCase().includes(q):!(f==="open"?s!=="끝":s===f)}})}}
let af="open";$("#jc .chip").forEach(c=>c.onclick=()=>jobs(c.dataset.f));$("#ac .chip").forEach(c=>c.onclick=()=>{{af=c.dataset.a;document.getElementById("q").value="";asks(af)}});
document.getElementById("q").oninput=()=>asks(af);asks(af);if(location.hash)jobs(decodeURIComponent(location.hash.slice(1)));
const P=JSON.parse(document.getElementById("pops").textContent),md=document.getElementById("md"),mc=document.getElementById("mc");let back=null;
const h=(x)=>String(x).replace(/[&<>"]/g,c=>({{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}})[c]);
function open_(el){{const p=P[el.dataset.i];back=el;
 mc.innerHTML=`<h2>${{h(p.t)}}</h2><div class="sub">${{h(p.m)}}</div><div class="mstats">${{p.st.map(s=>`<div><b>${{h(s[1])}}</b><span>${{h(s[0])}}</span></div>`).join("")}}</div>`
 +(p.secs.length?p.secs.map(x=>`<h3>${{h(x[0])}}</h3><p>${{h(x[1])}}</p>`).join(""):`<h3>하는 일</h3><p>${{h(p.what)}}</p>`)+(p.where?`<h3>결과가 보이는 곳</h3><p>${{h(p.where)}}</p>`:"")
 +(p.why.length?`<h3>오늘 막힌 내용</h3><ul>${{p.why.map(w=>`<li>${{h(w)}}</li>`).join("")}}</ul>`:"")
 +(p.fail?`<h3>안 됐을 때</h3><p>${{h(p.fail)}}</p>`:"")
 +(p.ask?chat(p.ask):"")
 +`<div class="mbtns">${{p.key&&p.s!=="todo"?`<button type="button" class="btn primary" id="mre" data-k="${{h(p.key)}}" data-s="${{h(p.s)}}">${{p.s==="run"?"돌고 있어요":p.s==="ok"?"↻ 한 번 더 하기":"↻ 다시 하기"}}</button>`:p.url?`<a class="btn primary" href="${{h(p.url)}}" target="_blank" rel="noopener noreferrer">${{h(p.link)}}</a>`:""}}<button type="button" class="btn" id="mclose">닫기</button></div><div class="sub" id="mmsg" role="status" aria-live="polite" style="margin-top:8px"></div>`;
 document.getElementById("mclose").onclick=close_;const mre=document.getElementById("mre");if(mre){{if(mre.dataset.s==="run")mre.disabled=true;else mre.onclick=()=>rerun(mre,document.getElementById("mmsg"))}}chatWire();md.classList.add("on");document.body.style.overflow="hidden";document.getElementById("mx").focus()}}
/* 다시 하기(12/21 사용자 지시): 잠긴 주소(ghs-status.pages.dev)에서 열었을 때 맥의 작업을 곧바로 다시 시작해요 · 맥 서버가 출처 · 비밀번호를 확인해요 */
const RR="https://macbook-pro.tail7096fd.ts.net:8443/api/ops_rerun";
async function rerun(btn,msg){{
 const pw=sessionStorage.getItem("ghs-status");
 if(location.protocol==="file:"||!pw){{msg.textContent="다시 하기는 잠긴 주소(ghs-status.pages.dev)에서 비밀번호로 연 화면에서 눌러 주세요.";return}}
 if(btn.dataset.s==="ok"&&!confirm("이미 끝난 작업이에요. 그래도 한 번 더 할까요?"))return;
 const t=btn.textContent;btn.disabled=true;btn.textContent="요청 중…";msg.textContent="";
 try{{const r=await fetch(RR,{{method:"POST",headers:{{"Content-Type":"application/json","Authorization":"Bearer "+pw}},body:JSON.stringify({{job:btn.dataset.k}})}});
  const j=await r.json().catch(()=>({{}}));
  msg.textContent=j.msg||(r.status===401||r.status===403?"비밀번호 · 출처가 맞지 않아요.":r.status===429?"너무 자주 눌렀어요. 잠시 뒤에 다시요.":"맥에서 답이 없어요(맥이 꺼져 있거나 잠들었을 수 있어요).");
  if(j.ok){{btn.textContent=j.state==="started"?"시작함 ✓":"요청함 ✓"}}else{{btn.textContent=t;btn.disabled=false}}
 }}catch(_){{msg.textContent="맥에 닿지 않아요(맥이 꺼져 있거나 잠들었거나 Tailscale 이 꺼져 있을 수 있어요).";btn.textContent=t;btn.disabled=false}}
}}
$(".rr").forEach(b=>b.onclick=()=>rerun(b,b.nextElementSibling));
/* 내 답 필요 → 화면에서 바로 답하기(12/21 사용자 지시 · 30분마다 총괄이 확인) */
const AN="https://macbook-pro.tail7096fd.ts.net:8443/api/ops_answer";
const ST={{new:"접수됨 · 30분 안에 총괄에게 전달돼요",sent:"총괄에게 전달했어요 · 처리 중",done:"처리 끝"}};
function bub(a){{return `<div class="bub me"><div>${{h(a.text)}}</div><small>${{h(a.at)}} · ${{h(ST[a.status]||a.status)}}${{a.status==="sent"&&a.sent?" ("+h(a.sent)+")":""}}</small></div>`+(a.replies||[]).map(r=>`<div class="bub ai"><div>${{h(r.text)}}</div><small>총괄 · ${{h(r.at)}}</small></div>`).join("")}}
function chat(k){{return `<h3>여기서 바로 답하기</h3><div class="chat" id="chat" data-id="${{h(k.id)}}">${{k.thread.map(bub).join("")||'<p class="sub">아직 보낸 답이 없어요. 아래에 적으면 총괄이 받아서 진행해요(최대 30분 걸려요).</p>'}}</div>`
 +`<div class="quick">${{["진행해줘","보류해줘","하지 마","내가 직접 할게"].map(x=>`<button type="button" class="chip q">${{x}}</button>`).join("")}}</div>`
 +`<textarea id="ans" rows="3" maxlength="600" placeholder="예: 매일 읽어줘 / 이번 주만 해줘 / 방금 했어(600자까지)"></textarea><div class="mbtns"><button type="button" class="btn primary" id="asend">답 보내기</button></div><div class="sub" id="amsg" style="margin-top:6px"></div>`}}
function chatWire(){{const t=document.getElementById("ans");if(!t)return;
 $(".quick .q").forEach(b=>b.onclick=()=>{{t.value=(t.value?t.value+" ":"")+b.textContent;t.focus()}});
 document.getElementById("asend").onclick=async()=>{{
  const btn=document.getElementById("asend"),msg=document.getElementById("amsg"),text=t.value.trim();
  const pw=sessionStorage.getItem("ghs-status");
  if(!text){{msg.textContent="글을 적어 주세요.";return}}
  if(location.protocol==="file:"||!pw){{msg.textContent="답 보내기는 잠긴 주소(ghs-status.pages.dev)에서 비밀번호로 연 화면에서 해 주세요.";return}}
  btn.disabled=true;btn.textContent="보내는 중…";msg.textContent="";
  try{{const r=await fetch(AN,{{method:"POST",headers:{{"Content-Type":"application/json","Authorization":"Bearer "+pw}},body:JSON.stringify({{id:document.getElementById("chat").dataset.id,text}})}});
   const j=await r.json().catch(()=>({{}}));
   msg.textContent=j.msg||(r.status===401||r.status===403?"비밀번호 · 출처가 맞지 않아요.":r.status===429?"너무 자주 보냈어요. 잠시 뒤에 다시요.":"맥에서 답이 없어요(맥이 꺼져 있거나 잠들었을 수 있어요).");
   if(j.ok){{const c=document.getElementById("chat");c.querySelector("p.sub")?.remove();c.insertAdjacentHTML("beforeend",bub({{text,at:"방금",status:"new"}}));t.value="";c.scrollTop=c.scrollHeight}}
  }}catch(_){{msg.textContent="맥에 닿지 않아요(맥이 꺼져 있거나 잠들었거나 Tailscale 이 꺼져 있을 수 있어요)."}}
  btn.disabled=false;btn.textContent="답 보내기"}}}}
function close_(){{md.classList.remove("on");document.body.style.overflow="";if(back)back.focus()}}
$(".row[data-i], li.idea[data-i]").forEach(r=>{{r.onclick=()=>open_(r);r.onkeydown=(e)=>{{if(e.key==="Enter"||e.key===" "){{e.preventDefault();open_(r)}}}}}});
document.getElementById("mx").onclick=close_;md.onclick=(e)=>{{if(e.target===md)close_()}};
document.addEventListener("keydown",(e)=>{{if(e.key==="Escape"&&md.classList.contains("on"))close_()}});
setInterval(()=>{{if(!md.classList.contains("on"))location.reload()}},300000);
}})();
</script></body></html>"""
    tmp = OUT.with_suffix(".tmp")
    tmp.write_text(page, encoding="utf-8")
    os.replace(tmp, OUT)
    return n, bad, part


if __name__ == "__main__":
    n, bad, part = build()
    print(n)
    for r in bad + part:
        print(r["s"], r["t"], r["name"], r["note"])
    try:  # 잠긴 주소에도 올림(12/18 · status_publish.on 이 있을 때만) · 실패해도 맥의 화면은 그대로
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import status_publish
        print(f"{NOW:%m/%d %H:%M} 올리기: {status_publish.publish()}")
    except Exception as e:  # noqa: BLE001
        print(f"올리기 오류({type(e).__name__})")
