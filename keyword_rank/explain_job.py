#!/usr/bin/env python3
"""맥에서 도는 AI 설명 작업(통합 3단계 이후).

통합 저장소(trend-dashboard)를 따로 clone 한 폴더(~/trend-explain-repo)에서
1) git pull --rebase  2) explain.py --repo  3) data/explain.json · data/ip_explain.json · data/roblox_tracker_rows.json 만 커밋 · push.
- 키워드 수집은 GitHub Actions 가 해요. 맥은 설명(회사 Claude 계정 + YouTube)만 붙여요.
- data/explain.json 은 맥만 써요. push 가 엇갈리면 원격을 받은 뒤 우리 파일로 다시 커밋해요.
- 끝나면 키워드 사이트(site/ · trend-keyword-rank)도 최신 수집 · 설명으로 다시 만들어 push 해요(입력이 바뀐 때만).
  비밀번호는 키체인(auto.py 와 같은 항목)에서 읽고 화면 · 로그에 쓰지 않아요.
- 로그: keyword_rank/history/explain_job.log
"""
import hashlib
import json
import fcntl
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = Path(os.environ.get("EXPLAIN_REPO", Path.home() / "trend-explain-repo"))
LOG = HERE / "history" / "explain_job.log"
FILES = ["data/explain.json", "data/roblox_tracker_rows.json", "data/ip_explain.json", "data/music_mood.json"]  # 맥만 쓰는 파일들
TRACKER = HERE.parent / "account_tracker" / "data" / "tracker.db"
SITE = HERE / "site"
MARK = HERE / "history" / "published.sha"
KEY = ["-a", "keyword-rank", "-s", "trend-keyword-rank"]  # auto.py 와 같은 키체인 항목
NODE = shutil.which("node") or "/opt/homebrew/bin/node"


def log(msg):
    line = f"{datetime.now():%F %T} {msg}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def git(*a, check=True):
    r = subprocess.run(["git", "-C", str(REPO), *a], capture_output=True, text=True, timeout=300)
    if check and r.returncode:
        raise RuntimeError(f"git {a[0]} 실패: {(r.stderr or r.stdout).strip()[-300:]}")
    return r


def push_with_retry():
    for _ in range(3):
        if git("push", "-q", "origin", "HEAD:main", check=False).returncode == 0:
            return True
        # 원격이 앞섰음(매일 봇 커밋 등): 우리 explain.json 을 지키며 원격 위에 다시 얹는다
        keep = {f: REPO / f".keep_{i}.json" for i, f in enumerate(FILES) if (REPO / f).exists()}
        for f, k in keep.items():
            shutil.copy(REPO / f, k)
        git("fetch", "-q", "origin")
        git("reset", "-q", "--hard", "origin/main")
        for f, k in keep.items():
            shutil.move(k, REPO / f)
        git("add", *keep)
        if git("diff", "--cached", "--quiet", check=False).returncode == 0:
            return True
        git("commit", "-q", "-m", f"explain: {datetime.now():%Y-%m-%d %H:%M} AI 설명 갱신")
    return False


def site_inputs():
    return [REPO / "data" / "keyword_rank" / "history.json", REPO / "data" / "explain.json", REPO / "data" / "ip_explain.json",
            HERE / "history" / "field.json", HERE / "index.html", HERE / "build.mjs", HERE / "ip_dict.json", HERE / "filters.json"]


def site_password():
    """키체인의 비밀번호가 지금 공개 사이트 비밀번호와 같을 때만 돌려준다(값은 어디에도 쓰지 않음)."""
    r = subprocess.run(["/usr/bin/security", "find-generic-password", *KEY, "-w"], capture_output=True, text=True)
    if r.returncode:
        return None
    out = r.stdout.strip()
    cands = [out]
    try:
        cands.append(bytes.fromhex(out).decode("utf-8"))
    except ValueError:
        pass
    for pw in cands:
        if subprocess.run([NODE, str(HERE / "build.mjs"), "--check", str(SITE / "data.json")], capture_output=True,
                          env={**os.environ, "SITE_PASSWORD": pw, "EXPLAIN_REPO": str(REPO)}).returncode == 0:
            return pw
    return None


