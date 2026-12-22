#!/usr/bin/env python3
"""계정 추적 '언제나 열리는 보기 사본' 올리기 (2026-12-08 · 총괄 · 사용자 지시 · Cloudflare Pages 무료 · 프로젝트 ghs-tracker)

- 재료(report.json · 주간 브리프 · index.html)가 지난번과 같으면 아무것도 안 함(stamp 비교 · --force 면 무시)
- 사본 만들기(node snapshot.mjs · 암호화 + 평문 점검) → wrangler pages deploy · 실패해도 지난 사본은 그대로
- 열쇠: 루트 .env 의 CLOUDFLARE_API_TOKEN · CLOUDFLARE_ACCOUNT_ID 를 wrangler 프로세스 환경변수로만 넘김(출력 · 로그 · 파일에 안 남김)
- wrangler 는 snapshot_tools/ 에 정확한 판(3.114.17 · package-lock.json)으로 깔아 둔 것만 씀(새 판을 내려받지 않음)
- 로그에는 정해진 한 줄만 남김(node · wrangler 의 원래 출력은 남기지 않음 → 팀 자료 · 열쇠가 로그로 새지 않게)
- 만들기 전에 그림 고침(thumb_heal.py · 빈 · 까만 그림 다시 받기 · 고친 게 있으면 보고서 다시 만듦 · --no-heal 로 건너뜀 · 12/8)
부르는 곳: collect.py finish() 끝 · launchd com.ghs.account-tracker-snapshot(30분마다 · 맥이 깨어나면 한 번)
(옛 snapshot_deploy.sh 는 launchd 의 zsh 가 Downloads 를 못 읽어서(맥 개인정보 보호) 파이썬으로 바꿨어요)
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOGS = HERE / "logs"
LOG = LOGS / "snapshot.log"
STAMP = LOGS / "snapshot.stamp"
LOCKDIR = LOGS / "snapshot.lock"
AGAIN = LOGS / "snapshot.again"  # 도는 동안 온 요청 표시(12/21 총괄 · 서버 · collect 가 남김) → 끝나면 한 번 더(최대 1번 연속)
MANIFEST = LOGS / "snapshot_manifest.json"  # 마지막으로 올린 파일 목록(이름 → 해시 · 크기) · 바뀐 것만 셈(12/15)
PROJECT = "ghs-tracker"
NODE = "/opt/homebrew/bin/node"
WRANGLER = HERE / "snapshot_tools" / "node_modules" / "wrangler" / "bin" / "wrangler.js"
PATH = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"


def log(msg):
    LOGS.mkdir(exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%Y-%m-%d %H:%M')} · {msg}\n")


def stamp():
    h = hashlib.sha256()
    files = [HERE / "web" / "report.json", HERE / "web" / "index.html", HERE.parent / "music_taste" / "out" / "recs.json",
             HERE / "data" / "alltime_export.json", HERE / "data" / "vph_export.json",
             HERE / "web" / "favicon.ico"]  # 🏆 전체 기간(12/8)  # 🎵 음악 추천이 바뀌어도 다시 올림(12/8)
    bd = HERE.parent / "weekly_brief"
    if bd.is_dir():
        files += sorted(bd.glob("*.md"))  # 비어 있어도 괜찮음(옛 zsh 판은 여기서 통째로 건너뛰어 갱신이 멈췄음)
    for p in files:
        h.update(str(p.name).encode())
        try:
            h.update(p.read_bytes())
        except OSError:
            h.update(b"-")
    return h.hexdigest()


def manifest():
    site = HERE / "snapshot_site"
    out = {}
    for f in sorted(site.rglob("*")):
        if f.is_file():
            b = f.read_bytes()
            out[str(f.relative_to(site))] = [hashlib.sha256(b).hexdigest(), len(b)]
    return out


def changes(new):
    """지난 올림과 비교 → (바뀐 파일 수, 바뀐 바이트, 없어진 파일 수) · lock.json(갱신 시각만 바뀜)은 셈에서 뺌"""
    try:
        old = json.loads(MANIFEST.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old = {}
    ch = [k for k, v in new.items() if k != "lock.json" and (old.get(k) or [None])[0] != v[0]]
    gone = [k for k in old if k not in new]
    return len(ch), sum(new[k][1] for k in ch), len(gone), bool(old)


def env_keys():
    vals = {}
    try:
        for line in (HERE.parent / ".env").read_text(encoding="utf-8").splitlines():
            k, _, v = line.partition("=")
            if k.strip() in ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID") and k.strip() not in vals:
                vals[k.strip()] = v.strip().strip("\"'").strip()
    except OSError:
        pass
    return vals


def heal():
    """그림 고침(thumb_heal.py · 12/8 총괄 지시): 사본 만들기 전에 빈 · 까만 그림을 다음 후보로 다시 받음 · 고친 게 있으면 보고서를 다시 만듦"""
    if "--no-heal" in sys.argv or not (HERE / "thumb_heal.py").exists():
        return
    try:
        sys.path.insert(0, str(HERE))
        import thumb_heal
        res = thumb_heal.run()
        if (res.get("tt") or {}).get("fixed") or (res.get("ig") or {}).get("fixed") or res.get("bad_found"):
            subprocess.run([sys.executable, "-B", str(HERE / "collect.py"), "--report-only"], cwd=HERE, capture_output=True, timeout=900)
    except Exception as e:  # 그림 고침이 실패해도 사본은 그대로 만듦
        log(f"그림 고침 오류({type(e).__name__}) → 사본은 그대로 진행")


def refs():
    """기다리는 참고 영상(직접 붙여 넣은 것) 다시 분석(12/17) — 12/21 총괄 승인: 사본 회차는 분석을 기다리지 않음.
    남은 게 있으면 scene_ai --refs --report 를 뒤에서 띄우고 바로 돌아옴(같은 잠금이라 서버 _ref_kick 과 겹치지 않음)
    → 분석이 끝나면 화면 자료를 다시 만들고 collect 가 사본 '한 번 더' 표시를 남겨 다음 사본에 들어감."""
    try:
        sys.path.insert(0, str(HERE))
        import sqlite3
        import scene_ai
        c = sqlite3.connect(scene_ai.DB, timeout=60)
        try:
            scene_ai.ensure(c)
            todo = (len(scene_ai.ref_waiting(c)) or scene_ai.REF_QUEUE.exists()) and scene_ai.used_refs_today(c) < scene_ai.REF_DAILY_MAX  # 12/18 줄에 받아 둔 것도
        finally:
            c.close()
        if not todo:
            return
        subprocess.Popen([sys.executable, "-B", str(HERE / "scene_ai.py"), "--refs", "--report"], cwd=HERE, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        log("기다리던 참고 영상 분석을 뒤에서 시작(사본은 기다리지 않음)")
    except Exception as e:  # noqa: BLE001
        log(f"참고 영상 다시 분석 오류({type(e).__name__}) → 사본은 그대로 진행")


def radar():
    """YouTube 시간당 레이더(vph.py · 12/8 총괄 승인): 08:40 · 14:40 · 20:40 칸이 지났고 아직 안 돌았을 때만(놓치면 다음 30분 회차)
    · 읽은 게 있으면 보고서를 다시 만들어 시간당 칸을 갱신. 실패해도 사본은 그대로."""
    try:
        sys.path.insert(0, str(HERE))
        import vph
        if vph.radar():
            subprocess.run([sys.executable, "-B", str(HERE / "collect.py"), "--report-only"], cwd=HERE, capture_output=True, timeout=900)
    except Exception as e:  # noqa: BLE001
        log(f"시간당 레이더 오류({type(e).__name__}) → 사본은 그대로 진행")


def ext():
    """전체 기간 바깥 묶음(비서 2 · IG 릴스 파일 · TikTok 받기)의 표지를 서명 주소가 만료되기 전에 우리 사본으로(12/8 총괄) · 실패해도 사본은 그대로"""
    try:
        sys.path.insert(0, str(HERE))
        import alltime
        alltime.pull_ext()
    except Exception as e:  # noqa: BLE001
        log(f"전체 기간 바깥 표지 오류({type(e).__name__}) → 사본은 그대로 진행")


def request():
    """'한 번 더' 표시만 남김(도는 중이면 그 회차가 끝날 때 다시 돎 · 안 도는 중이면 다음 시작이 지움)"""
    try:
        LOGS.mkdir(exist_ok=True)
        AGAIN.touch()
    except OSError:
        pass


def _again_since(t0):
    try:
        return AGAIN.stat().st_mtime >= t0
    except OSError:
        return False


def main():
    force = "--force" in sys.argv
    if not (HERE / "snapshot.on").exists():  # 켜기 스위치(사용자 확인 뒤에만 만듦 · 지우면 바로 멈춤)
        return
    LOGS.mkdir(exist_ok=True)
    try:  # 한 번에 하나만(30분 넘은 잠금은 버려진 것으로 봄)
        LOCKDIR.mkdir()
    except FileExistsError:
        if time.time() - LOCKDIR.stat().st_mtime < 1800:
            request()  # 12/21: 버리지 않고 '한 번 더' 표시 → 지금 도는 회차가 끝나면 바로 다시
            return
        LOCKDIR.rmdir()
        LOCKDIR.mkdir()
    t0 = None
    try:
        for i in range(2):  # 도는 동안 온 요청이 있으면 한 번 더(최대 1번 연속 · 그 뒤 요청은 표시가 남아 다음 회차가 처리)
            t0 = time.time()
            try:
                os.utime(LOCKDIR)  # 두 번째 회차도 30분 잠금 시계를 새로
                AGAIN.unlink()
            except OSError:
                pass
            _once(force)
            if not _again_since(t0):
                break
            if i == 0:
                log("도는 동안 새 요청이 와서 한 번 더 돌아요")
    finally:
        try:
            LOCKDIR.rmdir()
        except OSError:
            pass
    # 잠금을 푸는 순간 사이에 온 요청(보안 점검 12/21): 표시가 마지막 확인 뒤에 생겼으면 따로 한 번 시작(launchd 는 아직 이 작업이 도는 중으로 봐서 kickstart 가 안 먹음)
    if t0 and _again_since(t0):
        try:
            subprocess.Popen([sys.executable, "-B", str(Path(__file__).resolve())], cwd=str(HERE), stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        except Exception:
            pass


def _once(force):
    try:
        refs()
        radar()
        ext()
        heal()
        new = stamp()
        if not force and STAMP.exists() and STAMP.read_text().strip() == new:
            return
        env = {"PATH": PATH, "HOME": os.environ.get("HOME", str(Path.home())), "LANG": "en_US.UTF-8"}
        r = subprocess.run([NODE, str(HERE / "snapshot.mjs")], cwd=HERE, env=env, capture_output=True, text=True, timeout=600)
        if r.returncode != 0:
            # node 의 오류 원문에는 자료 조각이 섞일 수 있어서 남기지 않아요. 점검 실패(2)는 어떤 파일인지만 적힌 한 줄이라 그것만.
            why = r.stderr.strip().splitlines()[-1] if r.returncode == 2 and r.stderr.strip() else f"코드 {r.returncode}"
            log(f"사본 만들기 실패({why[:200]}) → 올리지 않음(지난 사본 그대로)")
            return
        man = manifest()
        n_ch, b_ch, n_gone, had = changes(man)
        if had and not n_ch and not n_gone and not force:
            STAMP.write_text(new)
            log(f"변경 없음 건너뜀(파일 {len(man)}개 그대로 · 올림 0)")
            return
        keys = env_keys()
        tok, acc = keys.get("CLOUDFLARE_API_TOKEN", ""), keys.get("CLOUDFLARE_ACCOUNT_ID", "")
        if not tok or not acc:
            log("Cloudflare 열쇠 없음 → 올리지 않음")
            return
        if not WRANGLER.exists():
            log("snapshot_tools 의 wrangler 가 없음 → 올리지 않음(cd snapshot_tools && npm ci)")
            return
        denv = dict(env, CLOUDFLARE_API_TOKEN=tok, CLOUDFLARE_ACCOUNT_ID=acc, WRANGLER_SEND_METRICS="false", CI="1")
        d = subprocess.run([NODE, str(WRANGLER), "pages", "deploy", "snapshot_site", "--project-name", PROJECT,
                            "--branch", "main", "--commit-dirty=true"],
                           cwd=HERE, env=denv, capture_output=True, text=True, timeout=900)
        out = (d.stdout or "") + (d.stderr or "")
        for s in (tok, acc):
            out = out.replace(s, "[가림]")
        if d.returncode == 0:
            STAMP.write_text(new)
            MANIFEST.write_text(json.dumps(man), encoding="utf-8")
            urls = re.findall(r"https://[a-z0-9.-]+\.pages\.dev", out)
            sent = f"바뀐 파일 {n_ch}개 · {b_ch // 1024}KB / 전체 {len(man)}개 · {sum(v[1] for v in man.values()) // 1024}KB" if had else f"첫 기록 · 전체 {len(man)}개"
            log(f"올림 성공 · {urls[-1] if urls else '-'} · {sent} · {r.stdout.strip()[:160]}")
        else:
            # wrangler 오류는 짧은 영어 안내뿐이지만, 그래도 주소 · 숫자 몇 줄만
            tail = " ".join(l.strip() for l in out.strip().splitlines()[-3:])
            log(f"올림 실패(지난 사본 그대로): {tail[:300]}")
    except Exception as e:  # 무슨 일이 있어도 지난 사본은 그대로
        log(f"올리기 중 오류({type(e).__name__}) → 지난 사본 그대로")


if __name__ == "__main__":
    main()
