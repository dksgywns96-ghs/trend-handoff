#!/usr/bin/env python3
"""유튜브 요청 공용 문지기(2026-12-21 · 총괄 · 사용자 지시 '연속으로 해도 괜찮은 확실한 방법').

이 맥에서 yt-dlp 로 유튜브를 건드리는 모든 프로그램(다운로더 · 계정 추적 hooks/scene_ai …)이 **같은 집 인터넷 주소**를
쓰기 때문에, 한 곳이 몰아서 요청하면 모두가 '자동 접속 의심(Sign in to confirm you're not a bot)'에 걸려요(12/21 밤 실제로 겪음).
그래서 유튜브 요청은 아래 규칙으로 **한 줄로 세워서** 보내요. 우회(쿠키 · 접속 방식 바꾸기)는 하지 않고 '천천히 · 한 번에 하나 · 걸리면 쉬기'만 해요.

규칙
- 한 번에 하나: 파일 잠금으로 여러 프로그램이 동시에 보내지 않아요(앞 요청이 끝나야 다음).
- 사이 간격: 끝난 뒤 다음 요청까지 조회 6~12초 · 받기 12~20초 · 댓글 8~14초(무작위).
- 예산: 10분에 20번 · 한 시간에 120번을 넘으면 기다려요(오래 기다려야 하면 Busy).
- 걸리면 쉬기: 봇 확인 · 429 · 속도 제한 글이 나오면 15 → 30 → 60 → 120분(12시간 조용하면 처음부터) 동안 **새 요청을 아예 안 보내요**(Cooldown).
- 유튜브가 아닌 주소(틱톡 · 인스타 …)는 문지기를 거치지 않아요.

쓰는 법(파이썬)
    import sys; sys.path.insert(0, "<루트>/ops_check"); import yt_gate
    try:
        r = yt_gate.run([YTDLP, ...인자...], url=url, who="다운로더", kind="info")   # kind: info | download | comments
    except yt_gate.Cooldown as e:   # e.until(시각) · e.minutes(남은 분) · str(e) = 쉬운 한국어 안내
        ...
    except yt_gate.Busy as e:       # 너무 오래 기다려야 함
        ...
    if r.gate_blocked: ...          # 이번 요청이 봇 확인으로 막혔고, 문지기가 쉬기를 시작함
보기:  python3 ops_check/yt_gate.py status      (쉬는 중인지 · 최근 요청 수 · 최근 막힘)
"""
import fcntl
import json
import os
import random
import re
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

DIR = Path(os.environ.get("GHS_YT_GATE_DIR") or (Path.home() / "Library/Application Support/ghs-yt-gate"))
STATE = DIR / "state.json"
LOCK = DIR / "gate.lock"
FAST = bool(os.environ.get("GHS_YT_GATE_FAST"))  # 시험용: 간격을 아주 짧게
YT_HOSTS = ("youtube.com", "youtu.be", "youtube-nocookie.com")
BLOCK_RE = re.compile(r"not a bot|sign in to confirm|http error 429|too many requests|rate-?limited by youtube", re.I)
PACE = {"info": (6, 6), "download": (12, 8), "comments": (8, 6)}  # (기본 초, 무작위 더하기 초)
LEVELS = [15, 30, 60, 120]  # 쉬는 시간(분) — 연달아 막힐수록 길게
MAX_10MIN, MAX_HOUR = 20, 120
DECAY_SEC = 12 * 3600


class Cooldown(Exception):
    """유튜브가 이 맥의 접속을 의심해서 문지기가 쉬는 중 — 새 요청을 보내지 않았어요."""

    def __init__(self, until):
        self.until = until
        self.minutes = max(1, int((until - time.time()) / 60) + 1)
        super().__init__(f"유튜브가 이 맥의 접속을 잠시 자동 접속으로 의심하고 있어요(영상 문제가 아니에요). "
                         f"약 {self.minutes}분 뒤에 다시 해 주세요. 계속 누르면 더 오래 막힐 수 있어서 그동안은 요청을 보내지 않아요.")


class Busy(Exception):
    """다른 유튜브 요청이 많거나 예산을 넘어서 한참 기다려야 해요."""


def is_youtube(url):
    try:
        h = (urlparse(str(url)).hostname or "").lower()
    except ValueError:
        return False
    return any(h == d or h.endswith("." + d) for d in YT_HOSTS)


def _load():
    try:
        st = json.loads(STATE.read_text(encoding="utf-8"))
        if not isinstance(st, dict):
            raise ValueError
    except (OSError, ValueError):
        st = {}
    st.setdefault("level", 0)
    st.setdefault("cooldown_until", 0)
    st.setdefault("last_block", 0)
    st.setdefault("last_end", 0)
    st.setdefault("calls", [])
    st.setdefault("blocks", [])
    return st


def _save(st):
    DIR.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, STATE)


def _decay(st, now):
    if st["level"] and now - st["last_block"] > DECAY_SEC:
        st["level"] = 0