def publish_site():
    """키워드 사이트를 최신 수집 · 설명 · 분야로 다시 만들고 push(입력이 그대로면 건너뜀)."""
    h = hashlib.sha256()
    for f in site_inputs():
        if f.exists():
            h.update(f.read_bytes())
    mark = h.hexdigest()
    if MARK.exists() and MARK.read_text().strip() == mark:
        log("키워드 사이트: 바뀐 것 없음")
        return
    pw = site_password()
    if not pw:
        log("키워드 사이트: 키체인 비밀번호가 사이트와 달라 건너뜀")
        return
    r = subprocess.run([NODE, str(HERE / "build.mjs")], capture_output=True, text=True, timeout=600,
                       env={**os.environ, "SITE_PASSWORD": pw, "EXPLAIN_REPO": str(REPO)})
    if r.returncode:
        log("키워드 사이트 만들기 실패: " + (r.stderr or r.stdout).replace(pw, "***").strip()[-200:])
        return

    def sg(*a):
        return subprocess.run(["git", "-C", str(SITE), *a], capture_output=True, text=True, timeout=180)
    sg("add", "-A")
    if sg("diff", "--cached", "--quiet").returncode:
        sg("-c", "user.name=keyword-rank", "-c", "user.email=noreply@users.noreply.github.com",
           "commit", "-qm", f"자동 갱신 {datetime.now():%F_%H:%M}")
    sg("pull", "-q", "--rebase", "origin", "main")
    if sg("push", "-q", "origin", "main").returncode:
        log("키워드 사이트 push 실패 · 다음 실행 때 다시")
        return
    MARK.write_text(mark)
    log("키워드 사이트 갱신 push 완료")


def main():
    LOG.parent.mkdir(exist_ok=True)
    lock = open(HERE / "history" / ".explain_job.lock", "w")
    import time
    t0 = time.time()
    while True:  # 바깥 파일 올리기(market_upload)가 잠깐 잡고 있을 수 있어 최대 20분 기다림
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except OSError:
            if time.time() - t0 > 1200:
                log("이미 실행 중이라 건너뜀")
                return 0
            time.sleep(20)
    if not (REPO / ".git").exists():
        log(f"저장소 폴더가 없어요: {REPO}")
        return 1
    try:
        for f in FILES:  # 지난 실패로 남은 변경 정리(커밋 안 된 것만) · 저장소에 아직 없는 파일이 있어도 하나씩
            git("checkout", "-q", "--", f, check=False)
        git("pull", "-q", "--rebase", "origin", "main")
        r = subprocess.run([sys.executable, str(HERE / "explain.py"), "--repo", str(REPO)],
                           capture_output=True, text=True, timeout=3000)
        out = (r.stdout + r.stderr).strip().splitlines()
        for l in out[-8:]:
            log("  " + l)
        # 유행 IP AI 분석(claude -p · YouTube 검색 0) · 실패해도 계속
        if (REPO / "ip_explain.py").exists():
            try:
                x = subprocess.run([sys.executable, "-B", str(REPO / "ip_explain.py")],
                                   capture_output=True, text=True, timeout=2400)
                for l in (x.stdout + x.stderr).strip().splitlines()[-3:]:
                    log("  " + l)
            except subprocess.TimeoutExpired:
                log("  IP 분석 시간 초과 · 다음 실행 때 다시")
        # Roblox 게임 트렌드용: 계정 추적(맥에만 있음)의 Roblox 영상만 저장소 파일로 내보내기 · 실패해도 계속
        if (REPO / "roblox_trend.py").exists() and TRACKER.exists():
            x = subprocess.run([sys.executable, "-B", str(REPO / "roblox_trend.py"), "--export-tracker", str(TRACKER)],
                               capture_output=True, text=True, timeout=300)
            log("  " + ((x.stdout + x.stderr).strip().splitlines() or ["(출력 없음)"])[-1])
        # 음원 분위기 꼬리표(claude -p · 이미 붙은 곡은 다시 안 물음) · 실패해도 계속
        try:
            x = subprocess.run([sys.executable, "-B", str(HERE / "music_mood.py"), "--repo", str(REPO)],
                               capture_output=True, text=True, timeout=1800)
            log("  " + ((x.stdout + x.stderr).strip().splitlines() or ["(출력 없음)"])[-1])
        except subprocess.TimeoutExpired:
            log("  음원 분위기 시간 초과 · 다음 실행 때 다시")
        # 바깥 순위(market_ext/ → data/market/)는 이제 market_upload.py 가 새 파일이 생기면 바로 올림(12/8). 여기서는 예비로 한 번 더(바뀐 것만).
        ext = []
        try:
            import market_upload
            ext = market_upload.stage(log=log, repo=REPO)
        except Exception as e:  # noqa: BLE001
            log(f"  바깥 파일 예비 올리기 건너뜀: {type(e).__name__}")
        try:  # 이번 달 누적 영상에 '우리 취향' 별점(0~3 숫자만 · 지문 파일이 없으면 건너뜀)
            import taste
            for f in taste.score_month_files(REPO / "data" / "market", log=log):
                ext.append(f"data/market/{f.name}")
        except Exception as e:  # noqa: BLE001
            log(f"  취향 점수 건너뜀: {type(e).__name__}")
        try:  # 주간 브리프 ④ 음원 새로 고침(이번 주 월요일 음원이 브리프 때보다 새것이면 · 한 주 한 번 · 공개 사본만 이 commit 에)
            import weekly_brief
            rels = weekly_brief.refresh_sounds(log=log)
            if rels:
                ext.extend(rels)
        except Exception as e:  # noqa: BLE001
            log(f"  브리프 ④ 새로 고침 건너뜀: {type(e).__name__}")
        if ext:
            git("add", *ext)
            log(f"  바깥 파일(Spytrend · 빌리빌리 · 도우인 · HypeAuditor) {len(ext)}개 올림")
        git("add", *[f for f in FILES if (REPO / f).exists()])
        if git("diff", "--cached", "--quiet", check=False).returncode == 0:
            log("바뀐 파일 없음 · push 안 함")
            ok = True
        else:
            git("commit", "-q", "-m", f"explain: {datetime.now():%Y-%m-%d %H:%M} AI 설명 · IP 분석 · Roblox 추적 영상 · 음원 분위기 · 바깥 순위(Spytrend · 빌리빌리 · 도우인 · HypeAuditor) 갱신")
            ok = push_with_retry()
            log("push 완료" if ok else "push 실패 · 다음 실행 때 다시")
        try:  # 키워드 사이트도 새 수집 · 설명으로(실패해도 설명 작업은 성공으로 둔다)
            publish_site()
        except Exception as e:  # noqa: BLE001
            log(f"키워드 사이트 갱신 오류: {type(e).__name__}")
        return 0 if ok and r.returncode == 0 else 1
    except Exception as e:  # noqa: BLE001
        log(f"오류: {str(e)[:300]}")
        return 1


