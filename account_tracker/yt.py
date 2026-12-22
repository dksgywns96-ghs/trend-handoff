"""YouTube Data API 호출 + 할당량 기록 · 상한.

- 키: 루트 .env 의 YOUTUBE_API_KEY (대시보드 · 키워드 설명 · 댓글 분석과 같은 키 · 하루 10,000 · 태평양시 자정 초기화)
- channels.list · playlistItems.list · videos.list = 1단위
- search.list = 100단위 → 하루(태평양시) SEARCH_DAILY_MAX 회로 막아 둠. 늘리려면 총괄 세션에 먼저 알려요.
- 키 값은 오류 · 로그에 나오지 않게 scrub() 로 지워요.
"""
import json
import os
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
ENV = ROOT / ".env"
LOG = HERE / "logs" / "quota.log"
UNITS = {"channels": 1, "playlistItems": 1, "videos": 1, "search": 100, "channelSections": 1}  # channelSections = 추천 후보 '추천 채널 칸'(suggest.py · 12/8)
SEARCH_DAILY_MAX = 5  # 하루 최대 5회 = 500단위 (총괄 세션과 정한 상한)


def _key():
    v = os.environ.get("YOUTUBE_API_KEY")
    if v:
        return v
    if ENV.exists():
        for ln in ENV.read_text(encoding="utf-8").splitlines():
            if ln.strip().startswith("YOUTUBE_API_KEY="):
                v = ln.split("=", 1)[1].strip().strip('"').strip("'")
                os.environ["YOUTUBE_API_KEY"] = v
                return v
    raise RuntimeError("YOUTUBE_API_KEY 가 루트 .env 에 없어요.")


EXTRA = set()  # 다른 열쇠 값(Instagram IG_* 등 · instagram._env() 가 넣음)도 같이 지움


def scrub(text):
    t = str(text)
    for v in [os.environ.get("YOUTUBE_API_KEY"), *EXTRA]:
        if v:
            t = t.replace(v, "***")
    return t


def pt_date():
    """할당량 날짜(태평양시). 겨울 기준 UTC-8 로 계산(여름엔 1시간 일찍 넘어가도 상한은 더 보수적)."""
    return (datetime.now(timezone.utc) - timedelta(hours=8)).strftime("%Y-%m-%d")


class QuotaExceeded(Exception):
    pass


class YT:
    def __init__(self, conn: sqlite3.Connection, bucket=None):
        self.conn = conn
        self.bucket = bucket  # "auto" = 자동 추천 몫(quota 표에 'auto:videos' 처럼 따로 셈 · discover.AUTO_DAILY_UNITS 상한)
        conn.execute("""CREATE TABLE IF NOT EXISTS quota (
            pt_date TEXT, method TEXT, calls INTEGER DEFAULT 0, units INTEGER DEFAULT 0,
            PRIMARY KEY (pt_date, method))""")
        self.run_units = {}

    def used(self, method=None, day=None):
        day = day or pt_date()
        q = "SELECT COALESCE(SUM(calls),0), COALESCE(SUM(units),0) FROM quota WHERE pt_date=?"
        args = [day]
        if method:
            q += " AND method=?"
            args.append(method)
        return self.conn.execute(q, args).fetchone()

    def search_left(self):
        return max(0, SEARCH_DAILY_MAX - self.used("search")[0])

    def _count(self, method):
        u = UNITS[method]
        name = f"{self.bucket}:{method}" if self.bucket else method
        self.conn.execute("""INSERT INTO quota (pt_date, method, calls, units) VALUES (?,?,1,?)
            ON CONFLICT(pt_date, method) DO UPDATE SET calls=calls+1, units=units+?""", (pt_date(), name, u, u))
        self.conn.commit()
        self.run_units[method] = self.run_units.get(method, 0) + u

    def get(self, method, params):
        if method == "search" and self.bucket:
            raise QuotaExceeded("자동 추천은 search.list 를 쓰지 않아요.")
        if method == "search" and self.search_left() <= 0:
            raise QuotaExceeded(f"search.list 는 하루 {SEARCH_DAILY_MAX}회까지만 써요(오늘 다 씀).")
        url = f"https://www.googleapis.com/youtube/v3/{method}?" + urllib.parse.urlencode({**params, "key": _key()})
        self._count(method)  # 실패한 호출도 할당량을 쓰므로 먼저 센다
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")[:300]
            raise RuntimeError(scrub(f"YouTube {method} HTTP {e.code}: {body}")) from None
        except urllib.error.URLError as e:
            raise RuntimeError(scrub(f"YouTube {method} 연결 실패: {e.reason}")) from None

    def write_log(self, note=""):
        LOG.parent.mkdir(exist_ok=True)
        calls, units = self.used()
        s_calls = self.used("search")[0]
        run = sum(self.run_units.values())
        detail = ", ".join(f"{k} {v}" for k, v in sorted(self.run_units.items())) or "없음"
        line = (f"{datetime.now().strftime('%Y-%m-%d %H:%M')} KST · 이번 실행 {run}단위({detail}) · "
                f"오늘(태평양시 {pt_date()}) 누적 {units}단위 · search.list {s_calls}/{SEARCH_DAILY_MAX}회 {note}\n")
        with LOG.open("a", encoding="utf-8") as f:
            f.write(line)
        return line.strip()
