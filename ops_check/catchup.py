#!/usr/bin/env python3
"""맥이 꺼지거나 잠들어 놓친 예약 작업을 맥이 켜질 때 한 번 따라잡아요(총괄 관리 · 2026-12-08 · 사용자 지시).

쓰는 법(launchd plist 의 ProgramArguments 앞에 붙이기):
  python3 -B ops_check/catchup.py --name trend-explain --slots 12:30,18:30 -- python3 -B keyword_rank/explain_job.py
  python3 -B ops_check/catchup.py --name weekly-brief --slots 10:00 --weekday 1 -- python3 -B keyword_rank/weekly_brief.py
plist 에는 기존 StartCalendarInterval 을 그대로 두고 RunAtLoad=true · StartInterval=900 을 더해요.
  - 정해진 시각에 불리면: 방금 지난 시각을 아직 못 했으니 바로 실행.
  - 켜질 때 · 15분마다 불리면: 가장 최근 예정 시각을 이미 했으면 바로 끝(0.1초 · 비용 0), 못 했으면 그때 한 번만 실행.
  - 여러 번 놓쳐도 가장 최근 것 한 번만 실행해요(할당량 · 비용이 늘지 않게).
  - 성공(종료 코드 0)했을 때만 '마지막 성공'을 적어요. 실패하면 15분 뒤 다시 시도해요(최대 --max-tries 번 · 기본 3).
  - 처음 붙일 때(기록 없음)는 실행하지 않고 지금을 기록만 해요(붙이자마자 갑자기 도는 일 없음).
  - 인터넷이 아직 안 붙었으면 최대 5분 기다려요. 같은 작업이 이미 돌고 있으면 그냥 끝나요.
기록: ~/Library/Application Support/ghs-catchup/<이름>.json · <이름>.log (비밀값은 적지 않음)
"""
import argparse, datetime as dt, fcntl, json, os, socket, subprocess, sys, time
from pathlib import Path

STATE = Path(os.environ.get("GHS_CATCHUP_STATE") or (Path.home() / "Library" / "Application Support" / "ghs-catchup"))
HERE = Path(__file__).resolve().parent


# ── 잠자기 뒤 차례로 따라잡기 (12/22 · 사용자 지시 '깨어난 뒤 멈췄던 작업이 문제 없이 순차적으로') ──
# 맥이 깨어나면 launchd 가 놓친 작업을 거의 같은 순간에 한꺼번에 불러요. 그래서
#  ① 순서표(catchup_order.json · 작은 숫자 먼저: 수집 → 설명 · 브리프 → 배포 → 뒷정리)대로 시작하고
#  ② 깨어난 직후 90초는 와이파이 · 이름풀이 · Tailscale 이 자리 잡길 기다리고(인터넷 · 이름풀이 둘 다 되어야 시작)
#  ③ 줄 서 있는 작업은 대기 표(_queue/)에 이름을 적어 서로 보이게 해요(앞 순서 작업이 줄에 있으면 먼저 보내요).
# 이 새 부분이 어디서 틀려도 작업은 그대로 시작해요(줄 서기가 일을 막지 않게 · 예외는 모두 삼킴).
def job_order(name):
    try:
        t = json.loads((HERE / "catchup_order.json").read_text(encoding="utf-8"))
        return int(t.get("order", {}).get(name, t.get("default", 50)))
    except Exception:
        return 50


def wake_age():
    """마지막으로 깨어난 뒤 지난 초(모르면 큰 수)."""
    try:
        out = subprocess.run(["/usr/sbin/sysctl", "-n", "kern.waketime"], capture_output=True, text=True, timeout=5).stdout
        sec = int(out.split("sec =")[1].split(",")[0])
        return max(0.0, time.time() - sec)
    except Exception:
        return 9999.0


def dns_ok():
    try:
        socket.getaddrinfo("api.github.com", 443)
        return True
    except OSError:
        return False


def pid_alive(pid):
    try:
        os.kill(int(pid), 0)
        return True
    except Exception:
        return False


def lower_waiting(qdir, me, my_order):
    """나보다 앞 순서이면서 아직 줄에 서 있는(살아 있는) 작업이 있나."""
    try:
        for f in qdir.glob("*.json"):
            if f.stem == me:
                continue
            try:
                q = json.loads(f.read_text())
            except Exception:
                continue
            if not pid_alive(q.get("pid", 0)) or time.time() - q.get("ts", 0) > 1200:
                try:
                    f.unlink()
                except OSError:
                    pass
                continue
            if (q.get("order", 50), f.stem) < (my_order, me):
                return True
    except Exception:
        return False
    return False


