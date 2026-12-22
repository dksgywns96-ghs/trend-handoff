#!/usr/bin/env python3
"""현황 화면(자동작업_현황.html · ghs-status.pages.dev)의 '다시 하기' 버튼이 부르는 곳 (총괄 · 2026-12-21 사용자 지시).

쓰는 법(모두 JSON 한 줄을 돌려줘요 · 비밀값은 적지 않아요):
  python3 -B ops_check/rerun.py --list          다시 할 수 있는 작업 목록
  python3 -B ops_check/rerun.py <작업 이름>      그 작업을 지금 다시 시작(맥 작업) 또는 요청 남기기(비서 읽기)

안전:
  - **허용 목록에 있는 이름만** 돌려요(이름은 launchd plist 에서 읽은 catchup 작업 · github-monthly · 비서 읽기 요청). 사용자가 보낸 낱말은 명령에 그대로 들어가지 않아요(이름 → 미리 정한 명령).
  - 맥 작업은 catchup.py --force 로 돌려요: 이미 돌고 있으면 건너뜀(같은 작업이 겹치지 않음) · 시작 줄 · 시도 횟수 제한은 무시하지만 한 번만 돌아요.
  - 비서 읽기(앱 예약 작업이 브라우저로 읽음)는 맥에서 바로 깨울 수 없어서 `market_ext/rerun_requests.json` 에 요청을 남겨요
    → 다음 비서 회차(오늘 13:00 · 내일 9:00)가 그 읽기를 먼저 해요. 로그인 사이트 하루 상한 · 막힘 규칙(market_ext/막혔을_때.md)은 그대로예요.
  - 이 스크립트는 계정 추적 서버(/api/ops_rerun)가 부르거나 맥에서 직접 써요. 서버는 출처 · 비밀번호 · 시도 제한을 먼저 확인해요.
"""
import datetime as dt
import glob
import json
import os
import plistlib
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MX = ROOT / "market_ext"
REQ = MX / "rerun_requests.json"
STATE = Path.home() / "Library/Application Support/ghs-catchup"
LOGDIR = Path.home() / "Library/Logs"
KST = dt.timezone(dt.timedelta(hours=9))

# 비서 읽기(앱 예약 작업) — 이름: (쉬운 이름, 담당 비서, 읽는법 파일)
APP_JOBS = {
    "bilibili": ("빌리빌리 읽기", "비서 1", "bilibili_읽는법.md"),
    "douyin": ("도우인 읽기", "비서 2", "douyin_읽는법.md"),
    "ytcharts": ("유튜브 차트 읽기", "비서 2", "ytcharts_읽는법.md"),
    "ig-personal": ("Instagram 개인 계정 읽기", "비서 2", "instagram_personal_읽는법.md"),
    "feed-recs": ("추천 피드 보기", "비서 2", "추천피드_읽는법.md"),
    "x": ("X 인기 게시물 읽기", "비서 1", "x_읽는법.md"),
}
# 버튼으로 다시 할 수 있는 맥 작업(허용 목록) — 이름: 쉬는 시간(분). 목록에 없는 작업은 새로 생겨도 저절로 열리지 않아요(12/21 계정 추적 세션 점검 의견).
# 쉬는 시간이 긴 것은 공용 YouTube 키 · Instagram 한도 · 비용이 드는 것이라 연달아 누르지 못하게 해요.
MAC_JOBS = {
    "tracker-youtube": 60,       # 공용 YouTube 키 할당량
    "tracker-instagram": 120,    # Meta Graph API 시간당 한도
    "tracker-tiktok": 60,        # yt-dlp · TikTok 연속 요청
    "dashboard-run": 60,         # 수집 · 배포(Apify · Cloudflare)
    "youtube-today": 60,         # 공용 YouTube 키 할당량
    "trend-explain": 30,         # 맥 claude -p · Gemini 무료 한도
    "weekly-brief": 120,         # 맥 claude -p
    "brief-hit": 30,
    "youtube-monthly-explain": 30,
    "music-taste": 60,           # 맥 claude -p + iTunes
    "ytdlp-update": 15,          # 새 버전이 있을 때만 갱신 · 해 없음
}
GITHUB_COOLDOWN = 60
COOL = STATE / "rerun_cooldown.json"
IG_DAILY_CAP = 12  # 로그인 계정 Instagram 프로필 하루 상한(총괄 규칙) · 이미 채운 날은 다시 요청하지 않아요(계정 정지 위험)
GITHUB = {"github-monthly": ("월별 인기 영상 만들기(GitHub)", ["/opt/homebrew/bin/gh", "workflow", "run", "daily-build", "-R", "dksgywns96-ghs/youtube-monthly"])}


def out(ok, msg, **kw):
    print(json.dumps(dict(ok=ok, msg=msg, **kw), ensure_ascii=False))
    return 0 if ok else 1


def catchup_jobs():
    """launchd plist 에서 catchup 으로 감싼 작업만 읽어요 → {이름: (plist 내용)}"""
    jobs = {}
    for f in glob.glob(str(Path.home() / "Library/LaunchAgents/com.ghs.*.plist")):
        try:
            d = plistlib.load(open(f, "rb"))
        except Exception:  # noqa: BLE001
            continue
        a = [str(x) for x in d.get("ProgramArguments") or []]
        if "--name" in a and "--slots" in a and any(x.endswith("catchup.py") for x in a):
            jobs[a[a.index("--name") + 1]] = d
    return jobs


def cooldown_left(key, minutes):
    """직전에 다시 시작한 지 minutes 분이 안 지났으면 남은 분을, 아니면 0"""
    try:
        last = json.loads(COOL.read_text(encoding="utf-8")).get(key)
        left = minutes - (dt.datetime.now() - dt.datetime.fromisoformat(last)).total_seconds() / 60
        return max(0, int(left) + 1) if left > 0 else 0
    except (OSError, ValueError, TypeError):
        return 0


