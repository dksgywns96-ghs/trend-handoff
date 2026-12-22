#!/usr/bin/env python3
"""트렌드 사이트 '건강 검진' (총괄 관리 · 2026-12-08 · 비용 0 · 비밀번호 입력 없음)

check.py(아침 점검 · 사이트가 열리는지)를 그대로 부르고, 그 위에 더 봐요.
  ② 자료가 제때 들어왔는지(신선도) — 대시보드 수집 · 중국 읽기 · 맥 계정 수집 · 브리프 · 보기 사본
  ③ 자동 작업(launchd · 따라잡기) 마지막 결과
  ④ 화면에 실제로 나오는지 — 🏠 브리프 그림이 배포 주소에서 열리는지 · 그림 없음(ph) 비율
  ⑤ 도구가 실제로 되는지 — 다운로더 엔진(yt-dlp) 정보 읽기 · 엔진 나이
  ⑥ 자원 — 디스크 · 오늘 수동 배포 횟수(GitHub 무료 시간 아끼기)
  ⑦ 안전한 자동 고침(허용 목록만) — 보기 사본 · 자료 올리기 작업이 실패했으면 launchd kickstart 한 번
  ⑨ 놓침률 · 출처 장부 — misses.py(대시보드 · 월별 · 키워드 sources_status) · 월요일엔 주간 바깥 대조 보고(기록/바깥대조_주간_날짜.md)
  ⑩ 그림 빈칸 — thumbs.py(origin 임시 빌드 1초 · 목록마다 그림 있는 줄 몫 · 80% 미만 warn · 계정 추적 그림 파일 없음 · 4KB 미만)
  ⑫ 댓글 번역기 — tiktok_tool/logs/translate_log.jsonl(첫 줄 warning · 오늘 Gemini 대신 번역 횟수)
  ⑬ 멈춘 일 — 작업현황판.md 의 '⏸' 줄(다른 일 때문에 멈춘 일 · 끝나면 '끝난 일'로 옮김 · 남으면 하루 3번 다시 알림)
  ⑯ 계정 수집 꾸준함 — tracker.db 하루 받은 줄이 평소의 절반 아래인 날(성공인데 조용히 모자란 날)
  ⑮ 맥 인터넷 상태 — net_watch.py(60초) 기록 → net_report.py 분석 · 불안 비율 · 까닭 후보
  ⑭ 시간당 조회수 — data/market/vph.json 목록별 '지금 시간당' 비율(목표 70%) · 평균도 없는 줄 · 신선도(12/8 밤)
  ⑪ 설명 빈칸 — explain.py(origin 임시 빌드 · 영상 창 Claude 설명 · 브리프 카드 키워드 조사 · 90% 미만 warn · 기록/explain_latest.json tasks)
  ⑧ '나아질 점' 후보 — 고장은 아니지만 세션 일감이 될 만한 것(사용자 목표: 점검이 발전의 엔진)

결과: 화면 출력 + ops_check/기록/health_YYYY-MM-DD_HHMM.md + 기록/health_latest.json(바로 전 결과 · 같은 알림 반복 줄이기)
끝 코드: 0 = 정상 · 1 = 고장(bad) 있음 · 2 = 주의(warn)만
비공개 경로 값은 화면 · 기록에 쓰지 않아요(hide).
"""
import json, os, re, sqlite3, subprocess, sys, time, shutil
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check  # noqa: E402  (status · launchd · hide · AP · KST · TS · RENDER 재사용)
from check import KST, ROOT, AP, hide, status, launchd  # noqa: E402

HERE = Path(__file__).resolve().parent
OUT = HERE / "기록"
REPO = "dksgywns96-ghs/trend-dashboard"
CATCHUP = Path.home() / "Library/Application Support/ghs-catchup"
FIXABLE = {  # 자동 고침 허용 목록(kickstart 만 · 서버 kill 없음)
    "com.ghs.account-tracker-snapshot": "👁 보기 사본 올리기",
    "com.ghs.market-upload": "⬆️ 맥 자료 올리기",
}


def sh(args, timeout=60):
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout, r.stderr
    except Exception as e:
        return -1, "", type(e).__name__


def age_h(dt, now):
    return (now - dt).total_seconds() / 3600


