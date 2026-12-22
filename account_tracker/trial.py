"""TikTok · Instagram 수집 횟수 늘리기 일주일 시험(2026-12-16 ~ 12-23 · 사용자 승인 12/16 '응, 둘 다' · 총괄)

- 켜기 · 끄기: 이 폴더의 trial_freq.on (첫 줄 = 마지막 날 YYYY-MM-DD). 지우면 바로 예전 방식(추가 회차는 아무것도 안 하고 끝).
- TikTok(yt-dlp · 로그인 없음): 08:40 · 14:40 + 19:40 · 23:40.
  추가 두 회차는 '최근 3일 안에 영상 올린 추적 계정'만 다시 읽기 · 회차당 60곳까지 · 쉼 간격 그대로.
  넓게 모음 새 계정 하루 30 → 60(회차당 15 그대로).
- Instagram(Graph API): 08:50 ~ 22:50 2시간마다 8회차 · 회차당 호출 40회까지(모든 IG 호출 합 · instagram.RUN_CAP)
  · 가장 오래 안 읽은 계정부터 · 80% 멈춤 그대로. 추가 회차(10 · 14 · 18 · 20 · 22시)는 계정 수집만.
- 멈춤 · 되돌림: TikTok 429 · 403 · 캡차 → 그날 TikTok 멈춤 + 추가 회차 · 새 계정 60 을 예전 값으로.
  Meta 막힘 · 한도 · 경고 → 그날 IG 멈춤(blockflag) + 추가 회차 쉼. 그날만이고 다음 날 시험은 이어감.
  되돌림은 logs/trial_freq.json 에 적고, 총괄에 알릴 막힘 파일(market_ext/tracker_blocked_날짜.json)에 한 줄.
- 기록: logs/trial_freq_runs.csv(회차마다 한 줄) · trial.daily() = 날짜별 비교(시험 전 7일과 나란히).
로그인해서 읽는 것(daram_gh · 추천 피드 · 브라우저 읽기)은 이 시험과 상관없음(늘리지 않음).
"""
import csv
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOGS = HERE / "logs"
ON = HERE / "trial_freq.on"
STATE = LOGS / "trial_freq.json"
RUNS = LOGS / "trial_freq_runs.csv"
KST = timezone(timedelta(hours=9))
START = "2026-12-16"

TT_SLOTS = ["08:40", "14:40", "19:40", "23:40"]
TT_BASE = {"08:40", "14:40"}
IG_SLOTS = ["08:50", "10:50", "12:50", "14:50", "16:50", "18:50", "20:50", "22:50"]
IG_BASE = {"08:50", "12:50", "16:50"}

TT_EXTRA_MAX = 60       # 추가 회차 한 번에 다시 읽는 계정 수
TT_EXTRA_DAYS = 3       # '최근 3일 안에 영상 올린' 계정
TT_EXTRA_GAP_H = 4      # 같은 계정을 이만큼 안에 또 읽지 않음
TT_NEW_PER_DAY = 60     # 넓게 모음 새 계정(평소 30)
IG_RUN_CAP = 40         # 회차당 IG 호출(모든 호출 합)
IG_BASE_ACC = 30        # 기본 회차(08:50 · 12:50 · 16:50)에서 계정 수집 몫 · 나머지 10 은 해시태그 · 확인 등


def now():
    return datetime.now(KST)


def today():
    return now().strftime("%Y-%m-%d")


def on():
    """시험 중인가(파일이 있고 마지막 날 안)"""
    try:
        last = ON.read_text(encoding="utf-8").split()[0]
    except (OSError, IndexError):
        return False
    return START <= today() <= last