def latest_slot(now, slots, weekday):
    """now 이전(같거나)의 가장 최근 예정 시각. weekday: 1=월 … 7=일(launchd 와 같게 0도 일요일)."""
    best = None
    for back in range(0, 8 if weekday is not None else 2):
        day = (now - dt.timedelta(days=back)).date()
        if weekday is not None and day.isoweekday() % 7 != weekday % 7:
            continue
        for h, m in slots:
            t = dt.datetime.combine(day, dt.time(h, m))
            if t <= now and (best is None or t > best):
                best = t
    return best


def net_ok():
    for host in (("1.1.1.1", 443), ("8.8.8.8", 53)):
        try:
            socket.create_connection(host, timeout=5).close()
            return True
        except OSError:
            pass
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--slots", required=True, help="HH:MM,HH:MM")
    ap.add_argument("--weekday", type=int, default=None)
    ap.add_argument("--max-tries", type=int, default=3)
    ap.add_argument("--force", action="store_true", help="지금 한 번 바로 다시 실행(현황 화면의 '다시 하기' 버튼 · 12/21 사용자 지시) · 이미 돌고 있으면 건너뜀 · 시작 줄 · 실패 횟수 제한은 무시")
    ap.add_argument("--max-runtime", type=int, default=14400, help="이 초를 넘기면 작업을 끊고 실패로 처리(기본 4시간 · 12/14 맥 잠듦으로 4일 끌린 일 방지)")
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    a = ap.parse_args()
    # 서브 맥 가드(12/14 · 두 맥 운영): ~/.ghs_role 첫 낱말이 'sub' 이면 자동 작업을 하지 않고 끝내요(메인 맥만 돌려서 같은 수집 · 비용이 두 번 나가지 않게)
    try:
        if (Path.home() / ".ghs_role").read_text(encoding="utf-8").split()[0].lower() == "sub":
            print("서브 맥 · 자동 작업은 메인 맥(GHS_mac)만 해요 · 건너뜀")
            return 0
    except Exception:
        pass
    cmd = a.cmd[1:] if a.cmd[:1] == ["--"] else a.cmd
    if not cmd:
        sys.exit("실행할 명령이 없어요(-- 뒤에 적기)")
    slots = [tuple(int(x) for x in s.split(":")) for s in a.slots.split(",")]

    STATE.mkdir(parents=True, exist_ok=True)
    sf, lf = STATE / f"{a.name}.json", STATE / f"{a.name}.log"
    log = lambda msg: lf.open("a", encoding="utf-8").write(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n")

    now = dt.datetime.now()
    st = json.loads(sf.read_text()) if sf.exists() else None
    if st is None:
        sf.write_text(json.dumps({"last_ok": now.isoformat(timespec="seconds"), "tries": {}}))
        log("처음 붙임 · 지금을 기록만 하고 실행 안 함")
        return 0
    slot = latest_slot(now, slots, a.weekday)
    if a.force:
        slot = slot or now.replace(second=0, microsecond=0)  # 수동 다시 하기: 이미 했어도 · 실패를 여러 번 했어도 지금 한 번 더
    elif slot is None or dt.datetime.fromisoformat(st["last_ok"]) >= slot:
        return 0  # 할 일 없음
    key = slot.isoformat(timespec="minutes")
    tries = 0 if a.force else st.get("tries", {}).get(key, 0)
    if tries >= a.max_tries and not a.force:
        return 0  # 이 시각은 이미 여러 번 실패 · 다음 예정 시각까지 쉼

    lock = (STATE / f"{a.name}.lock").open("w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return 0  # 이미 돌고 있음

    # 작업이 도는 동안은 맥이 다시 잠들지 않게(12/18 · 사용자 지시 '깨어나면 자동 진행'): 이 프로세스가 끝나면 함께 끝나요.
    # -i = 가만히 있어 잠드는 것 막기 · -s = 전원 연결 때 덮은 채 깨어난 경우도 막기. 사용자가 덮개를 덮어 재우는 것은 막지 않아요.
    try:
        subprocess.Popen(["/usr/bin/caffeinate", "-is", "-w", str(os.getpid())], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass

    # 줄 서기(12/22): 깨어난 직후 한꺼번에 불린 작업들이 서로 보이도록, 인터넷을 기다리기 전에 먼저 대기 표에 이름을 적어요.
    my_order = job_order(a.name)
    qdir = STATE / "_queue"
    qf = qdir / f"{a.name}.json"
    queued = False
    if not a.force:
        try:
            qdir.mkdir(exist_ok=True)
            qf.write_text(json.dumps({"order": my_order, "pid": os.getpid(), "ts": time.time()}))
            queued = True
        except Exception:
            pass
    for _ in range(10):
        if net_ok() and dns_ok():  # 인터넷 + 이름풀이 둘 다 되어야(깨어난 직후엔 연결만 되고 이름풀이가 늦는 일이 있어요)
            break
        time.sleep(30)
    if not a.force:  # 깨어난 직후 90초는 와이파이 · Tailscale · 이름풀이가 자리 잡길 기다려요
        try:
            left = float(os.environ.get("GHS_CATCHUP_SETTLE", 90)) - wake_age()
            if left > 0:
                time.sleep(left)
        except Exception:
            pass
    late = (now - slot).total_seconds() / 60
    log(f"실행 · 예정 {key}" + (f" · {late:.0f}분 늦게(따라잡기)" if late > 10 else "") + f" · 시도 {tries + 1}" + (f" · 순서 {my_order}" if queued else ""))
    # 시작 줄 세우기(12/15 · 사용자 지시 '몰림 줄이기'): 여러 작업이 같은 순간에 시작해 연결 · 내려받기가 한꺼번에 몰리지 않게,
    # 전역 문(_start_gate.lock)을 잡은 작업만 시작하고 START_GAP 초 뒤에 문을 풀어 다음 작업이 시작해요(작업이 오래 돌아도 문은 그 뒤 풀림).
    # 12/22: 문을 잡아도 앞 순서(숫자가 작은) 작업이 아직 줄에 서 있으면 문을 돌려주고 기다려요(수집 → 설명 · 브리프 → 배포 순).
    START_GAP = float(os.environ.get("GHS_CATCHUP_GAP", 45))
    gate = (STATE / "_start_gate.lock").open("w")
    got = False
    deadline = time.time() + 900
    last_touch = time.time()
    while not a.force and time.time() < deadline:  # 최대 약 15분 기다림(못 잡아도 실행은 해요 · 일을 놓치지 않게)
        try:
            fcntl.flock(gate, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            time.sleep(2)
            continue
        if queued and lower_waiting(qdir, a.name, my_order):
            fcntl.flock(gate, fcntl.LOCK_UN)
            time.sleep(3)
            if time.time() - last_touch > 30:
                try:
                    qf.write_text(json.dumps({"order": my_order, "pid": os.getpid(), "ts": time.time()}))
                    last_touch = time.time()
                except Exception:
                    pass
            continue
        got = True
        break
    if queued:
        try:
            qf.unlink()
        except OSError:
            pass
    if got:
        import threading
        threading.Timer(START_GAP, lambda: fcntl.flock(gate, fcntl.LOCK_UN)).start()
    elif not a.force:
        log("시작 줄이 길어 15분 넘게 기다림 · 그대로 실행")
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace")
        try:
            _o, _e = proc.communicate(timeout=a.max_runtime)
        except subprocess.TimeoutExpired:
            proc.kill(); proc.communicate()
            raise
        r = subprocess.CompletedProcess(cmd, proc.returncode, _o, _e)
    except subprocess.TimeoutExpired as e:
        log(f"너무 오래 돎({a.max_runtime}초 넘김) · 끊음 · 15분 뒤 다시")
        r = subprocess.CompletedProcess(cmd, 124, "", "시간 초과로 끊음")
    sys.stdout.write(r.stdout)  # launchd 기록 파일에는 지금처럼 그대로 남김
    sys.stderr.write(r.stderr)
    rc = r.returncode
    why = next((l.strip() for l in reversed((r.stderr or r.stdout).splitlines()) if l.strip()), "")[:160]

    st = json.loads(sf.read_text())
    if rc == 0:
        st["last_ok"] = dt.datetime.now().isoformat(timespec="seconds")
        st["tries"] = {}
        log("성공")
    else:
        st.setdefault("tries", {})[key] = tries + 1
        st["tries"] = {key: st["tries"][key]}
        log(f"실패(종료 코드 {rc}) · " + ("수동 실행이라 자동으로 다시 하지 않아요(화면의 다시 하기를 누르세요)" if a.force else "15분 뒤 다시") + (f" · 마지막 줄: {why}" if why else ""))
    sf.write_text(json.dumps(st))
    return rc


if __name__ == "__main__":
    sys.exit(main())
