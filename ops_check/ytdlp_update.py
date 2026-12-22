#!/usr/bin/env python3
"""yt-dlp 자동 갱신(총괄 관리 · 2026-12-16 · 사용자 지시 '자동으로 진행되게 해').

launchd com.ghs.ytdlp-update 가 매일 20:40 에 catchup.py 를 거쳐 돌려요. 비용 0.
- 받는 중(yt-dlp 가 돌고 있음)이면 건드리지 않고 종료 코드 1 → catchup 이 15분 뒤 다시.
- 새 버전이 있을 때만 `brew upgrade yt-dlp`. 갱신 뒤 공개 영상 하나를 조회해 보고,
  전에는 됐는데 새 버전에서 안 되면 이전 버전으로 되돌리고 그 버전은 건너뛰어요.
- 갱신했으면 다운로더 서버를 kickstart 해서 화면의 '새 버전' 안내를 지워요.
"""
import datetime as dt
import json
import os
import pathlib
import subprocess
import sys
import time

BREW, BIN = "/opt/homebrew/bin/brew", "/opt/homebrew/bin/yt-dlp"
STATE = pathlib.Path.home() / "Library" / "Application Support" / "ghs-catchup"
HOLD = STATE / "ytdlp-update.hold"
TEST_URL = "https://www.youtube.com/watch?v=jNQXAC9IVRw"
ENV = {**os.environ, "PATH": "/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin",
       "HOMEBREW_NO_AUTO_UPDATE": "1", "HOMEBREW_NO_INSTALL_CLEANUP": "1",
       "HOMEBREW_NO_INSTALLED_DEPENDENTS_CHECK": "1", "HOMEBREW_NO_ENV_HINTS": "1"}


def say(msg):
    print(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} {msg}", flush=True)


def run(cmd, timeout):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=ENV)


def busy():
    r = run(["/usr/bin/pgrep", "-f", r"bin/yt-dlp( |$)"], 15)
    return r.returncode == 0


def version():
    r = run([BIN, "--version"], 30)
    return r.stdout.strip() if r.returncode == 0 else ""


def works(tries):
    for i in range(tries):
        try:
            r = run([BIN, "--ignore-config", "--skip-download", "--no-warnings", "--print", "id", TEST_URL], 90)
            if r.returncode == 0 and "jNQXAC9IVRw" in r.stdout:
                return True
        except subprocess.TimeoutExpired:
            pass
        if i + 1 < tries:
            time.sleep(30)
    return False


def notify(msg):
    subprocess.run(["/usr/bin/osascript", "-e", "on run argv", "-e",
                    'display notification (item 1 of argv) with title "yt-dlp 자동 갱신"', "-e", "end run", msg], check=False)


def main():
    if busy():
        say("지금 받는 중 · 다음에 다시")
        return 1
    if run([BREW, "update", "--quiet"], 300).returncode != 0:
        say("Homebrew 목록을 못 읽음 · 다음에 다시")
        return 1
    info = run([BREW, "info", "--json=v2", "--formula", "yt-dlp"], 60)
    if info.returncode != 0:
        say("버전 정보를 못 읽음 · 다음에 다시")
        return 1
    newest = json.loads(info.stdout)["formulae"][0]["versions"]["stable"]
    if not run([BREW, "outdated", "--quiet", "--formula", "yt-dlp"], 60).stdout.strip():
        say(f"이미 최신 ({version()})")
        return 0
    if HOLD.exists() and HOLD.read_text().strip() == newest:
        say(f"{newest} 는 전에 문제가 있어 건너뜀")
        return 0

    before, old_link, old_ok = version(), os.readlink(BIN), works(1)
    if busy():
        say("지금 받는 중 · 다음에 다시")
        return 1
    up = run([BREW, "upgrade", "--formula", "yt-dlp"], 900)
    if up.returncode != 0 and version() in ("", before):
        say("갱신 명령 실패 · 다음에 다시 · " + up.stderr.strip()[-300:])
        return 1

    after = version()
    if after and (works(3) or not old_ok):
        say(f"갱신함 {before} → {after}")
    else:
        old_path = os.path.normpath(os.path.join(os.path.dirname(BIN), old_link))
        if os.path.exists(old_path):
            tmp = BIN + ".ghs-rollback"
            if os.path.lexists(tmp):
                os.unlink(tmp)
            os.symlink(old_link, tmp)
            os.replace(tmp, BIN)
            HOLD.write_text(newest)
            say(f"새 버전 {newest} 이 조회에 실패해 {version()} 로 되돌림")
            notify(f"새 버전에 문제가 있어 이전 버전({before})으로 되돌렸어요.")
            return 0
        say(f"새 버전 {newest} 조회 실패 · 되돌릴 이전 버전이 없음")
        notify("갱신 뒤 조회가 안 돼요. Claude 총괄에 말해 주세요.")
        return 1

    if not busy():
        run(["/bin/launchctl", "kickstart", "-k", f"gui/{os.getuid()}/com.ghs.ytdl-server"], 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