def _state():
    try:
        d = json.loads(STATE.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def reverted(site):
    """오늘 그 사이트가 시험에서 되돌려졌나"""
    return today() in (_state().get(site) or [])


def active(site):
    """오늘 그 사이트에 시험 값을 쓰나(켜짐 · 오늘 되돌림 없음 · 오늘 막힘 없음)"""
    if not on() or reverted(site):
        return False
    try:
        import blockflag
        return not blockflag.stopped(site)
    except Exception:  # noqa: BLE001
        return True


def revert(site, why, log=print):
    """그날 시험 되돌림(막힘 · 경고) → 기록 + 총괄 알림 한 줄"""
    if not on() or reverted(site):
        return
    d = _state()
    d[site] = sorted(set(d.get(site) or []) | {today()})[-30:]
    try:
        LOGS.mkdir(exist_ok=True)
        tmp = STATE.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        tmp.replace(STATE)
    except OSError:
        pass
    name = {"tiktok": "TikTok", "instagram": "Instagram"}.get(site, site)
    back = "추가 회차 · 새 계정 60 → 예전 값" if site == "tiktok" else "추가 회차 쉼 · 3회차(08:50 · 12:50 · 16:50)로"
    if log:
        log(f"  ⚠ 수집 늘리기 시험: {name} 오늘 되돌림({back}) · {str(why)[:80]}")
    try:
        import blockflag
        blockflag.flag(site, f"수집 늘리기 시험 · {name} 막힘으로 오늘 되돌림({back}): {str(why)[:100]}",
                       "자동으로 되돌림 · 내일 다시 시험 값 · 계속 막히면 총괄 판단(trial_freq.on 을 지우면 시험 끝)")
    except Exception:  # noqa: BLE001
        pass


def slot(slots, t=None):
    """지금 가장 가까운 지난 회차 시각(따라잡기로 늦게 돌아도 원래 회차로 봄)"""
    t = t or now()
    hm = t.strftime("%H:%M")
    past = [s for s in slots if s <= hm]
    return past[-1] if past else slots[-1]  # 08:40 전이면 전날 마지막 회차(23:40 등)


def tt_extra(t=None):
    return slot(TT_SLOTS, t) not in TT_BASE


def ig_extra(t=None):
    return slot(IG_SLOTS, t) not in IG_BASE


def record(site, kind, accounts, calls, blocked="", note=""):
    """회차마다 한 줄(12/23 비교용)"""
    try:
        LOGS.mkdir(exist_ok=True)
        new = not RUNS.exists()
        with RUNS.open("a", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            if new:
                w.writerow(["at", "site", "slot", "kind", "accounts", "calls", "blocked", "note"])
            sl = slot(TT_SLOTS if site == "tiktok" else IG_SLOTS)
            w.writerow([now().isoformat(timespec="minutes"), site, sl, kind, accounts, calls, blocked, note[:120]])
    except OSError:
        pass


def daily(conn, days_before=7):
    """날짜별 비교: 하루 읽은 계정 수 · 호출 수 · 막힘 · 올린 당일 잡은 새 영상 수(시험 전 7일과 나란히)"""
    start = datetime.strptime(START, "%Y-%m-%d").date()
    d0 = (start - timedelta(days=days_before)).isoformat()
    out = {}
    for site, tbl in (("tiktok", "tt_accounts"), ("instagram", "ig_accounts")):
        rows = {}
        # 올린 당일 잡은 새 영상: 첫 관측(vph_obs) 날짜(KST) = 올린 날짜(KST)
        q = """SELECT o.video_id, MIN(o.at) FROM vph_obs o WHERE o.platform=? GROUP BY o.video_id HAVING MIN(o.at) >= ?"""
        pub = {}
        if site == "tiktok":
            pub = dict(conn.execute("SELECT video_id, published FROM tt_videos WHERE published >= ?", (d0,)))
        else:
            pub = dict(conn.execute("SELECT media_id, published FROM ig_media WHERE published >= ?", (d0,)))
        for vid, first in conn.execute(q, (site, d0)):
            try:  # 12/17 총괄: 그날 처음 본 새 게시물 수(올린 날 상관없이 · 12/23 평가에 '늘어난 게시물 수')
                fd0 = datetime.fromisoformat(str(first).replace("Z", "+00:00")).astimezone(KST).date().isoformat()
                r0 = rows.setdefault(fd0, {"same_day_new": 0})
                r0["new_seen"] = r0.get("new_seen", 0) + 1
            except ValueError:
                pass
            p = pub.get(vid)
            if not p or not first:
                continue
            try:
                pd = datetime.fromisoformat(str(p).replace("Z", "+00:00").replace("+0000", "+00:00")).astimezone(KST).date().isoformat()
                fd = datetime.fromisoformat(str(first).replace("Z", "+00:00")).astimezone(KST).date().isoformat()
            except ValueError:
                continue
            if pd == fd:
                r = rows.setdefault(fd, {"same_day_new": 0})
                r["same_day_new"] += 1
        out[site] = rows
    try:
        with RUNS.open(encoding="utf-8") as f:
            for r in csv.DictReader(f):
                day = (r.get("at") or "")[:10]
                x = out.setdefault(r["site"], {}).setdefault(day, {"same_day_new": 0})
                x["runs"] = x.get("runs", 0) + 1
                x["accounts"] = x.get("accounts", 0) + int(r.get("accounts") or 0)
                x["calls"] = x.get("calls", 0) + int(r.get("calls") or 0)
                if r.get("blocked"):
                    x["blocked"] = (x.get("blocked") or "") + r["blocked"][:40] + " "
    except (OSError, ValueError, KeyError):
        pass
    return {s: dict(sorted(v.items())) for s, v in out.items()}


if __name__ == "__main__":
    import sqlite3
    print(json.dumps({"on": on(), "tiktok": active("tiktok"), "instagram": active("instagram"),
                      "tt_slot": slot(TT_SLOTS), "ig_slot": slot(IG_SLOTS),
                      "daily": daily(sqlite3.connect(HERE / "data" / "tracker.db", timeout=60))}, ensure_ascii=False, indent=1))
