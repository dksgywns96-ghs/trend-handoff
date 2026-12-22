#!/usr/bin/env python3
"""트렌드 사이트 아침 점검 (총괄 관리 · 비용 0 · 비밀번호 입력 없음)

- 여섯 사이트가 열리는지, 잠금이 제대로 걸려 있는지, 밤사이 자동 작업이 성공했는지 봐요.
- 댓글 분석(Render 무료)은 15분 동안 안 쓰면 잠들어서 첫 접속이 30초~1분 넘게 걸려요.
  그래서 바로 "고장"이라 하지 않고, 먼저 깨운 뒤 최대 약 3분 동안 다시 확인해요.
  늦게라도 열리면 "정상(깨우는 데 N초)"으로, 끝까지 안 열릴 때만 고장으로 알려요.
- 비공개 경로 값은 .env 에서 읽기만 하고 화면 · 기록에 쓰지 않아요.
- 결과는 화면에 출력하고 ops_check/기록/YYYY-MM-DD.md 에도 남겨요(git 밖).
"""
import json, os, re, subprocess, sys, time, urllib.request, urllib.error, ssl
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KST = timezone(timedelta(hours=9))
TS = "https://macbook-pro.tail7096fd.ts.net"
RENDER = "https://comment-analyzer-x6c3.onrender.com"
UA = {"User-Agent": "trend-ops-check/1.0"}
CTX = ssl.create_default_context()

def access_path():
    m = re.search(r"^ACCESS_PATH=(.*)$", (ROOT / ".env").read_text(encoding="utf-8"), re.M)
    return m.group(1).strip().strip('"').strip("'") if m else ""

AP = access_path()

def hide(s):
    return s.replace(AP, "<비공개경로>") if AP else s

def status(url, timeout=30, method="GET"):
    """(상태 코드, 걸린 초). 연결 실패면 코드 0."""
    t = time.time()
    try:
        req = urllib.request.Request(url, headers=UA, method=method)
        with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
            r.read(2048)
            return r.status, time.time() - t
    except urllib.error.HTTPError as e:
        return e.code, time.time() - t
    except Exception:
        return 0, time.time() - t

def wake_render():
    """댓글 분석 서버 깨우기: 최대 4번 · 사이 20초 쉼 · 한 번에 60초까지 기다림(합계 약 3~5분)."""
    start = time.time()
    for i in range(4):
        code, _ = status(f"{RENDER}/api/auth", timeout=60)
        if code == 200:
            return True, time.time() - start
        time.sleep(20)
    return False, time.time() - start

def launchd(label):
    r = subprocess.run(["launchctl", "print", f"gui/{os.getuid()}/{label}"], capture_output=True, text=True)
    if r.returncode != 0:
        return "등록 안 됨", None
    st = re.search(r"^\s*state = (\S+)", r.stdout, re.M)
    ex = re.search(r"last exit code = (\S+)", r.stdout)
    return (st.group(1) if st else "?"), (ex.group(1) if ex else None)