def mark_cooldown(key):
    try:
        data = json.loads(COOL.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    data[key] = dt.datetime.now().isoformat(timespec="seconds")
    STATE.mkdir(parents=True, exist_ok=True)
    COOL.write_text(json.dumps(data), encoding="utf-8")


def run_catchup(name, d):
    a = [str(x) for x in d["ProgramArguments"]]
    i = next(k for k, x in enumerate(a) if x.endswith("catchup.py"))
    argv = a[: i + 1] + ["--force"] + a[i + 1:]
    env = {"PATH": "/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin", "HOME": str(Path.home()), "LANG": "en_US.UTF-8"}
    env.update({str(k): str(v) for k, v in (d.get("EnvironmentVariables") or {}).items()})
    if (STATE / f"{name}.lock").exists():  # 이미 돌고 있는지 먼저 확인(catchup 도 막지만 알려 주려고)
        import fcntl
        try:
            fh = (STATE / f"{name}.lock").open("w")
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(fh, fcntl.LOCK_UN)
            fh.close()
        except OSError:
            return out(False, "지금 이미 돌고 있어요. 끝난 뒤 다시 눌러 주세요.", state="running")
    left = cooldown_left(name, MAC_JOBS[name])
    if left:
        return out(False, f"방금 다시 했어요. 공용 한도 · 비용을 아끼려고 {left}분 뒤에 다시 누를 수 있어요.", state="cooldown")
    log = open(d.get("StandardOutPath") or (LOGDIR / f"rerun-{name}.log"), "a")
    err = open(d.get("StandardErrorPath") or (LOGDIR / f"rerun-{name}.err.log"), "a")
    subprocess.Popen(argv, cwd=d.get("WorkingDirectory") or str(ROOT), env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=err,
                     start_new_session=True)  # 이 스크립트가 끝나도 계속 돌게
    mark_cooldown(name)
    return out(True, "시작했어요. 끝나면 이 화면의 줄이 ✓ 로 바뀌어요(10분 안에 반영).", state="started")


def ig_cap_left():
    f = MX / f"instagram_personal_{dt.datetime.now(KST).date().isoformat()}.json"
    try:
        n = len(json.loads(f.read_text(encoding="utf-8")).get("accounts") or [])
    except (OSError, ValueError):
        n = 0
    return n


def request_app(name):
    label, who, doc = APP_JOBS[name]
    if name == "ig-personal":
        n = ig_cap_left()
        if n >= IG_DAILY_CAP:
            return out(False, f"오늘 이미 {n}곳을 읽어 하루 상한({IG_DAILY_CAP}곳)을 채웠어요. 계정 정지를 막으려고 내일 9시 회차에 읽어요.", state="capped")
    try:
        data = json.loads(REQ.read_text(encoding="utf-8"))
        reqs = data.get("requests") or []
    except (OSError, ValueError):
        reqs = []
    now = dt.datetime.now(KST).replace(tzinfo=None, microsecond=0)
    if any(r.get("job") == name and not r.get("done") for r in reqs):
        return out(True, "이미 요청해 뒀어요. 다음 비서 회차(오늘 13:00 · 내일 9:00)가 먼저 읽어요.", state="queued")
    reqs.append({"job": name, "label": label, "who": who, "doc": doc, "at": now.isoformat(), "done": None})
    reqs = reqs[-60:]
    tmp = REQ.with_suffix(".tmp")
    tmp.write_text(json.dumps({"requests": reqs}, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, REQ)
    nxt = "오늘 13:00" if now.hour < 13 else "내일 9:00"
    return out(True, f"요청을 남겼어요. 앱 안의 {who}가 브라우저로 읽는 일이라 바로는 안 돼요 → {nxt} 회차가 먼저 읽어요.", state="queued")


def main():
    if len(sys.argv) != 2:
        return out(False, "사용법: rerun.py --list 또는 rerun.py <작업 이름>")
    arg = sys.argv[1]
    cj = catchup_jobs()
    if arg == "--list":
        print(json.dumps({"mac": sorted(n for n in cj if n in MAC_JOBS), "not_allowed": sorted(n for n in cj if n not in MAC_JOBS),
                          "github": sorted(GITHUB), "app": sorted(APP_JOBS)}, ensure_ascii=False))
        return 0
    if not re.fullmatch(r"[a-z0-9-]{1,40}", arg):
        return out(False, "알 수 없는 작업이에요.")
    if arg in cj:
        if arg not in MAC_JOBS:
            return out(False, "이 작업은 버튼으로 다시 할 수 없어요(허용 목록에 없음). 필요하면 총괄에 말해 주세요.", state="not_allowed")
        return run_catchup(arg, cj[arg])
    if arg in GITHUB:
        label, cmd = GITHUB[arg]
        left = cooldown_left(arg, GITHUB_COOLDOWN)
        if left:
            return out(False, f"방금 요청했어요. GitHub 무료 시간을 아끼려고 {left}분 뒤에 다시 누를 수 있어요.", state="cooldown")
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=40)
        if r.returncode == 0:
            mark_cooldown(arg)
        return out(r.returncode == 0, "GitHub 에 다시 만들기를 요청했어요. 몇 분 걸려요." if r.returncode == 0 else "GitHub 요청이 안 됐어요(로그인 · 연결 확인).")
    if arg in APP_JOBS:
        return request_app(arg)
    return out(False, "알 수 없는 작업이에요.")


if __name__ == "__main__":
    sys.exit(main())