def _block(st, now, who, kind):
    minutes = LEVELS[min(st["level"], len(LEVELS) - 1)]
    st["level"] += 1
    st["cooldown_until"] = now + minutes * 60
    st["last_block"] = now
    st["blocks"] = (st["blocks"] + [{"t": now, "who": who, "kind": kind, "min": minutes}])[-30:]


def check():
    """요청을 보내지 않고 쉬는 중인지만 확인 — 쉬는 중이면 Cooldown."""
    st = _load()
    if st["cooldown_until"] > time.time():
        raise Cooldown(st["cooldown_until"])


def run(cmd, url=None, who="?", kind="info", timeout=120, max_wait=900, **kw):
    """yt-dlp 같은 명령을 문지기를 거쳐 실행해 CompletedProcess(text=True · capture_output) 를 돌려줘요.
    url 이 유튜브가 아니면 문지기 없이 그냥 실행해요."""
    kw.setdefault("capture_output", True)
    kw.setdefault("text", True)
    if url is not None and not is_youtube(url):
        r = subprocess.run(cmd, timeout=timeout, **kw)
        r.gate_blocked = False
        return r
    DIR.mkdir(parents=True, exist_ok=True)
    deadline = time.time() + max_wait
    with open(LOCK, "a+") as lf:
        while True:
            try:
                fcntl.flock(lf, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.time() > deadline:
                    raise Busy("다른 유튜브 요청이 처리 중이에요. 조금 뒤에 다시 해 주세요.")
                time.sleep(0.3)
        try:
            st = _load()
            now = time.time()
            if st["cooldown_until"] > now:
                raise Cooldown(st["cooldown_until"])
            _decay(st, now)
            # 예산: 10분 · 1시간 안의 요청 수
            st["calls"] = [t for t in st["calls"] if now - t < 3600]
            c10 = [t for t in st["calls"] if now - t < 600]
            need = 0.0
            if len(st["calls"]) >= MAX_HOUR:
                need = max(need, st["calls"][0] + 3600 - now)
            if len(c10) >= MAX_10MIN:
                need = max(need, c10[0] + 600 - now)
            # 사이 간격
            base, jit = PACE.get(kind, PACE["info"])
            if FAST:
                base, jit = 0.3, 0.2
            gap = st["last_end"] + base + random.uniform(0, jit) - now
            need = max(need, gap)
            if need > 0:
                if time.time() + need > deadline:
                    raise Busy(f"유튜브 요청이 많아서 약 {int(need)}초 더 기다려야 해요.")
                time.sleep(need)
            started = time.time()
            r = None
            try:
                r = subprocess.run(cmd, timeout=timeout, **kw)
            finally:
                end = time.time()
                st["calls"].append(started)
                st["last_end"] = end
                blocked = bool(r is not None and BLOCK_RE.search((r.stderr or "") + "\n" + (r.stdout if isinstance(r.stdout, str) and len(r.stdout) < 4000 else "")))
                if blocked:
                    _block(st, end, who, kind)
                _save(st)
            r.gate_blocked = blocked
            return r
        finally:
            fcntl.flock(lf, fcntl.LOCK_UN)


def status():
    st = _load()
    now = time.time()
    calls = [t for t in st["calls"] if now - t < 3600]
    return {
        "cooldown": st["cooldown_until"] > now,
        "cooldown_until": st["cooldown_until"],
        "minutes_left": max(0, int((st["cooldown_until"] - now) / 60) + 1) if st["cooldown_until"] > now else 0,
        "level": st["level"],
        "calls_10min": sum(1 for t in calls if now - t < 600),
        "calls_1h": len(calls),
        "blocks_24h": sum(1 for b in st["blocks"] if now - b["t"] < 86400),
        "last_block": st["last_block"],
        "last_blocks": st["blocks"][-5:],
    }


def _cli(argv):
    cmd = argv[1] if len(argv) > 1 else "status"
    if cmd == "status":
        s = status()
        if s["cooldown"]:
            print(f"쉬는 중 · 약 {s['minutes_left']}분 남음 · 단계 {s['level']} · 최근 1시간 요청 {s['calls_1h']}")
        else:
            print(f"정상 · 최근 10분 {s['calls_10min']}번 · 1시간 {s['calls_1h']}번 · 24시간 막힘 {s['blocks_24h']}번")
        if s["last_blocks"]:
            for b in s["last_blocks"]:
                print("  막힘", time.strftime("%m-%d %H:%M", time.localtime(b["t"])), b["who"], b["kind"], f"{b['min']}분 쉼")
        return 0
    if cmd == "json":
        print(json.dumps(status(), ensure_ascii=False))
        return 0
    if cmd == "reset":  # 사용자가 직접 풀고 싶을 때만(더 길게 막힐 수 있어요)
        st = _load()
        st.update(level=0, cooldown_until=0)
        _save(st)
        print("쉬는 상태를 풀었어요.")
        return 0
    print("쓰는 법: yt_gate.py status | json | reset")
    return 2


if __name__ == "__main__":
    sys.exit(_cli(sys.argv))
