#!/usr/bin/env python3
"""대시보드 수집 · 배포를 맥에서 돌려요(임시 · 2026-12-17 · GitHub Actions 가 막힌 동안 · 사용자 승인).

daily.yml 과 같은 순서예요. launchd `com.ghs.dashboard-run`(ops_check/catchup.py 로 감쌈 · 09:15 · 10:30 · 13:30 · 18:15)이
자동화 전용 clone(~/Library/Application Support/ghs-dashboard-auto/repo)의 이 파일을 불러요. trends.db 는 그 clone 만 써요.

회차는 시계와 오늘 기록(state.json)으로 정해요 — 늦게 켜져도 빠진 수집을 하고, 두 번 사지 않아요.
  - 09:15 이후 첫 실행: 수집(YouTube · 월요일 TikTok · 짝수 날 키워드 등)
  - 18:15 이후 첫 실행: 키워드 랭킹 빠진 목록만 다시
  - 10:30 · 13:30 회차: 쇼츠 다시 읽기
  - 매 회차: 최신 자료(맥이 올린 data/market 포함)로 빌드 → 배포 → 그림 확인
배포는 루트 .env 의 SITE_PASSWORD 로 지금 배포된 gate.json 이 풀릴 때만 해요(값 없음 · 틀림 = 배포 안 함).
비밀값은 출력에서 가려요.

  python3 mac_run.py            정해진 일 하기
  python3 mac_run.py --no-deploy  수집 · 커밋까지만
"""
import base64, json, os, subprocess, sys, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE = Path.home() / "Library" / "Application Support" / "ghs-dashboard-auto"
REPO = BASE / "repo"
ENV_FILE = Path.home() / "Downloads" / "트렌드 분석" / ".env"
VENV_PY = str(BASE / "venv" / "bin" / "python3")
STATE = BASE / "state.json"
KST = timezone(timedelta(hours=9))
GATE_URL = "https://ghscontents.pages.dev/gate.json"
WRANGLER = "wrangler@4.165.0"  # daily.yml 과 같은 버전
DATA_FILES = """data/trends.db data/keyword_rank/history.json data/explain_todo.json data/keyword_rank/ig_predictions.json
rules/ip_aliases.json data/wiki_pageviews.json data/youtube_usage.json data/shorts_pool.json data/miss_rate.json
data/yt_reread.json data/crosscheck data/roblox_trend.json data/market""".split()


def read_env():
    out = {}
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    return out


SECRETS = read_env()
HIDE = sorted({v for k, v in SECRETS.items() if len(v) >= 4}, key=len, reverse=True)
CLEAN = {"PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin", "HOME": str(Path.home()),
         "LANG": "ko_KR.UTF-8", "PYTHONUNBUFFERED": "1", "PYTHONDONTWRITEBYTECODE": "1"}


def say(text):
    for v in HIDE:
        text = text.replace(v, "***")
    print(f"{datetime.now(KST):%m-%d %H:%M:%S} {text}", flush=True)


def notify(msg):
    subprocess.run(["osascript", "-e", f'display notification "{msg}" with title "트렌드 대시보드"'], capture_output=True)