def main():
    now = datetime.now(KST)
    today = now.strftime("%Y-%m-%d")
    yday = (now - timedelta(days=1)).strftime("%Y-%m-%d")
    hm = now.hour * 100 + now.minute
    rows, ideas, fixed = [], [], []

    def add(level, name, msg):
        rows.append((level, name, hide(msg)))

    # ① 사이트가 열리는지(check.py 그대로 · 기록 파일은 쓰지 않음)
    base_rows = []
    try:
        check.main(save=False, rows_out=base_rows)
    except Exception as e:
        base_rows.append(("bad", "① 기본 점검", f"check.py 실행 실패({type(e).__name__})"))
    rows.extend(base_rows)

    # ② 자료 신선도
    sh(["git", "-C", str(ROOT), "fetch", "-q", "origin", "main"], timeout=60)
    rc, out, _ = sh(["git", "-C", str(ROOT), "log", "-1", "--format=%cI", "origin/main", "--", "data/trends.db"])
    if rc == 0 and out.strip():
        t = datetime.fromisoformat(out.strip()).astimezone(KST)
        h = age_h(t, now)
        add("ok" if h < 30 else "bad", "② 대시보드 매일 수집(trends.db)", f"{t:%m/%d %H:%M} 커밋" + ("" if h < 30 else f" · {h:.0f}시간 동안 새 수집 없음"))
    else:
        add("warn", "② 대시보드 매일 수집(trends.db)", "커밋 기록을 못 읽었어요")

    # 중국 읽기(9시 · 놓치면 13시) → 맥 market_ext → 올리기(data/market)
    for site in ("bilibili", "douyin"):
        have = (ROOT / "market_ext" / f"{site}_{today}.json").exists()
        rc, out, _ = sh(["git", "-C", str(ROOT), "cat-file", "-e", f"origin/main:data/market/{site}_{today}.json"])
        up = rc == 0
        if have and up:
            add("ok", f"② 중국 읽기 · {site}", "오늘 것 읽고 올림까지 끝")
        elif hm < 1000:
            add("ok", f"② 중국 읽기 · {site}", "아직 읽는 시간 전후(10시 전) · 다음 검진에서 확인")
        elif have and not up:
            add("warn" if hm < 1400 else "bad", f"② 중국 읽기 · {site}", "맥에는 있는데 아직 GitHub 에 안 올라갔어요(자료 올리기 작업 확인)")
        else:
            add("warn" if hm < 1400 else "bad", f"② 중국 읽기 · {site}", "오늘 것이 아직 없어요" + (" · 13시 대안 회차 기다리는 중" if hm < 1400 else " · 9시 · 13시 둘 다 놓쳤어요"))

    # 맥 계정 수집(계정 추적 DB · 읽기 전용)
    db = ROOT / "account_tracker" / "data" / "tracker.db"
    if db.exists():
        try:
            c = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=10)
            for table, name, due in (("tt_video_daily", "TikTok 계정 수집", 930), ("ig_media_daily", "Instagram 계정 수집", 1000), ("channel_daily", "YouTube 계정 숫자", None)):
                mx = c.execute(f"SELECT max(date) FROM {table}").fetchone()[0]
                if due is None:  # YouTube 는 페이지를 열 때 모음(/api/auto) → 하루 늦는 건 주의 · 이틀 넘으면 고장
                    lvl = "ok" if mx in (today, yday) else "bad"
                    add(lvl, f"② {name}", f"마지막 {mx}" + (" · 페이지를 열 때만 모아서 하루 늦을 수 있어요" if mx == yday else ""))
                    if mx != today:
                        ideas.append(("👤 계정 추적", "실효성", "YouTube 채널 숫자는 계정 추적 페이지를 열 때만 모여요 → 아무도 안 연 날은 비어요. TikTok · IG 처럼 아침 정해진 시각 자동 수집(할당량 소량) 검토"))
                else:
                    ok = mx == today or hm < due
                    add("ok" if ok else "bad", f"② {name}", f"마지막 {mx}")
            c.close()
        except Exception as e:
            add("warn", "② 맥 계정 수집", f"DB 를 못 읽었어요({type(e).__name__})")

    stamp = ROOT / "account_tracker" / "logs" / "snapshot.stamp"
    if (ROOT / "account_tracker" / "snapshot.on").exists() and stamp.exists():
        h = (time.time() - stamp.stat().st_mtime) / 3600
        add("ok" if h < 2 else "bad", "② 계정 추적 보기 사본(30분마다)", f"마지막 {h*60:.0f}분 전" if h < 2 else f"{h:.1f}시간 동안 안 올라갔어요")

    latest = ROOT / "weekly_brief" / "latest.md"
    if latest.exists():
        d = (time.time() - latest.stat().st_mtime) / 86400
        add("ok" if d < 8 else "bad", "② 주간 브리프", f"{d:.1f}일 전 만듦" if d < 8 else f"{d:.0f}일째 새 브리프 없음(월 09:30 작업 확인)")

    rc, out, _ = sh(["gh", "run", "list", "--repo", "dksgywns96-ghs/youtube-monthly", "-L", "5", "--json", "conclusion,createdAt,workflowName,status"])
    try:
        runs = [r for r in json.loads(out or "[]") if r.get("status") == "completed"]
        if runs:
            r0 = runs[0]
            t = datetime.fromisoformat(r0["createdAt"].replace("Z", "+00:00")).astimezone(KST)
            okk = r0["conclusion"] == "success" and age_h(t, now) < 30
            add("ok" if okk else "bad", "② 월별 인기 영상(GitHub)", f"{r0['workflowName']} {r0['conclusion']} · {t:%m/%d %H:%M}")
    except Exception:
        add("warn", "② 월별 인기 영상(GitHub)", "실행 기록을 못 읽었어요")

    # ③ 자동 작업(launchd) · 따라잡기 기록
    rc, out, _ = sh(["launchctl", "list"])
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) == 3 and parts[2].startswith("com.ghs."):
            pid, ex, label = parts
            if pid != "-":  # 지금 돌고 있음(서버 등) → 정상
                continue
            if ex not in ("0",):
                add("bad", f"③ 자동 작업 {label}", f"마지막 실행 실패(종료 코드 {ex})")
                if label in FIXABLE:
                    rc2, _, _ = sh(["launchctl", "kickstart", f"gui/{os.getuid()}/{label}"])
                    fixed.append(f"{FIXABLE[label]}({label}) 다시 실행 " + ("보냄" if rc2 == 0 else "실패"))
    for log in sorted(CATCHUP.glob("*.log")):
        tail = log.read_text(encoding="utf-8", errors="ignore").strip().splitlines()[-1:] or [""]
        if "실패" in tail[0] or "포기" in tail[0]:
            add("bad", f"③ 따라잡기 {log.stem}", tail[0][:120])
    if not any(r[1].startswith("③") for r in rows):
        add("ok", "③ 자동 작업 · 따라잡기", "모두 마지막 실행 정상")

    # ④ 화면에 실제로 나오는지 — 🏠 브리프 그림
    briefs = sorted((ROOT / "data" / "market").glob("brief_*.json"))
    if briefs and AP:
        try:
            data = json.loads(briefs[-1].read_text(encoding="utf-8"))
            cards = []

            def walk(o):
                if isinstance(o, dict):
                    if "thumb_local" in o or "ph" in o:
                        cards.append(o)
                    for v in o.values():
                        walk(v)
                elif isinstance(o, list):
                    for v in o:
                        walk(v)
            walk(data)
            paths = [c["thumb_local"] for c in cards if isinstance(c.get("thumb_local"), str)]
            broken = 0
            for p in paths[:60]:
                p = p if p.startswith("data/market/") else "data/market/" + p.lstrip("/")
                code, _ = status(f"https://ghscontents.pages.dev/{AP}/{p}", timeout=20, method="HEAD")
                broken += code != 200
            ph = sum(1 for c in cards if c.get("ph"))
            add("ok" if broken == 0 else "bad", "④ 🏠 브리프 그림", f"{len(paths[:60])}장 중 {broken}장 깨짐 · 그림 대신 로고 카드 {ph}/{len(cards)}")
            if cards and ph / len(cards) > 0.25:
                ideas.append(("🔑 키워드 · 🎨 디자인", "디자인", f"브리프 카드 {len(cards)}개 중 {ph}개가 그림 없이 로고 카드예요 → 그림 찾기 단계(brief_images) 보강 후보"))
        except Exception as e:
            add("warn", "④ 🏠 브리프 그림", f"확인 못 했어요({type(e).__name__})")

    # ⑤ 도구가 실제로 되는지 — 다운로더 엔진
    ytdlp = shutil.which("yt-dlp") or "/opt/homebrew/bin/yt-dlp"
    rc, out, _ = sh([ytdlp, "--version"], timeout=30)
    ver = out.strip()
    if rc == 0 and re.fullmatch(r"\d{4}\.\d{2}\.\d{2}.*", ver):
        vd = datetime.strptime(ver[:10], "%Y.%m.%d").replace(tzinfo=KST)
        days = (now - vd).days
        rc, out, _ = sh([ytdlp, "--skip-download", "--no-warnings", "--print", "id", "https://www.youtube.com/watch?v=jNQXAC9IVRw"], timeout=60)
        works = rc == 0 and "jNQXAC9IVRw" in out
        add("ok" if works else "bad", "⑤ 다운로더 엔진(yt-dlp)", ("YouTube 정보 읽기 됨" if works else "YouTube 정보 읽기 실패") + f" · 버전 {ver}({days}일 전)")
        if days > 30:
            ideas.append(("⬇️ 다운로더", "기능", f"yt-dlp 가 {days}일 묵었어요 → 플랫폼이 바뀌면 받기가 깨져요. 업데이트(brew upgrade yt-dlp) 후 다운로더 세션 확인"))
    else:
        add("bad", "⑤ 다운로더 엔진(yt-dlp)", "yt-dlp 를 못 찾았어요")

    # ⑥ 자원
    du = shutil.disk_usage("/")
    free = du.free / du.total
    add("ok" if free > 0.1 else "bad", "⑥ 맥 저장 공간", f"남은 공간 {du.free/1e9:.0f}GB({free:.0%})")
    rc, out, _ = sh(["gh", "run", "list", "--repo", REPO, "-L", "40", "--json", "event,createdAt"])
    try:
        manual = [r for r in json.loads(out or "[]") if r["event"] == "workflow_dispatch"
                  and datetime.fromisoformat(r["createdAt"].replace("Z", "+00:00")).astimezone(KST).strftime("%Y-%m-%d") == today]
        n = len(manual)
        add("ok" if n <= 4 else "warn", "⑥ 오늘 수동 배포 횟수", f"{n}번" + (" · 많아요(무료 시간 아끼려면 묶어서 한 번에)" if n > 4 else ""))
    except Exception:
        pass

    # ⑦ 넘겨주기 점검(12/8 · 앞 단계에서 멈춘 채 다음 단계로 안 간 자료 · handoff.py · 지도 넘겨주기_지도.md)
    try:
        import handoff
        handoff.check(add, ideas, now)
    except Exception as e:
        add("warn", "⑦ 넘겨주기 점검", f"점검 실행 실패({type(e).__name__})")

    # ⑨ 놓침률(12/8 · 조회수 신뢰도 · misses.py · 대시보드 miss_rate · 월별 miss_log · 키워드 sources_status)
    try:
        import misses
        misses.check(add, ideas, now)
    except Exception as e:
        add("warn", "⑨ 놓침률", f"점검 실행 실패({type(e).__name__})")

    # ⑩ 그림 빈칸(12/8 · 사용자 지시 · thumbs.py · 화면이 그림 찾는 순서 그대로 목록마다 '그림 없는 줄' 몫 · 계정 추적 빈 그림 파일)
    try:
        import thumbs
        thumbs.check(add, ideas, now)
    except Exception as e:
        add("warn", "⑩ 그림 빈칸", f"점검 실행 실패({type(e).__name__})")

    # ⑪ 설명 빈칸(12/8 · 사용자 지시 · explain.py · 미리보기 창 '정보' 칸이 빈약한 곳 · Claude 설명 · 키워드 조사)
    try:
        import explain
        explain.check(add, ideas, now)
    except Exception as e:
        add("warn", "⑪ 설명 빈칸", f"점검 실행 실패({type(e).__name__})")

    # ⑫ 댓글 번역기(12/8 · 사용자 '번역이 클로드가 아닌 제미나이' · tiktok_tool/logs/translate_log.jsonl · 7일 · 첫 줄 warning)
    try:
        lp = os.path.join(ROOT, "tiktok_tool", "logs", "translate_log.jsonl")
        if os.path.exists(lp):
            L = [json.loads(x) for x in open(lp, encoding="utf-8") if x.strip()]
            today = now.strftime("%Y-%m-%d")
            T = [x for x in L if str(x.get("t", "")).startswith(today) and x.get("src") == "render"]
            gem = sum(1 for x in T if "claude" not in str(x.get("tr", "")))
            if L and L[0].get("warning"):
                add("warn", "⑫ 댓글 번역기", f"{L[0]['warning']} → 댓글 분석 세션")
            elif gem:
                add("warn", "⑫ 댓글 번역기", f"오늘 분석 {len(T)}번 중 Gemini 대신 번역 {gem}번 → 댓글 분석 세션(맥 번역 길 확인)")
            else:
                add("ok", "⑫ 댓글 번역기", f"오늘 분석 {len(T)}번 · 모두 Claude")
    except Exception as e:
        add("warn", "⑫ 댓글 번역기", f"점검 실행 실패({type(e).__name__})")

    # ⑬ 멈춘 일(12/8 · 사용자 '중단된 일 절대 잊지 않게') — 작업현황판.md 에서 '⏸' 로 시작하는 줄 = 다른 일 때문에 멈춘 일.
    #    끝나면 그 세션(또는 총괄)이 줄을 '끝난 일'로 옮겨요. 남아 있는 동안 하루 3번 검사 직원이 맡은 세션에 다시 알려요.
    try:
        bp = os.path.join(ROOT, "작업현황판.md")
        P = [x.strip()[1:].strip(" -") for x in open(bp, encoding="utf-8") if x.strip().lstrip("- ").startswith("⏸")]
        if P:
            for x in P:
                add("warn", "⑬ 멈춘 일", x[:160])
        else:
            add("ok", "⑬ 멈춘 일", "남은 것 없음")
    except Exception as e:
        add("warn", "⑬ 멈춘 일", f"점검 실행 실패({type(e).__name__})")

    # ⑭ 시간당 조회수(12/8 밤 · 사용자 지시 '시간당 조회수가 으뜸 지표' · ops_check/개선제안/시간당조회수_2026-12-08.md)
    #    키워드 data/market/vph.json 의 목록별 '지금 시간당' 비율(vph_pct · 목표 70%) · 평균이라도 있는 비율(any_pct · 목표 90%) · 자료 신선도.
    #    두 번 읽기 자료가 쌓이는 12/11 전에는 낮아도 ok(안내만).
    try:
        r = subprocess.run(["git", "-C", str(ROOT), "show", "origin/main:data/market/vph.json"], capture_output=True, text=True, timeout=30)
        V = json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip() else None
        if not V:
            add("warn", "⑭ 시간당 조회수", "data/market/vph.json 없음 → 키워드")
        else:
            L = V.get("lists") or {}
            low = sorted((k for k, x in L.items() if (x.get("rows") or 0) >= 5 and (x.get("vph_pct") or 0) < 70), key=lambda k: L[k].get("vph_pct") or 0)
            none = [k for k, x in L.items() if (x.get("rows") or 0) >= 5 and (x.get("any_pct") or 0) < 90]
            up = V.get("updated") or ""
            try:
                stale = (now - datetime.fromisoformat(up)).total_seconds() / 3600 > 30
            except Exception:
                stale = False
            tot = sum(x.get("rows") or 0 for x in L.values())
            nowv = sum(x.get("vph") or 0 for x in L.values())
            msg = f"목록 {len(L)}개 · 영상 {tot}줄 중 지금 시간당 {nowv}({round(100 * nowv / tot) if tot else 0}%)"
            grace = now < datetime(2026, 12, 11, tzinfo=KST)
            if stale:
                add("warn", "⑭ 시간당 조회수", f"vph.json 이 30시간 넘게 그대로({up}) → 키워드")
            elif (low or none) and not grace:
                add("warn", "⑭ 시간당 조회수", msg + f" · 지금 시간당 70% 미만 {len(low)}개(예: {', '.join(low[:4])}) · 평균도 없는 줄 많은 목록 {len(none)}개")
                ideas.append(("🔑 키워드 · 👤 계정 추적", "정확도", f"시간당 '지금' 값이 모자란 목록: {', '.join(low[:6])} → 두 번 읽기 · 읽은 시각 분까지 · 올린 시각 채우기"))
            else:
                add("ok", "⑭ 시간당 조회수", msg + (" · 12/11 까지는 쌓이는 중" if grace else ""))
    except Exception as e:
        add("warn", "⑭ 시간당 조회수", f"점검 실행 실패({type(e).__name__})")

    # ⑮ 맥 인터넷 상태(12/14 · 사용자 지시 '불안해질 때마다 기록 · 학습' · net_watch.py 60초 · net_report.py)
    try:
        import subprocess as _sp, json as _json
        _sp.run(["python3", "-B", str(Path(__file__).resolve().parent / "net_report.py")], capture_output=True, timeout=60)
        _f = Path(__file__).resolve().parent / "기록" / "net_summary.json"
        if not _f.exists():
            add("warn", "⑮ 인터넷 기록", "net_summary.json 없음 → net_watch(launchd com.ghs.net-watch) 확인")
        else:
            _n = _json.loads(_f.read_text())
            _age = (datetime.now() - datetime.fromisoformat(_n["last"].replace(" ", "T"))).total_seconds() / 60
            _m = f"기록 {_n['n']}번 · 불안 {_n['events']}번 · 합계 {_n['bad_min']}분({_n['pct']}%)" + (f" · 가장 많은 까닭: {_n['top_cause']}" if _n.get("top_cause") else "")
            if _age > 15:
                add("warn", "⑮ 인터넷 기록", f"기록기가 {int(_age)}분째 멈춤(com.ghs.net-watch) · " + _m)
            elif _n["now_bad"]:
                add("warn", "⑮ 인터넷 기록", "지금 인터넷이 불안해요 · " + _m + " · 분석 ops_check/기록/net_분석.md")
            elif _n["pct"] >= 2:
                add("warn", "⑮ 인터넷 기록", _m + " · 2% 넘게 불안 → 해결 방안은 ops_check/기록/net_분석.md")
            else:
                add("ok", "⑮ 인터넷 기록", _m)
    except Exception as e:
        add("warn", "⑮ 인터넷 기록", f"점검 실행 실패({type(e).__name__})")

    # ⑯ 계정 수집 꾸준함(12/14 · 'TikTok 처럼 받은 게 적은데 성공으로 끝난 날'을 잡기 · IG 가 6일째 0곳이어도 조용했던 일)
    try:
        _db = ROOT / "account_tracker" / "data" / "tracker.db"
        _c = sqlite3.connect(f"file:{_db}?mode=ro", uri=True, timeout=10)
        _msgs, _bad = [], False
        for _t, _nm in (("tt_video_daily", "TikTok"), ("ig_media_daily", "Instagram"), ("channel_daily", "YouTube")):
            _r = dict(_c.execute(f"SELECT date, count(*) FROM {_t} WHERE date >= date('now','-9 day','localtime') GROUP BY date").fetchall())
            _days = [(datetime.now() - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(1, 8)]  # 어제부터 7일(오늘은 진행 중)
            _vals = sorted(v for v in (_r.get(d, 0) for d in _days) if v)
            _med = _vals[len(_vals) // 2] if _vals else 0
            _low = [d[5:] for d in _days if _med >= 20 and _r.get(d, 0) < _med * 0.5]
            if _low:
                _bad = True
                _msgs.append(f"{_nm} 받은 줄이 평소({_med})의 절반 아래였던 날: {', '.join(_low)}")
        _c.close()
        add("warn" if _bad else "ok", "⑯ 계정 수집 꾸준함", " · ".join(_msgs) if _bad else "최근 7일 TikTok · IG · YouTube 모두 평소의 절반 이상 받음")
    except Exception as e:
        add("warn", "⑯ 계정 수집 꾸준함", f"점검 실행 실패({type(e).__name__})")

    # ⑰ 배포 막힘(12/14 · 13:31~14:2x 배포가 실패한 채 화면이 12:51 판에 멈췄던 일 · gh 로 최근 실행을 읽음 · 읽기만)
    try:
        import mac_deploy  # 12/17~ 배포는 맥 · 맥 방식이면 catchup 기록을 봄
        _mac = mac_deploy.status()
        if _mac:
            add(_mac[0], "⑰ 배포 막힘", _mac[1])
            raise StopIteration
        _r = subprocess.run(["gh", "run", "list", "--workflow", "daily-collect", "--limit", "12", "--json",
                             "conclusion,status,createdAt"], cwd=str(ROOT), capture_output=True, text=True, timeout=40)
        _runs = json.loads(_r.stdout or "[]") if _r.returncode == 0 else None
        if _runs is None:
            add("warn", "⑰ 배포 막힘", "gh 로 실행 목록을 못 읽음(로그인 · 인터넷 확인)")
        else:
            _done = [x for x in _runs if x.get("status") == "completed"]
            _fails = 0
            for x in _done:  # 가장 최근부터 연속 실패 수
                if x.get("conclusion") in ("failure", "timed_out"):
                    _fails += 1
                else:
                    break
            _last_ok = next((x["createdAt"] for x in _done if x.get("conclusion") == "success"), None)
            _age = ""
            if _last_ok:
                _t = datetime.strptime(_last_ok, "%Y-%m-%dT%H:%M:%SZ") + timedelta(hours=9)
                _age = f" · 마지막 성공 {_t:%m/%d %H:%M}"
            if _fails >= 2:
                add("bad", "⑰ 배포 막힘", f"배포가 연속 {_fails}번 실패했어요{_age} → `gh run view --log-failed` 로 까닭 확인 · 대시보드 세션에 일감")
            elif _fails == 1:
                add("warn", "⑰ 배포 막힘", f"가장 최근 배포 1번 실패{_age} → 다음 회차가 성공하는지 확인")
            else:
                add("ok", "⑰ 배포 막힘", f"최근 배포 정상{_age}")
    except StopIteration:
        pass
    except Exception as e:
        add("warn", "⑰ 배포 막힘", f"점검 실행 실패({type(e).__name__})")

    # ⑱ 사용 측정(12/14 · D1 events · usage_read.py 읽기 전용 · 탭 · 칸 · 카드 이름 횟수만 · 개인정보 없음)
    try:
        _r = subprocess.run(["python3", "-B", str(ROOT / "usage_read.py"), "7"], cwd=str(ROOT), capture_output=True, text=True, timeout=60)
        _u = json.loads((_r.stdout or "{}").strip().splitlines()[-1]) if _r.stdout.strip() else {}
        if _u.get("error") or not _u:
            add("warn", "⑱ 사용 측정", "읽기 실패 · " + str(_u.get("error", "출력 없음"))[:80])
        else:
            _days = len(_u.get("by_day") or {})
            if _days < 5:
                add("ok", "⑱ 사용 측정", f"쌓는 중({_days}일째 · 총 {_u.get('total', 0)}회) · 5일 넘으면 안 눌린 탭을 알려요")
            else:
                _un = _u.get("unused_tabs") or []
                add("ok" if not _un else "warn", "⑱ 사용 측정", f"최근 7일 {_u.get('total', 0)}회 · " + (f"한 번도 안 눌린 탭 {len(_un)}개: " + ", ".join(_un[:8]) if _un else "모든 탭이 한 번 이상 눌림"))
                if _un:
                    ideas.append(("트렌드 대시보드 · 화면·빌드·배포", "사용 측정", "7일 동안 안 눌린 탭: " + ", ".join(_un[:8]) + " → 필요 없으면 줄이고 필요하면 눈에 띄게(제안)"))
    except Exception as e:
        add("warn", "⑱ 사용 측정", f"점검 실행 실패({type(e).__name__})")

    # ⑲ IP 표본 점유율(12/14 · 외부 통계 Let's Play Index 대비 우리 표본 · data/market/ip_sample.json · 읽기만)
    try:
        _d = json.loads((ROOT / "data" / "market" / "ip_sample.json").read_text(encoding="utf-8"))
        _ext = _d.get("ext") or {}
        _rows = [r for r in (_ext.get("rows") or []) if isinstance(r, dict) and (r.get("ext_videos_7d") or 0) >= 100]
        _low = sorted([r for r in _rows if (r.get("coverage") or 0) < 0.05], key=lambda r: -(r.get("ext_videos_7d") or 0))
        _age = (datetime.now().date() - datetime.strptime(str(_ext.get("date") or "2000-01-01")[:10], "%Y-%m-%d").date()).days
        _msg = f"외부 통계 {_ext.get('date')} 기준 " + (f"· 점유율 5% 미만 {len(_low)}개: " + ", ".join(f"{r['ip']} {r['coverage']*100:.1f}%" for r in _low[:5]) if _low else "· 모든 IP 점유율 5% 이상")
        if _age > 9:
            add("warn", "⑲ IP 표본 점유율", f"외부 통계 자료가 {_age}일 묵음(주 1회 월요일 읽기 확인) · " + _msg)
        else:
            add("ok" if not _low else "warn", "⑲ IP 표본 점유율", _msg)
        if _low:
            ideas.append(("키워드 랭킹 · 자료 만들기", "표본 점유율", "외부 통계 대비 우리 표본이 5% 미만인 IP: " + ", ".join(r["ip"] for r in _low[:5]) + " → 해당 분야 크리에이터를 추적 채널에 더해 표본 넓히기(제안)"))
    except FileNotFoundError:
        add("warn", "⑲ IP 표본 점유율", "ip_sample.json 없음(키워드 세션 자료)")
    except Exception as e:
        add("warn", "⑲ IP 표본 점유율", f"점검 실행 실패({type(e).__name__})")

    # ⑳ 조회수 정확도(12/14 · 사용자 요청 '조회수 신뢰도 검수') — 오늘 views_check 의 대시보드 읽은 값 vs YouTube 지금 값(videos.list 50개당 1단위 · 키 값은 출력 안 함)
    try:
        import urllib.request as _ur, statistics as _st
        _vc = json.loads((ROOT / "data" / "market" / f"views_check_{datetime.now(KST).strftime('%Y-%m-%d')}.json").read_text(encoding="utf-8"))
        _key = ""
        for _l in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
            if _l.startswith("YOUTUBE_API_KEY="):
                _key = _l.split("=", 1)[1].strip().strip("\"'")
        # 12/14 대시보드 세션 분석: 56% 는 '재는 방법' 탓(옛 날 순위표의 3~7일 전 값이 섞임) → 화면 기준(읽은 지 30시간 안)과 7일 전체를 따로 재요
        _now = datetime.now(KST)
        _rec, _old = [], []
        for _i in _vc.get("items", []):
            if _i.get("platform") != "youtube":
                continue
            for _r in _i.get("reads", []):
                if _r.get("src") == "dashboard" and _r.get("views"):
                    try:
                        _age = (_now - datetime.fromisoformat(_r["read_at"])).total_seconds() / 3600
                    except Exception:
                        _age = 999
                    (_rec if _age <= 30 else _old).append((_i["id"], _r["views"]))
        _rec, _old = _rec[:100], _old[:50]

        def _cmp(_its):
            _u = "https://www.googleapis.com/youtube/v3/videos?part=statistics&id=" + ",".join(i for i, _ in _its) + "&key=" + _key
            _live = {x["id"]: int(x["statistics"].get("viewCount", 0)) for x in json.load(_ur.urlopen(_u, timeout=30)).get("items", [])}
            return [(v - _live[i]) / _live[i] * 100 for i, v in _its if _live.get(i)]
        if not _key or len(_rec) < 10:
            add("warn", "⑳ 조회수 정확도", f"비교할 영상 {len(_rec)}개뿐(키 없음 또는 최근 30시간 안 읽은 표본 부족)")
        else:
            _d = []
            for _k in range(0, len(_rec), 50):
                _d += _cmp(_rec[_k:_k + 50])
            _in20 = sum(abs(x) <= 20 for x in _d) / len(_d) * 100
            _msg = f"화면 기준(읽은 지 30시간 안) {len(_d)}개 vs 실제 · 중앙값 {_st.median(_d):+.1f}% · ±20% 안 {_in20:.0f}%"
            if len(_old) >= 10:
                _d2 = _cmp(_old)
                _msg += f" · 참고 옛 날 값 {len(_d2)}개 ±20% 안 {sum(abs(x) <= 20 for x in _d2) / len(_d2) * 100:.0f}%(읽은 지 오래될수록 큼)"
            add("ok" if _in20 >= 85 else "warn", "⑳ 조회수 정확도", _msg)
    except FileNotFoundError:
        add("warn", "⑳ 조회수 정확도", "오늘 views_check 없음(키워드 자료)")
    except Exception as e:
        add("warn", "⑳ 조회수 정확도", f"점검 실행 실패({type(e).__name__})")

    # ㉑ 놓친 영상(12/14 · 사용자 '왜 이 영상이 집계에 없나' · ops_check/recall.py · API 0): 씨앗 영상이 월별 · 전체 기간에 있나 + 바깥 큰 영상 대조
    try:
        sys.path.insert(0, str(Path(__file__).parent))
        import importlib, recall as _rc
        importlib.reload(_rc)
        _o = _rc.run()
        _bad = [x for x in _o["seeds"] if not x["ok"]]
        _a = _o["auto"]
        _txt = f"씨앗 {len(_o['seeds']) - len(_bad)}/{len(_o['seeds'])} 들어 있음 · 바깥 큰 영상 대조 {_a['found']}/{_a['checked']}({_a['rate']}%)" if _a["checked"] else "바깥 자료 없음"
        if _bad:
            add("warn", "㉑ 놓친 영상", _txt + " · 씨앗 빠짐: " + ", ".join(x["id"] + "(" + "/".join(x["causes"]) + ")" for x in _bad))
            ideas.append(("유튜브 월별 인기 영상", "놓친 영상", "씨앗 영상이 월별 목록에 없음 → 그 달 '전체' 목록 다시 채우기 · 롱폼 검색 구간 추가 · recall 재확인(ops_check/recall.py)"))
        elif _a["checked"] and (_a["rate"] or 0) < 80:
            add("warn", "㉑ 놓친 영상", _txt)
        else:
            add("ok", "㉑ 놓친 영상", _txt)
    except Exception as e:
        add("warn", "㉑ 놓친 영상", f"점검 실행 실패({type(e).__name__})")

    # ㉒ 놓침 대조 3종(12/14 · 키워드 data/market/recall_ip · recall_music · recall_hashtag.json · 읽기만)
    try:
        _m = ROOT / "data" / "market"
        _ip = json.loads((_m / "recall_ip.json").read_text(encoding="utf-8"))
        _mu = json.loads((_m / "recall_music.json").read_text(encoding="utf-8"))
        _ht = json.loads((_m / "recall_hashtag.json").read_text(encoding="utf-8"))
        _a, _b = _ip.get("recall_pct"), _mu.get("recall_pct")
        _c = ((_ht.get("tiktok") or {}).get("recall_pct"), (_ht.get("instagram") or {}).get("recall_pct"))
        _nd = len(_ip.get("not_in_ip_dict") or [])
        _msg = f"IP {_a}%(사전 밖 큰 게임 {_nd}개) · 음원 {_b}% · 해시태그 TikTok {_c[0]}% · IG {_c[1]}%(성격이 달라 낮은 게 정상)"
        add("ok" if (_a or 0) >= 50 and (_b or 0) >= 50 else "warn", "㉒ 놓침 대조(IP · 음원 · 해시태그)", _msg)
        if (_a or 0) < 50 and _nd:
            ideas.append(("트렌드 대시보드", "IP 사전", f"외부 상위 게임 중 IP 사전에 없는 {_nd}개 → rules/ip_dict.json 에 추가(별칭은 recall_ip.json 이름 그대로)"))
        if (_b or 0) < 50:
            ideas.append(("음악 팀", "음원 대조율", f"외부 차트 위 10곡 중 우리 음원 목록에 든 비율 {_b}% → 빠진 곡(recall_music.json missed_top)을 나라별 목록에 넣는 방법"))
    except FileNotFoundError:
        add("warn", "㉒ 놓침 대조(IP · 음원 · 해시태그)", "recall_*.json 아직 없음(키워드 자료)")
    except Exception as e:
        add("warn", "㉒ 놓침 대조(IP · 음원 · 해시태그)", f"점검 실행 실패({type(e).__name__})")

    # ㉓ 화면이 담은 몫(12/14 · 대시보드 data/view_coverage.json · lists.now = '지금 뜨는 것' · 읽기만)
    try:
        _vc = json.load(open(os.path.join(ROOT, "data", "view_coverage.json"), encoding="utf-8"))
        _parts, _bad = [], []
        for _pf, _nm in (("youtube", "YouTube"), ("tiktok", "TikTok"), ("instagram", "Instagram")):
            _now = ((_vc.get("platforms", {}).get(_pf, {}) or {}).get("lists", {}) or {}).get("now")
            if not _now:
                continue
            _r = _now.get("ratio")
            _st = _now.get("ratio_strict")
            _parts.append(f"{_nm} {round((_r or 0)*100)}%" + (f"(엄격 {round(_st*100)}%)" if _st is not None else ""))
            if (_r or 0) < 0.5:
                _bad.append(_nm)
        add("warn" if _bad else "ok", "㉓ 화면이 담은 몫('지금 뜨는 것')", (" · ".join(_parts) or "자료 없음") + (f" · 50% 미만: {', '.join(_bad)}" if _bad else ""))
    except FileNotFoundError:
        add("warn", "㉓ 화면이 담은 몫('지금 뜨는 것')", "view_coverage.json 아직 없음(배포 뒤 커밋)")
    except Exception as e:
        add("warn", "㉓ 화면이 담은 몫('지금 뜨는 것')", f"점검 실행 실패({type(e).__name__})")

    # ㉕ 플랫폼 점수표(12/14 · 총괄 · API 0 · scorecard.py) — 여섯 플랫폼을 같은 5칸 잣대로 견줌. 항상 ok(정보 줄) · 측정 칸 수가 줄면 warn
    try:
        import subprocess as _sp, json as _js
        _sp.run([sys.executable, str(Path(__file__).resolve().parent / "scorecard.py"), "--json"], capture_output=True, timeout=60)
        _sc = _js.loads((Path(__file__).resolve().parent / "기록" / "scorecard_latest.json").read_text(encoding="utf-8"))
        _parts = [f"{n} {r['측정칸']}" for n, r in _sc["rows"].items()]
        _tot = sum(int(r["측정칸"].split("/")[0]) for r in _sc["rows"].values())
        _den = sum(int(r["측정칸"].split("/")[1]) for r in _sc["rows"].values())
        add("ok", "㉕ 플랫폼 점수표(재고 있는 칸/필요한 칸)", f"합계 {_tot}/{_den} · " + " · ".join(_parts) + " · 자세히 ops_check/기록/scorecard_latest.json")
    except Exception as e:
        add("warn", "㉕ 플랫폼 점수표", f"점검 실행 실패({type(e).__name__})")

    # ㉖ 맥 claude 로그인(12/15 · 총괄 · 비용 0 · 토큰 안 씀) — 만료되면 AI 설명 · 브리프 · IP 요약 · 분위기 자동 작업이 전부 멈춰요(12/15 14시 만료 사례)
    try:
        import json as _js2
        _rc, _out, _err = sh(["claude", "auth", "status"], timeout=30)
        _st = _js2.loads(_out) if _out.strip().startswith("{") else {}
        if _st.get("loggedIn"):
            add("ok", "㉖ 맥 claude 로그인", f"로그인됨({_st.get('authMethod','?')})")
        else:
            add("warn", "㉖ 맥 claude 로그인", "로그인 만료 — AI 설명 · 브리프 · IP 요약이 멈춰요. 사용자가 맥 터미널에서 `claude auth login` 필요(총괄에 알림)")
    except Exception as e:
        add("warn", "㉖ 맥 claude 로그인", f"점검 실행 실패({type(e).__name__})")

    # ㉔ 소스별 마지막 읽은 날 공백(12/14 · 비서 읽기 · market_ext/이름_날짜.json · 읽기만)
    try:
        import re as _re, glob as _gl, datetime as _dt
        _limits = {"bilibili": 2, "douyin": 2, "ytcharts": 2, "music_charts": 2, "instagram_personal": 2, "tt_reread": 2, "spytrend": 5, "hypeauditor": 9, "letsplayindex": 9}
        _today = _dt.date.today(); _late = []; _parts = []
        for _src, _lim in _limits.items():
            _ds = []
            for _f in _gl.glob(os.path.join(ROOT, "market_ext", _src + "_*.json")):
                _m = _re.search(r"(\d{4}-\d{2}-\d{2})", os.path.basename(_f))
                if _m:
                    _ds.append(_dt.date.fromisoformat(_m.group(1)))
            if not _ds:
                _late.append(f"{_src} 없음"); continue
            _gap = (_today - max(_ds)).days
            _parts.append(f"{_src} {_gap}일")
            if _gap > _lim:
                _late.append(f"{_src} {_gap}일 공백")
        add("warn" if _late else "ok", "㉔ 읽기 소스 마지막 읽은 날 공백", ("늦은 곳: " + ", ".join(_late)) if _late else " · ".join(_parts))
    except Exception as e:
        add("warn", "㉔ 읽기 소스 마지막 읽은 날 공백", f"점검 실행 실패({type(e).__name__})")

    # ㉗ 막힌 읽기(12/16 · 사용자 지시 · blocked.py · 파일 안의 blocked/stopped · 아주 작은 파일 · 대응 market_ext/막혔을_때.md)
    try:
        import blocked as _bl
        _bl.check(add, ideas, now)
    except Exception as e:
        add("warn", "㉗ 막힌 읽기", f"점검 실행 실패({type(e).__name__})")

    # ㉘ 외부 더블 체크(12/16 · 사용자 지시 '하루 2번 외부 사이트와 비교' · double_check.py · 10:50 · 18:50 회차만 · 읽기만)
    try:
        import double_check as _dc
        _dc.check(add, ideas, now)
    except Exception as e:
        add("warn", "㉘ 외부 더블 체크", f"점검 실행 실패({type(e).__name__})")

    # ㉚ 학습 칸 멈춤(12/18 · 사용자 지시 '반복되는 이유 검토해 개선' · stuck.py · 분석 중 · 채널 대기 · 저장 실패)
    try:
        import stuck as _st
        _st.check(add, ideas, now)
    except Exception as e:
        add("warn", "㉚ 학습 칸 멈춤", f"점검 실행 실패({type(e).__name__})")

    # ㉜ 음악 영상 있는 곡 비율(12/22 · 사용자 지시 '음악은 무조건 영상으로' · music_video.py · 읽기만)
    try:
        import music_video as _mv
        _mv.check(add, ideas, now)
    except Exception as e:
        add("warn", "㉜ 음악 영상", f"점검 실행 실패({type(e).__name__})")

    # ㉝ 자동 작업 밀림 · ㉞ 주간 브리프 빠진 칸(12/22 · 사용자 지시 '잠자기 뒤 차례로 따라잡기' · catchup_health.py · 읽기만)
    try:
        import catchup_health as _ch
        _ch.check(add, ideas, now)
    except Exception as e:
        add("warn", "㉝ 자동 작업 밀림", f"점검 실행 실패({type(e).__name__})")

    # ㉛ 다운로더 받기 실패(12/19 · 다운로더 📈 제안 · youtube_downloader/jobs.jsonl · 최근 24시간 · 읽기만)
    try:
        import dl_jobs as _dl
        _dl.check(add, ideas, now)
    except Exception as e:
        add("warn", "㉛ 다운로더 받기", f"점검 실행 실패({type(e).__name__})")

    # ㉙ 댓글 '주소만 넣기' 요청이 30분 넘게 안 읽힘(12/16 · 비서 2 의 comment_wait.py 감시가 꺼졌을 수 있음)
    try:
        import comment_wait as _cw, time as _t
        try:  # 12/21: 일부러 미룬 요청(market_ext/comment_deferred.json · 날짜가 지나면 다시 경고)은 뺌
            _df = json.loads((ROOT / "market_ext" / "comment_deferred.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _df = {}
        _today = now.strftime("%Y-%m-%d") if hasattr(now, "strftime") else ""
        late = [r for r in _cw.pending() if _t.time() - float(r.get("at", 0)) > 1800
                and not (isinstance(_df.get(r.get("rid")), dict) and str(_df[r["rid"]].get("until", "")) >= _today)]
        if late:
            add("warn", "㉙ 댓글 요청", f"{len(late)}개가 30분 넘게 안 읽힘")
            ideas.append(("총괄 비서 2", "댓글 요청 밀림", "market_ext/댓글_읽는법.md 대로 읽고 ops_check/comment_wait.py 감시를 다시 켜기"))
        else:
            add("ok", "㉙ 댓글 요청", "밀린 요청 없음")
    except Exception as e:
        add("warn", "㉙ 댓글 요청", f"점검 실행 실패({type(e).__name__})")

    # 정리 · 기록
    bad = [r for r in rows if r[0] == "bad"]
    warn = [r for r in rows if r[0] == "warn"]
    head = "✅ 모두 정상" if not bad and not warn else (f"❌ 문제 {len(bad)}건" + (f" · 주의 {len(warn)}건" if warn else "")) if bad else f"⚠️ 주의 {len(warn)}건"
    icon = {"ok": "✅", "warn": "⚠️", "bad": "❌"}
    lines = [f"# 건강 검진 {now:%Y-%m-%d %H:%M} — {head}", ""]
    lines += [f"- {icon[l]} **{n}**: {m}" for l, n, m in rows]
    if fixed:
        lines += ["", "## 자동 고침(허용 목록 · kickstart 한 번)"] + [f"- 🔧 {f}" for f in fixed]
    lines += ["", "## 나아질 점 후보(고장 아님 · 총괄이 세션 일감으로 판단)"]
    lines += [f"- 💡 [{who} · {kind}] {msg}" for who, kind, msg in ideas] or ["- (이번 검진에서 자동으로 찾은 것 없음)"]
    text = hide("\n".join(lines))
    OUT.mkdir(exist_ok=True)
    (OUT / f"health_{now:%Y-%m-%d_%H%M}.md").write_text(text + "\n", encoding="utf-8")
    prev = {}
    pj = OUT / "health_latest.json"
    if pj.exists():
        try:
            prev = json.loads(pj.read_text(encoding="utf-8"))
        except Exception:
            prev = {}
    cur_bad = sorted(f"{n}: {m}" for l, n, m in rows if l == "bad")
    new_bad = [b for b in cur_bad if b not in prev.get("bad", [])]
    pj.write_text(json.dumps({"at": now.isoformat(timespec="minutes"), "head": head, "bad": cur_bad,
                              "warn": sorted(f"{n}: {m}" for l, n, m in rows if l == "warn"),
                              "new_bad": new_bad, "fixed": fixed,
                              "ideas": [f"[{w} · {k}] {m}" for w, k, m in ideas]}, ensure_ascii=False, indent=1), encoding="utf-8")
    # 간단 출력(12/14 · 볼륨 줄이기): 정상은 한 줄로 묶고, 바로 전 검진과 같은 주의는 이름만 · 새로 생긴 것 · 고장만 자세히
    # 전체 글은 기록 파일(위)에 그대로 · 화면에 전부 보려면 --full
    prev_warn = {w.split(": ", 1)[0] for w in prev.get("warn", [])}
    new_warn = [(n, m) for l, n, m in rows if l == "warn" and n not in prev_warn]
    old_warn = [n for l, n, m in rows if l == "warn" and n in prev_warn]
    ok_names = [n for l, n, m in rows if l == "ok"]
    slim = [f"# 건강 검진 {now:%Y-%m-%d %H:%M} — {head}", ""]
    slim += [f"- ❌ **{n}**: {m}" for l, n, m in rows if l == "bad"]
    slim += [f"- ⚠️ 🆕 **{n}**: {m}" for n, m in new_warn]
    if old_warn:
        from collections import Counter as _C
        _c = _C(old_warn)
        slim.append(f"- ⚠️ 계속(바로 전과 같음 · {len(old_warn)}건): " + " · ".join(n + (f" ×{k}" if k > 1 else "") for n, k in _c.items()) + "  → 자세한 글은 기록 파일")
    slim.append(f"- ✅ 정상 {len(ok_names)}건(이름은 기록 파일)")
    if fixed:
        slim += [f"- 🔧 {f}" for f in fixed]
    slim += [f"- 💡 [{w} · {k}] {m}" for w, k, m in ideas][:6]
    if len(ideas) > 6:
        slim.append(f"- 💡 …외 {len(ideas) - 6}건(기록 파일)")
    print(text if "--full" in sys.argv else hide("\n".join(slim)))
    # 오래된 기록 정리: health_*.md 는 3일치만(이 파일들은 이 점검이 만든 것 · 최신 health_latest.json 은 그대로)
    try:
        cutoff = time.time() - 3 * 86400
        for f in OUT.glob("health_20*.md"):
            if f.stat().st_mtime < cutoff:
                f.unlink()
    except Exception:
        pass
    return 1 if bad else (2 if warn else 0)


if __name__ == "__main__":
    sys.exit(main())
