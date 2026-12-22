"""학습 칸에 넣은 것이 '대기 · 분석 중'에서 안 넘어가는지 (총괄 · 12/18 사용자 지시 '반복되는 이유 검토해서 시스템 개선'). 읽기만 · 비용 0.
까닭: 영상 분석 지연(12/17)만 고치고 채널 상태 · 데이터베이스 잠김은 검사에 없어서 사용자가 먼저 발견했어요.
보는 것: ① 영상 '분석 중' 3시간 넘음 ② 채널 대기가 이미 모였는데 안 닫힘 / 24시간 넘음(시각 전체로 · 12/21 고침) ③ 서버 기록의 '데이터베이스 잠김'(최근 24시간)"""
import json
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "account_tracker/data/tracker.db"
ERR = ROOT / "account_tracker/logs/server.err.log"
OUT = ROOT / "account_tracker/logs/server.out.log"
QUEUE = ROOT / "account_tracker/logs/ref_queue.jsonl"
SEEN = ROOT / "ops_check/기록/stuck_locked.json"
KST = timezone(timedelta(hours=9))


def _recent(key, path, mark):
    """서버 기록에는 시각이 없어서, mark 줄 수가 늘어난 시각을 적어 두고 24시간 안이면 알려요. 반환 새로 늘어난 수."""
    try:
        n = path.read_text(encoding="utf-8", errors="replace").count(mark)
    except OSError:
        return 0
    try:
        all_ = json.loads(SEEN.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        all_ = {}
    st = all_.get(key) or {"n": n, "at": 0, "new": 0}  # 처음 본 것은 지난 일로 침
    if n != st["n"]:
        st = {"n": n, "at": path.stat().st_mtime, "new": n - st["n"] if n > st["n"] else n}
    all_[key] = st
    SEEN.parent.mkdir(exist_ok=True)
    SEEN.write_text(json.dumps(all_), encoding="utf-8")
    return st["new"] if time.time() - st["at"] < 86400 else 0


def _login_reason(today=None):
    """Instagram 대기의 흔한 까닭 한 줄(12/21): 최근 3일 안에 비서가 '로그인 화면'이라고 적은 막힘 파일이 있으면 그 말"""
    today = today or datetime.now(KST).date()
    for d in range(3):
        day = today - timedelta(days=d)
        f = ROOT / "market_ext" / f"blocked_instagram_{day.isoformat()}.json"
        try:
            j = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if j.get("blocked"):
            return f"Instagram 읽기 로그인이 풀려 있어요({day:%m/%d} 막힘 기록 · 사용자가 내장 브라우저에서 로그인해야 풀려요)"
    return ""


def _snapshot_lag(c, now):
    """넣은 영상 · 학습 기록이 화면 사본(snapshot_site/data/*.enc)에 20분 넘게 안 들어갔는지(12/21 사용자 '방금 학습시킨 영상이 목록에 안 떠요')"""
    newest = None
    try:
        r = c.execute("SELECT MAX(added_at) FROM video_seed WHERE status IN ('done','wait')").fetchone()[0]
        if r:
            newest = datetime.fromisoformat(r)
            if newest.tzinfo is None:
                newest = newest.replace(tzinfo=KST)
        r2 = c.execute("SELECT MAX(COALESCE(done_at, at)) FROM learn_log").fetchone()[0]
        if r2:
            t2 = datetime.strptime(r2[:16], "%Y-%m-%d %H:%M").replace(tzinfo=KST)
            newest = max(newest, t2) if newest else t2
    except Exception:
        return ""
    try:
        snap = max(p.stat().st_mtime for p in (ROOT / "account_tracker/snapshot_site/data").glob("*.enc"))
    except (OSError, ValueError):
        return ""
    if not newest or newest.timestamp() <= snap:
        return ""
    lag = (now - newest).total_seconds() / 60
    if lag >= 20:
        return f"방금 넣은 것({newest:%m/%d %H:%M})이 {int(lag)}분째 화면 사본에 안 들어감(사본 마지막 {datetime.fromtimestamp(snap, KST):%H:%M})"
    return ""


def problems(now=None):
    """쉬운 말 문제 목록(없으면 빈 목록)"""
    now = now or datetime.now(KST)
    out = []
    c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=45)
    try:
        cut = (now - timedelta(hours=3)).isoformat(timespec="seconds")
        n = c.execute("SELECT COUNT(*) FROM video_seed WHERE status='wait' AND added_at < ?", (cut,)).fetchone()[0]
        if n:
            out.append(f"넣은 영상 {n}개가 3시간 넘게 '분석 중'")
        done_not_closed, old = [], []
        rows = c.execute("SELECT at, platform, key, name, msg FROM learn_log WHERE state IN ('queued','running')").fetchall()
        for at, p, key, name, msg in rows:
            added = (at or "")[:10]
            got = None
            if p == "youtube":
                got = c.execute("SELECT 1 FROM channels WHERE lower(channel_id)=? AND status='ok' AND substr(updated_at,1,16) > ?",
                                (key, (at or "").replace(" ", "T"))).fetchone()
            elif p == "tiktok":
                got = c.execute("SELECT 1 FROM tt_accounts WHERE lower(handle)=? AND status='ok' AND substr(updated_at,1,16) > ?",
                                ("@" + (key or "").lstrip("@"), (at or "").replace(" ", "T"))).fetchone()
            if got:
                done_not_closed.append(name or key)
            elif added and not (p == "douyin" and "캡차" in (msg or "")):  # 도우인 캡차는 까닭이 적혀 있고 ㉗ 막힌 읽기가 따로 봐요(12/19)
                # 12/21 고침: 전에는 '날짜'끼리만 비교해서(36시간 · 날짜 단위) 12/19 10:52 에 넣은 것이 12/21 낮 12시에야 잡혔어요 → 시각 전체로 24시간
                try:
                    hrs = (now - datetime.strptime((at or "")[:16], "%Y-%m-%d %H:%M").replace(tzinfo=KST)).total_seconds() / 3600
                except ValueError:
                    hrs = 0
                if hrs >= 24:
                    old.append((name or key, p, int(hrs)))
        if done_not_closed:
            out.append(f"이미 모였는데 '대기'로 남은 채널 {len(done_not_closed)}곳({', '.join(done_not_closed[:3])}…)")
        if old:
            why = _login_reason()
            names = ", ".join(f"{n}({h // 24 if h >= 48 else h}{'일' if h >= 48 else '시간'})" for n, _p, h in old[:3])
            out.append(f"하루 넘게 '대기'인 채널 {len(old)}곳({names}…)" + (f" · 까닭 후보: {why}" if why else ""))
        # 12/21 추가: 자동 추가(suggest_trial.on)가 켜져 있는데 trial_log 가 3일 넘게 조용하면 — 12/8 에 수집 예약이 나뉘며 trial() 을 부르는 곳이 없어져
        # 13일 동안 안 돈 것을 사용자 지적 뒤에야 찾았어요(후보가 없는 날은 'seen' 이 남게 계정 추적이 고쳐 둠 · 그 전에는 add 가 없는 날 경고)
        try:
            if (ROOT / "account_tracker/suggest_trial.on").exists():
                last = c.execute("SELECT MAX(date) FROM trial_log").fetchone()[0]
                if not last or last < (now - timedelta(days=3)).strftime("%Y-%m-%d"):
                    out.append(f"자동 추가(7일 시험)가 켜져 있는데 마지막으로 돈 날이 {last or '없음'} — 3일 넘게 조용함")
        except sqlite3.Error:
            pass
        # 12/21 추가: 넣은 것이 화면(보기 사본)에 20분 넘게 안 들어갔는지 — 학습 직후 목록이 안 바뀐다는 사용자 지적(12/21)
        lag = _snapshot_lag(c, now)
        if lag:
            out.append(lag)
    finally:
        c.close()
    k = _recent("crash", ERR, "sqlite3.OperationalError: database is locked")
    if k:
        out.append(f"최근 24시간 안에 저장 실패(데이터베이스 잠김) {k}번")
    k = _recent("busy", OUT, "DB 잠김 → 503 busy")  # 계정 추적 📈 제안(12/18 · 0 이 목표)
    if k:
        out.append(f"최근 24시간 안에 '저장이 바빠요' 답 {k}번")
    try:  # 12/21: 현황 화면 '다시 하기' 로 남긴 비서 읽기 요청이 24시간 넘게 안 처리됨(rerun.py · 예약 작업 0-1 단계)
        reqs = json.loads((ROOT / "market_ext/rerun_requests.json").read_text(encoding="utf-8")).get("requests") or []
        old = [r for r in reqs if not r.get("done") and (now.replace(tzinfo=None) - datetime.fromisoformat(str(r.get("at"))[:19])).total_seconds() > 24 * 3600]
        if old:
            out.append("'다시 하기'로 요청한 읽기 " + " · ".join(str(r.get("label") or r.get("job")) for r in old[:4]) + " 가 24시간 넘게 처리 안 됨 — 비서 예약 작업 0-1 단계 확인")
    except (OSError, ValueError, TypeError):
        pass
    try:
        if QUEUE.stat().st_size and time.time() - QUEUE.stat().st_mtime > 3600:
            out.append("받아 둔 참고 영상이 1시간 넘게 목록에 안 들어감")
    except OSError:
        pass
    return out


def check(add, ideas, now):
    p = problems(now)
    add("warn" if p else "ok", "㉚ 학습 칸 멈춤", " · ".join(p) if p else "멈춘 것 없음")
    if p:
        ideas.append(("계정 추적", "학습 칸 멈춤", " · ".join(p)))


if __name__ == "__main__":
    print(problems() or "멈춘 것 없음")
