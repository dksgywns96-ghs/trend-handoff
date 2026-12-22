#!/usr/bin/env python3
"""자동 갱신: 하루 1회 수집 → 암호화 → 공개 사이트 올리기.

    python3 auto.py              # 한 번 실행 (예약 작업이 부르는 것)
    python3 auto.py install      # 비밀번호를 키체인에 저장하고 매일 12:00, 18:00 예약 (수집은 이틀에 한 번)
    python3 auto.py uninstall    # 예약 해제, 키체인의 비밀번호 삭제

사이트 비밀번호는 macOS 키체인에만 저장한다. 오늘 이미 수집했으면 다시 수집하지 않는다.
"""
import hashlib
import os
import plistlib
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path

sys.dont_write_bytecode = True
import collect  # noqa: E402

HERE = Path(__file__).resolve().parent
SITE = HERE / "site"
LOG = HERE / "history" / "auto.log"
MARK = HERE / "history" / "published.sha"
EXPIRY = HERE / "history" / "token_expiry.txt"  # Apify 토큰 만료일 (YYYY-MM-DD)
WARNED = HERE / "history" / "token_warned.txt"
WARN_DAYS = 7
LABEL = "com.ghs.trend-keyword-rank"
PLIST = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
KEY = ["-a", "keyword-rank", "-s", "trend-keyword-rank"]
PYTHON = "/opt/homebrew/bin/python3"
# 현재 유료 구독의 마지막 주기. 이날까지만 요금에 포함된 크레딧을 쓰고, 이후는 무료 플랜에서만 수집한다.
PREPAID_UNTIL = date(2026, 12, 5)
ENV = {**os.environ, "PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin",
       "GIT_TERMINAL_PROMPT": "0", "PYTHONDONTWRITEBYTECODE": "1"}