def main(save=True, rows_out=None):
    """save=False: 기록 파일을 쓰지 않음(health.py 가 부를 때 · 아침 기록을 덮지 않게). rows_out: 결과 줄을 받아 갈 목록."""
    now = datetime.now(KST)
    rows = []  # (단계, 표시, 내용)
    def add(level, name, msg):
        rows.append((level, name, hide(msg)))

    # 1) 댓글 분석 먼저 깨우기(다른 점검 하는 동안 깨어나도록 가장 먼저)
    ok, secs = wake_render()
    if ok and secs < 15:
        add("ok", "💬 댓글 분석", "정상")
    elif ok:
        add("ok", "💬 댓글 분석", f"정상 · 무료 서버가 잠들어 있어서 깨우는 데 {secs:.0f}초 걸렸어요(고장 아님)")
    else:
        add("bad", "💬 댓글 분석", f"{secs/60:.0f}분 동안 깨워도 열리지 않아요 · Render 상태 확인 필요")

    # 2) 묶은 주소(새 주소) 안 사이트들
    if not AP:
        add("bad", "📈 묶은 주소", ".env 에 ACCESS_PATH 가 없어서 확인 못 했어요")
    else:
        base = f"https://ghscontents.pages.dev/{AP}/"
        for name, sub in [("📈 대시보드", ""), ("📺 월별 인기 영상", "monthly/"), ("🔑 키워드 랭킹", "keyword/"), ("💬 댓글(새 주소 안)", "comments/api/auth")]:
            code, t = status(base + sub, timeout=90)
            add("ok" if code == 200 else "bad", name, "정상" if code == 200 else f"열리지 않아요(코드 {code})")
        code, _ = status("https://ghscontents.pages.dev/")
        add("ok" if code in (200, 404) else "warn", "🔒 비공개 경로 밖", "막혀 있어요(정상)" if code in (200, 404) else f"코드 {code}")

    # 3) 맥에서 도는 사이트(다운로더 · 계정 추적)
    for name, label, local, public, locked in [
        ("⬇️ 다운로더", "com.ghs.ytdl-server", "http://127.0.0.1:8780/", TS + "/", TS + "/api/files"),
        ("👤 계정 추적", "com.ghs.account-tracker", "http://127.0.0.1:8790/", TS + ":8443/", TS + ":8443/report.json"),
    ]:
        st, _ = launchd(label)
        lc, _ = status(local, timeout=10)
        pc, _ = status(public, timeout=30)
        kc, _ = status(locked, timeout=30)
        if lc == 200 and pc == 200 and kc == 401:
            add("ok", name, "정상 · 밖에서 열리고 잠금도 걸려 있어요")
        elif lc == 200 and pc != 200:
            add("bad", name, f"이 맥에서는 열리는데 밖에서 안 열려요(코드 {pc}) · Tailscale 앱이 켜져 있는지 확인")
        elif lc != 200:
            add("bad", name, f"서버가 꺼져 있어요(자동 실행 상태: {st}) · 실행 파일을 더블클릭해 다시 켜 주세요")
        else:
            add("bad", name, f"잠금이 이상해요(로그인 없이 자료 코드 {kc}) · 바로 총괄에 알려 주세요")

    # 4) 밤사이 자동 작업 (12/17~ 대시보드 수집 · 배포는 맥 · mac_deploy.py)
    import mac_deploy
    _mac = mac_deploy.status()
    if _mac:
        add(_mac[0], "🤖 매일 수집 · 배포(맥)", _mac[1])
    try:
        if _mac:
            raise StopIteration
        r = subprocess.run(["gh", "run", "list", "--repo", "dksgywns96-ghs/trend-dashboard", "--workflow", "daily.yml",
                            "-L", "1", "--json", "conclusion,createdAt,status"],
                           capture_output=True, text=True, timeout=60)
        runs = json.loads(r.stdout or "[]")
        if runs:
            run = runs[0]
            when = datetime.fromisoformat(run["createdAt"].replace("Z", "+00:00")).astimezone(KST)
            fresh = (now - when) < timedelta(hours=30)
            if run.get("status") != "completed":
                add("warn", "🤖 매일 수집 · 배포(최근 실행)", f"아직 도는 중이에요({when:%m/%d %H:%M} 시작)")
            elif run.get("conclusion") == "success" and fresh:
                add("ok", "🤖 매일 수집 · 배포(최근 실행)", f"성공 · {when:%m/%d %H:%M}")
            else:
                add("bad", "🤖 매일 수집 · 배포(최근 실행)", f"{run.get('conclusion')} · {when:%m/%d %H:%M}" + ("" if fresh else " · 하루 넘게 새 실행 없음"))
        else:
            add("warn", "🤖 매일 수집 · 배포(최근 실행)", "실행 기록을 못 찾았어요")
    except StopIteration:
        pass
    except Exception as e:
        add("warn", "🤖 매일 수집 · 배포(최근 실행)", f"확인 못 했어요({type(e).__name__})")

    for name, label in [("📝 AI 설명(맥 12:30 · 18:30)", "com.ghs.trend-explain"), ("🎵 TikTok 계정 수집(08:40)", "com.ghs.account-tracker-tiktok"), ("📸 Instagram 계정 수집(08:50)", "com.ghs.account-tracker-instagram")]:
        st, ex = launchd(label)
        if st == "등록 안 됨":
            add("bad", name, "자동 실행이 등록돼 있지 않아요")
        elif ex in (None, "0", "(never"):
            add("ok", name, "마지막 실행 정상" if ex == "0" else "아직 실행 전")
        else:
            add("bad", name, f"마지막 실행이 실패했어요(종료 코드 {ex})")

    tsr = subprocess.run(["/Applications/Tailscale.app/Contents/MacOS/Tailscale", "funnel", "status"], capture_output=True, text=True)
    add("ok" if "Funnel on" in tsr.stdout else "bad", "🌐 Tailscale 바깥 연결", "켜져 있어요" if "Funnel on" in tsr.stdout else "꺼져 있어요 · Tailscale 앱을 켜 주세요")

    # 공통 메뉴가 원본(sitenav_공통메뉴.html)과 같은지(로컬 파일 · 읽기만 · 2026-12-08)
    try:
        mc = subprocess.run([sys.executable, str(Path(__file__).resolve().parent / "menu_check.py")], capture_output=True, text=True, timeout=60)
        diff = [l[2:] for l in mc.stdout.splitlines() if l.startswith("✗")]
        add("ok" if not diff else "warn", "🧭 공통 메뉴(6곳)", "모두 원본과 같아요" if not diff else " / ".join(diff[:3]) + (f" 외 {len(diff)-3}건" if len(diff) > 3 else ""))
    except Exception as e:
        add("warn", "🧭 공통 메뉴(6곳)", f"확인 못 했어요({type(e).__name__})")

    bad = [r for r in rows if r[0] == "bad"]
    warn = [r for r in rows if r[0] == "warn"]
    head = "✅ 모두 정상" if not bad and not warn else (f"❌ 문제 {len(bad)}건" + (f" · 주의 {len(warn)}건" if warn else "")) if bad else f"⚠️ 주의 {len(warn)}건"
    icon = {"ok": "✅", "warn": "⚠️", "bad": "❌"}
    lines = [f"# 아침 점검 {now:%Y-%m-%d %H:%M} — {head}", ""] + [f"- {icon[l]} **{n}**: {m}" for l, n, m in rows]
    text = "\n".join(lines)
    if rows_out is not None:
        rows_out.extend(rows)
    if save:
        out = Path(__file__).resolve().parent / "기록"
        out.mkdir(exist_ok=True)
        (out / f"{now:%Y-%m-%d}.md").write_text(text + "\n", encoding="utf-8")
        print(text)
    return 1 if bad else 0

if __name__ == "__main__":
    sys.exit(main())
