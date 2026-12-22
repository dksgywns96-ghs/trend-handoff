"""Instagram 추적 계정 상한을 단계적으로 올리기(2026-12-16 · 총괄 · 사용자 지시 '표본 빨리 늘리기')

- 상한 150 → 200 에서 시작해 3일마다 +50 → 300 까지. Meta 가 진짜 한도 오류(코드 4 · 17 · 32 · 613 → '멈춤: Meta 호출 한도')를 낸 날이 있으면 바로 50 줄임(150 아래로는 안 내림).
  사용률 80% 멈춤 규칙(instagram.USAGE_STOP)은 그대로 — 한 회차에 다 못 읽은 계정은 같은 날 12:50 · 16:50 회차에 이어 읽음(돌려 읽기).
- 목록 전체 상한(sources.LIST_MAX 600)은 Instagram 이 늘어난 만큼만 같이 늘림(YouTube · TikTok 몫은 그대로).
- 상태: data/ig_cap.json {cap, since, history[]} · 비용 0(무료 Graph API) · 사이트 수집 계정이라 한도 경고가 나면 바로 줄임.
"""
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
STATE = HERE / "data" / "ig_cap.json"
LOG = HERE / "logs" / "instagram.log"
KST = timezone(timedelta(hours=9))
BASE, START, STEP, TOP, EVERY_DAYS = 150, 200, 50, 300, 3


def _today():
    return datetime.now(KST).strftime("%Y-%m-%d")


def _load():
    try:
        d = json.loads(STATE.read_text(encoding="utf-8"))
        if isinstance(d.get("cap"), int):
            return d
    except (OSError, ValueError):
        pass
    return {"cap": START, "since": _today(), "history": [f"{_today()} 시작 {START}"]}


def cap():
    """지금 상한(읽기만 · 파일이 없으면 START)"""
    return max(BASE, min(TOP, _load()["cap"]))


def _limit_days(n=2):
    """최근 n일 중 Meta 진짜 한도 오류로 멈춘 날 수(우리 쪽 80% 멈춤은 정상 돌려 읽기라 안 셈)"""
    try:
        txt = LOG.read_text(encoding="utf-8")[-400_000:]
    except OSError:
        return 0
    days = {(datetime.now(KST) - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(n)}
    hit = {m.group(1) for m in re.finditer(r"^(\d{4}-\d{2}-\d{2}) \d{2}:\d{2} KST · 멈춤: Meta 호출 한도", txt, re.M)}
    return len(days & hit)


def step(log=print):
    """하루 한 번(Instagram 칸): 오늘 · 어제 한도 오류 → 50 줄임(하루 한 번만) · 3일 지났고 최근 2일 한도 없음 → 50 올림 → 지금 상한"""
    d = _load()
    c, since = d["cap"], d.get("since") or _today()
    if _limit_days(2) >= 1 and c > BASE and since != _today():
        c = max(BASE, c - STEP)
        d["history"] = (d.get("history") or [])[-20:] + [f"{_today()} Meta 한도 오류 → {c}"]
        d["since"] = _today()
        log(f"  · Instagram 추적 상한 줄임: {d['cap']} → {c}(Meta 호출 한도 오류)")
    elif c < TOP and _limit_days(2) == 0 and since <= (datetime.now(KST) - timedelta(days=EVERY_DAYS)).strftime("%Y-%m-%d"):
        c = min(TOP, c + STEP)
        d["history"] = (d.get("history") or [])[-20:] + [f"{_today()} 올림 → {c}"]
        d["since"] = _today()
        log(f"  · Instagram 추적 상한 올림: {d['cap']} → {c}")
    d["cap"] = c
    if not STATE.exists() or c != _load().get("cap"):
        tmp = STATE.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(STATE)
    return c


def list_extra():
    """목록 전체 상한에 더할 몫(Instagram 이 150 넘게 늘어난 만큼)"""
    return max(0, cap() - BASE)
