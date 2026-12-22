"""막혔을 때 공통 표시(market_ext/막혔을_때.md · 12/16 총괄 · 사용자 지시) — 계정 추적의 TikTok(yt-dlp · 공개 주소) · Instagram(Graph API)

- 그날 멈춤: logs/{site}_stop.day (한국 날짜) · 429 · 한도 · 막힘 2번이면 그날 그 사이트는 다시 부르지 않음(재시도 X · 우회 X).
- 연달아 막힌 날: logs/block_days.json {site: [날짜, …]} · 3일 연달아면 총괄에 알릴 막힘 파일.
- 총괄에 알릴 막힘(토큰 만료 · 3일 연달아 · 계정 경고): ../market_ext/tracker_blocked_YYYY-MM-DD.json 의 blocked 칸
  → 건강 검진 ㉗(ops_check/blocked.py)이 하루 3번 읽어 총괄에 ❓ 막힘. 기존 자료는 건드리지 않음 · 호출 0.
"""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOGS = HERE / "logs"
DAYS = LOGS / "block_days.json"
MARKET = HERE.parent / "market_ext"
KST = timezone(timedelta(hours=9))
ALERT_DAYS = 3


def today():
    return datetime.now(KST).strftime("%Y-%m-%d")


def _f(site):
    return LOGS / f"{site}_stop.day"


def stopped(site):
    """오늘 그 사이트가 '그날 멈춤'이면 True"""
    try:
        return _f(site).read_text(encoding="utf-8").split()[0] == today()
    except (OSError, IndexError):
        return False


def _days():
    try:
        d = json.loads(DAYS.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def streak(site):
    """오늘까지 연달아 막힌 날 수"""
    got = set(_days().get(site) or [])
    n, d = 0, datetime.now(KST).date()
    while d.isoformat() in got:
        n += 1
        d -= timedelta(days=1)
    return n


def stop(site, why, log=None):
    """오늘 그 사이트 멈춤 표시 + 막힌 날 기록 · 3일 연달아면 총괄 알림 파일 → 연달아 막힌 날 수"""
    try:
        LOGS.mkdir(exist_ok=True)
        _f(site).write_text(f"{today()} {str(why)[:160]}\n", encoding="utf-8")
        d = _days()
        lst = sorted(set(d.get(site) or []) | {today()})[-14:]
        d[site] = lst
        tmp = DAYS.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        tmp.replace(DAYS)
    except OSError:
        pass
    n = streak(site)
    if log:
        log(f"  ⚠ {site}: 막힘 → 오늘은 이 사이트 멈춤(재시도 · 우회 없음 · {n}일째) · {str(why)[:80]}")
    if n >= ALERT_DAYS:
        name = {"tiktok": "TikTok(yt-dlp · 맥)", "instagram": "Instagram(Graph API)"}.get(site, site)
        flag(site, f"{name} {n}일 연달아 막힘: {str(why)[:100]}",
             "쿠키 · 로그인은 넣지 않음 · 총괄 판단(쉬기 · 주기 줄이기)" if site == "tiktok" else "Meta 화면 확인 필요")
    return n


def flag(site, seen, need, account=""):
    """총괄에 알릴 막힘 한 줄(오늘 파일 · 같은 사이트 · 같은 할 일은 하루 한 줄)"""
    try:
        f = MARKET / f"tracker_blocked_{today()}.json"
        d = {}
        if f.exists():
            d = json.loads(f.read_text(encoding="utf-8"))
        rows = d.get("blocked") or []
        if any((r.get("site"), r.get("need")) == (site, need) for r in rows):
            return
        rows.append({"site": site, "account": account, "seen": seen[:200], "need": need,
                     "at": datetime.now(KST).isoformat(timespec="minutes")})
        d = {"date": today(), "from": "계정 추적(account_tracker)", "note": "막혔을_때.md · 총괄에 ❓ 막힘", "blocked": rows}
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(f)
    except (OSError, ValueError):
        pass