def run(cmd, keys=(), cwd=REPO, timeout=1500, extra=None):
    """필요한 비밀값만 넘겨 실행하고, 출력은 가려서 남겨요. 성공하면 True."""
    env = {**CLEAN, **{k: SECRETS[k] for k in keys if SECRETS.get(k)}, **(extra or {})}
    try:
        r = subprocess.run(cmd, cwd=cwd, env=env, text=True, errors="replace", timeout=timeout,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    except subprocess.TimeoutExpired:
        say(f"  시간 초과: {Path(cmd[1]).name if len(cmd) > 1 else cmd[0]}")
        return False
    for line in r.stdout.splitlines()[-40:]:
        say("  " + line)
    return r.returncode == 0


def git(*a):
    return subprocess.run(["git", *a], cwd=REPO, env=CLEAN, text=True, capture_output=True, timeout=300)


def sync():
    """원격 최신으로. 올리지 못한 수집 커밋이 있으면 먼저 살려요."""
    for d in ("rebase-merge", "rebase-apply"):
        if (REPO / ".git" / d).exists():
            git("rebase", "--abort")
    git("checkout", "--", ".")
    r = git("pull", "--rebase", "origin", "main")
    if r.returncode:
        git("rebase", "--abort")
        raise RuntimeError("git pull 실패")


def commit_push(msg, paths=DATA_FILES):
    for p in paths:
        if (REPO / p).exists():
            git("add", p)
    if git("diff", "--cached", "--quiet").returncode:
        git("-c", "user.name=dashboard-mac", "-c", "user.email=dashboard-mac@users.noreply.github.com", "commit", "-q", "-m", msg)
    git("checkout", "--", ".")
    git("fetch", "-q", "origin", "main")
    if git("rev-list", "--count", "origin/main..HEAD").stdout.strip() == "0":
        return True
    for _ in range(3):
        if git("pull", "--rebase", "origin", "main").returncode:
            git("rebase", "--abort")
            break
        if git("push", "origin", "HEAD:main").returncode == 0:
            return True
    say("자료를 올리지 못했어요(다음 회차에 다시)")
    return False


def collect(now, day, save):
    py = sys.executable
    hm = now.strftime("%H:%M")
    problems = []
    if hm >= "09:15" and not day.get("collect"):
        day["collect"] = now.isoformat(timespec="seconds"); save()  # 시작 전에 적어요: 중간에 죽어도 Apify 를 다시 사지 않게
        say("YouTube 수집")
        if not run([py, "collect.py", "--platform", "youtube"], keys=["YOUTUBE_API_KEY"]):
            problems.append("YouTube")
        if now.isoweekday() == 1:
            say("TikTok 수집(월요일 · 음원 · 영상)")
            if not run([py, "collect.py", "--platform", "tiktok", "--kind", "sound", "video"], keys=["APIFY_TOKEN"]):
                problems.append("TikTok")
        say("키워드 랭킹 수집")
        if not run([py, "collect_kr.py"], keys=["APIFY_TOKEN"]):
            problems.append("키워드 랭킹")
        if not run([py, "collect_kr.py", "--ip"], keys=["APIFY_TOKEN"]):
            problems.append("유행 IP")
        for f in ("wiki_ip.py", "crosscheck.py", "roblox_trend.py", "collect_market.py"):
            say(f)
            run([py, f])
        if hm >= "18:15":
            day["retry"] = day["collect"]; save()
        commit_push(f"data: {now:%F} 수집 (맥)")
        if not run([py, "health.py"]):
            problems.append("수집 상태 점검")
    elif hm >= "18:15" and not day.get("retry"):
        day["retry"] = now.isoformat(timespec="seconds"); save()
        say("키워드 랭킹 재시도(빠진 목록만)")
        ok = run([py, "collect_kr.py"], keys=["APIFY_TOKEN"])
        ok = run([py, "collect_kr.py", "--ip"], keys=["APIFY_TOKEN"]) and ok
        if not ok:
            problems.append("키워드 랭킹 재시도")
        commit_push(f"data: {now:%F} 키워드 재시도 (맥)")
    else:
        slot = "13:30" if hm >= "13:30" else "10:30" if hm >= "10:30" else ""
        if slot and hm < "18:15" and day.get("reread") != slot:
            day["reread"] = slot; save()
            say("쇼츠 다시 읽기")
            run([py, "collect.py", "--reread"], keys=["YOUTUBE_API_KEY"], timeout=180)
            commit_push(f"data: {now:%F} 쇼츠 다시 읽기 (맥)")
    if problems:
        say("수집 문제: " + " · ".join(problems))
        notify("수집 문제: " + " · ".join(problems))


def opens(gate_text):
    """이 gate.json 이 .env 의 SITE_PASSWORD 로 풀리고, 안의 경로가 ACCESS_PATH 와 같은가."""
    code = ("import sys,json,os,base64\n"
            "from cryptography.hazmat.primitives import hashes\n"
            "from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC\n"
            "from cryptography.hazmat.primitives.ciphers.aead import AESGCM\n"
            "g=json.load(sys.stdin);b=base64.b64decode(g['data'])\n"
            "k=PBKDF2HMAC(hashes.SHA256(),32,base64.b64decode(g['salt']),int(g['iter'])).derive(os.environ['SITE_PASSWORD'].strip().encode())\n"
            "sys.exit(0 if AESGCM(k).decrypt(b[:12],b[12:],None).decode()==os.environ['ACCESS_PATH'] else 1)\n")
    env = {**CLEAN, "SITE_PASSWORD": SECRETS.get("SITE_PASSWORD", ""), "ACCESS_PATH": SECRETS.get("ACCESS_PATH", "")}
    r = subprocess.run([VENV_PY, "-c", code], input=gate_text, env=env, text=True, capture_output=True, timeout=120)
    return r.returncode == 0


def deploy(now):
    """True = 배포했거나, 비밀번호 때문에 일부러 안 함. False = 다시 시도할 만한 실패."""
    if not SECRETS.get("SITE_PASSWORD", "").strip():
        say("배포 보류: 루트 .env 에 SITE_PASSWORD 가 없어요")
        return True
    try:
        req = urllib.request.Request(GATE_URL, headers={"User-Agent": "trend-dashboard-mac"})
        with urllib.request.urlopen(req, timeout=20) as r:
            live = r.read().decode()
    except Exception as e:
        say(f"배포 안 함: 지금 사이트의 잠금 자료를 못 받음({type(e).__name__})")
        return False
    if not opens(live):
        say("배포 거부: .env 의 SITE_PASSWORD 로 지금 배포된 사이트가 풀리지 않아요(값이 다름)")
        notify("배포 거부: 맥에 넣은 사이트 비밀번호가 지금 사이트와 달라요")
        return True
    slot = {"BUILD_SLOT": "alt"} if 12 <= now.hour < 18 else {}
    say("빌드")
    subprocess.run(["rm", "-rf", str(REPO / "site"), str(BASE / "deploy")])
    if not run([VENV_PY, "build.py"], keys=["ACCESS_PATH", "SITE_PASSWORD"], extra=slot):
        return False
    lock = REPO / "site" / SECRETS["ACCESS_PATH"] / "data" / "lock.json"
    try:
        safe = json.loads(lock.read_text())["encrypted"] is True and opens((REPO / "site" / "gate.json").read_text())
    except Exception:
        safe = False
    if not safe:
        say("배포 거부: 빌드 결과가 암호화되지 않았어요")
        notify("배포 거부: 빌드 결과가 암호화되지 않았어요")
        return False
    for name, url in (("ym", "youtube-monthly"), ("kw", "trend-keyword-rank")):
        d = BASE / name
        subprocess.run(["rm", "-rf", str(d)])
        run(["git", "clone", "--quiet", "--depth", "1", f"https://github.com/dksgywns96-ghs/{url}.git", str(d)], cwd=BASE, timeout=300)
    say("사이트 묶기")
    if not run([VENV_PY, "merge_sites.py", "--monthly", str(BASE / "ym"), "--cache", str(BASE / "monthly-cache"),
                "--keyword", str(BASE / "kw"), "--kw-cache", str(BASE / "keyword-cache"), "--deploy-dir", str(BASE / "deploy")],
               keys=["ACCESS_PATH", "SITE_PASSWORD"]):   # SITE_PASSWORD = 접수함 토큰 해시용
        return False
    ok = True
    for project in ("ghscontents",):   # 12/22 옛 주소 trend-dashboard(df3)는 이사 안내 한 장만(redirect/df3_notice · 한 번 올림) · 매일 올리지 않음
        say(f"Cloudflare Pages 배포: {project}")
        ok = run(["npx", "--yes", WRANGLER, "pages", "deploy", str(REPO / "site"), f"--project-name={project}",
                  "--branch=main", "--commit-dirty=true"], cwd=BASE / "deploy",
                 keys=["CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID"], timeout=900) and ok
    if ok:
        run([VENV_PY, "deploy_check.py"], keys=["ACCESS_PATH"], timeout=300)
        commit_push(f"data: 배포 뒤 그림 확인 {datetime.now(KST):%F %H:%M}", ["data/deploy_check.json", "data/view_coverage.json"])
    git("checkout", "--", ".")
    return ok


def main():
    now = datetime.now(KST)
    today = f"{now:%F}"
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    day = state.get(today, {})

    def save():
        STATE.write_text(json.dumps({today: day}, ensure_ascii=False, indent=1))

    say(f"시작 · {today}")
    commit_push(f"data: {today} 앞 회차에 못 올린 자료 (맥)", [])  # 앞 회차에 커밋만 되고 못 올린 것
    sync()
    collect(now, day, save)
    if "--no-deploy" in sys.argv:
        say("배포 생략(--no-deploy)")
        return 0
    sync()
    return 0 if deploy(now) else 1


if __name__ == "__main__":
    sys.exit(main())