def video_explain():
    """플랫폼 탭 · 🏠 영상 한국어 설명(새 주소만 · 하루 300 · 잠금은 main 이 놓은 뒤 쓰기 때만) · 실패해도 계속."""
    try:  # 빌리 · 도우인 설명도 예비 입구(보통은 market_upload 가 올린 바로 뒤 · 넘겨주기 규칙 ①)
        import china_explain as ce
        n, sec = ce.run(repo=REPO)
        if n:
            log(f"빌리·도우인 설명(예비) {n}개 · {sec}초")
    except Exception as e:  # noqa: BLE001
        log(f"빌리·도우인 설명(예비) 건너뜀: {type(e).__name__}")
    try:
        import video_explain as ve
        n, sec = ve.run(repo=REPO)
        if n:
            log(f"영상 한국어 설명 {n}개 · {sec}초")
    except Exception as e:  # noqa: BLE001
        log(f"영상 한국어 설명 건너뜀: {type(e).__name__}")
    try:  # 비슷한 채널 후보(keyword_trends · keyword_ip → market_ext/candidates · 비용 0)
        import candidates
        a, b = candidates.run()
        log(f"채널 후보 keyword_trends {a} · keyword_ip {b}")
    except Exception as e:  # noqa: BLE001
        log(f"채널 후보 건너뜀: {type(e).__name__}")


def memes():
    """새로 퍼지는 밈 → data/market/meme_rising.json (뜻 묻기는 안에서 하루 1번) · 실패해도 계속."""
    try:
        subprocess.run([sys.executable, "-B", str(HERE / "meme_rising.py")], timeout=2700, cwd=str(HERE))
    except Exception as e:  # noqa: BLE001
        log(f"새로 퍼지는 밈 건너뜀: {type(e).__name__}")


def vision():
    """영상을 직접 보고 쓰는 설명(사용자 승인 12/16 · 회차마다 최대 40분 · 한도 · 진행 기록은 vision_explain.py) · 실패해도 계속."""
    cmp_ = HERE / "history" / "vision_compare" / "run_tiktok_ig.py"
    if cmp_.exists():  # 섞는 방식 켜기 전 비교 20개(12/16) · 다 차면 스스로 아무것도 안 함
        try:
            subprocess.run([sys.executable, "-B", str(cmp_)], timeout=3000)
        except Exception as e:  # noqa: BLE001
            log(f"장면 비교 건너뜀: {type(e).__name__}")
    try:
        subprocess.run([sys.executable, "-B", str(HERE / "vision_explain.py")], timeout=3600)
    except Exception as e:  # noqa: BLE001
        log(f"영상 보고 쓰는 설명 건너뜀: {type(e).__name__}")


if __name__ == "__main__":
    rc = main()
    video_explain()
    memes()
    vision()
    sys.exit(rc)