def log(msg):
    line = f"{datetime.now(collect.KST):%F %T} {msg}"
    print(line, flush=True)
    LOG.parent.mkdir(exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def run(cmd, cwd=HERE, extra=None, timeout=900):
    r = subprocess.run(cmd, cwd=cwd, env={**ENV, **(extra or {})},
                       capture_output=True, text=True, timeout=timeout)
    return r.returncode, (r.stdout + r.stderr).strip()


def notify(msg):
    text = msg.replace("\\", " ").replace('"', "'")[:180]
    return run(["/usr/bin/osascript", "-e",
                f'display notification "{text}" with title "키워드 랭킹 자동 갱신" sound name "Glass"'])[0] == 0


def fail(msg):
    log("실패: " + msg)
    notify(msg)
    sys.exit(1)


def expiry_message(expires, today):
    left = (expires - today).days
    if left > WARN_DAYS:
        return None
    when = f"{expires:%Y-%m-%d}"
    if left < 0:
        return f"Apify 토큰이 {when} 에 만료됐어요. 새 토큰을 만들어 저장해 주세요."
    rest = "오늘" if left == 0 else f"{left}일 뒤"
    return f"Apify 토큰이 {rest}({when}) 만료돼요. 새 토큰을 만들어 저장해 주세요."


def check_expiry():
    """만료 7일 전부터 하루 한 번 알린다."""
    today = datetime.now(collect.KST).date()
    try:
        msg = expiry_message(date.fromisoformat(EXPIRY.read_text().strip()), today)
    except (OSError, ValueError):
        msg = "Apify 토큰 만료일 기록을 읽지 못했어요. history/token_expiry.txt 를 확인해 주세요."
    if msg and not (WARNED.exists() and WARNED.read_text() == today.isoformat()):
        log("알림: " + msg)
        if notify(msg):
            WARNED.write_text(today.isoformat())


def site_password():
    """키체인의 비밀번호가 지금 공개 사이트의 비밀번호와 같을 때만 돌려준다."""
    code, out = run(["/usr/bin/security", "find-generic-password", *KEY, "-w"])
    if code:
        return None
    candidates = [out]
    try:  # 한글 등이 섞이면 security 가 16진수로 돌려준다
        candidates.append(bytes.fromhex(out).decode("utf-8"))
    except ValueError:
        pass
    for pw in candidates:
        if run(["node", "build.mjs", "--check", "site/data.json"], extra={"SITE_PASSWORD": pw})[0] == 0:
            return pw
    return None


def collect_plan():
    return collect.plan(collect.load_history(), datetime.now(collect.KST).date())


def fingerprint():
    h = hashlib.sha256()
    for name in ("history/history.json", "history/explain.json", "index.html", "build.mjs", "ip_dict.json", "filters.json"):
        if (HERE / name).exists():
            h.update((HERE / name).read_bytes())
    return h.hexdigest()


def git(*args):
    code, out = run(["git", *args], cwd=SITE, timeout=180)
    if code:
        fail(f"git {args[0]}: {out[-150:]}")
    return out


def update():
    check_expiry()
    pw = site_password()
    if not pw:
        fail("키체인의 비밀번호가 사이트 비밀번호와 달라요. 자동갱신_설치.command 를 다시 실행하세요.")
    problem = None
    flags = ["--use-prepaid"] if datetime.now(collect.KST).date() <= PREPAID_UNTIL else []
    todo = collect_plan()
    if todo == "skip":
        log("오늘은 수집하지 않아요(이미 모았거나, 이틀에 한 번 수집이라 쉬는 날).")
    else:
        code, out = run([PYTHON, "collect.py", *flags], timeout=2400)
        log("수집 결과\n" + out)
        if code or "실패 " in out:
            problem = out.splitlines()[-1] if out else "수집 실패"
    if collect.ip_due(collect.load_history(), datetime.now(collect.KST).date()):
        code, out = run([PYTHON, "collect.py", "--ip", *flags], timeout=2400)
        log("IP 수집 결과\n" + out)
        if code:
            problem = out.splitlines()[-1] if out else "IP 수집 실패"
    # 새 키워드의 한국어 설명(Claude 웹 검색)과 관련 YouTube 영상. 실패해도 사이트 갱신은 계속한다.
    try:
        code, out = run([PYTHON, "explain.py"], timeout=1800)
        log("설명 결과\n" + out)
        if code:
            problem = problem or "키워드 설명 만들기 실패 (다음 갱신 때 다시 해요)"
    except subprocess.TimeoutExpired:
        log("설명 시간 초과")
    mark = fingerprint()
    if not MARK.exists() or MARK.read_text() != mark:
        code, out = run(["node", "build.mjs"], extra={"SITE_PASSWORD": pw})
        if code:
            fail("사이트 만들기: " + out[-150:])
        git("add", "-A")
        if git("status", "--porcelain"):
            git("-c", "user.name=keyword-rank", "-c", "user.email=noreply@users.noreply.github.com",
                "commit", "-qm", f"자동 갱신 {datetime.now(collect.KST):%F_%H:%M}")
        git("push", "-q", "origin", "main")
        MARK.write_text(mark)
        log("공개 사이트에 올렸어요.")
    if problem:
        fail(problem)


def install():
    if not (SITE / ".git").exists():
        sys.exit("먼저 공개사이트_갱신.command 로 공개 사이트를 만들어 주세요.")
    print("지금 공개 사이트에 쓰는 비밀번호를 입력하세요. macOS 키체인에 저장해요.")
    if subprocess.run(["/usr/bin/security", "add-generic-password", "-U", *KEY, "-w"]).returncode:
        sys.exit("키체인 저장에 실패했어요.")
    if not site_password():
        run(["/usr/bin/security", "delete-generic-password", *KEY])
        sys.exit("사이트 비밀번호와 달라서 설치하지 않았어요. 다시 실행해 주세요.")
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    out = str(HERE / "history" / "launchd.log")
    # Downloads 폴더 접근 때문에 bash 가 아니라 python 을 직접 실행한다.
    with PLIST.open("wb") as f:
        plistlib.dump({
            "Label": LABEL,
            "ProgramArguments": [PYTHON, "-B", str(HERE / "auto.py")],
            "StartCalendarInterval": [{"Hour": 12, "Minute": 0}, {"Hour": 18, "Minute": 0}],
            "RunAtLoad": True,
            "StandardOutPath": "/dev/null",
            "StandardErrorPath": str(Path.home() / "Library" / "Logs" / "keyword-rank.err.log"),
        }, f)
    domain = f"gui/{os.getuid()}"
    run(["/bin/launchctl", "bootout", f"{domain}/{LABEL}"])
    code, msg = run(["/bin/launchctl", "bootstrap", domain, str(PLIST)])
    if code:
        sys.exit("예약 등록 실패: " + msg)
    print("설치했어요. 이틀에 한 번 12:00 에 수집하고, 빠진 목록이 있으면 18:00 에 그것만 다시 받아요.")
    print("지금 첫 실행이 시작됐어요. 1~3분 뒤 history/auto.log 를 확인하세요.")


def uninstall():
    run(["/bin/launchctl", "bootout", f"gui/{os.getuid()}/{LABEL}"])
    PLIST.unlink(missing_ok=True)
    run(["/usr/bin/security", "delete-generic-password", *KEY])
    print("자동 갱신을 해제했어요. 기록과 공개 사이트는 그대로예요.")


if __name__ == "__main__":
    os.chdir(HERE)
    {"install": install, "uninstall": uninstall}.get(sys.argv[1] if len(sys.argv) > 1 else "", update)()
