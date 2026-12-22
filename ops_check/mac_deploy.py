"""대시보드 수집 · 배포가 맥에서 도는 동안(12/17~ · GitHub Actions 멈춤) 그 상태를 읽어요. 읽기만.
status() → None(맥 방식 아님 → 예전처럼 Actions 를 봄) 또는 (ok|warn|bad, 한 줄)"""
import json
from datetime import datetime
from pathlib import Path

PLIST = Path.home() / "Library/LaunchAgents/com.ghs.dashboard-run.plist"
STATE = Path.home() / "Library/Application Support/ghs-catchup/dashboard-run.json"


def status(now=None):
    if not PLIST.exists():
        return None
    now = (now or datetime.now()).replace(tzinfo=None)
    look = "로그 ~/Library/Logs/dashboard-run.log · 대시보드 세션에 일감"
    try:
        d = json.loads(STATE.read_text(encoding="utf-8"))
        last = datetime.fromisoformat(d["last_ok"])
    except (OSError, ValueError, KeyError, TypeError):
        return ("bad", f"맥 배포 성공 기록을 못 읽음 → {look}")
    hours = (now - last).total_seconds() / 3600
    when = f"마지막 성공 {last:%m/%d %H:%M}(맥)"
    tries = max([int(v) for v in (d.get("tries") or {}).values() if isinstance(v, int)], default=0)
    if tries >= 2 or hours > 30:
        return ("bad", f"맥 배포가 안 되고 있어요 · {when} · 실패 시도 {tries} → {look}")
    if tries == 1 or hours > 17:
        return ("warn", f"{when} · 다음 회차(09:15 · 10:30 · 13:30 · 18:15)가 되는지 확인")
    return ("ok", f"정상 · {when}")
