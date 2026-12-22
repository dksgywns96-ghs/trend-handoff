"""공통: .env 로딩, SQLite 연결, 스키마, 저장 규칙. 표준 라이브러리만 사용."""
import os
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
KST = ZoneInfo("Asia/Seoul")


def load_env(path=None):
    """간단한 .env 로더. 이미 설정된 환경변수는 덮어쓰지 않는다."""
    path = Path(path) if path else ROOT / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


load_env()


def db_path() -> Path:
    return Path(os.environ.get("TREND_DB") or ROOT / "data" / "trends.db")


def today_kst() -> str:
    return datetime.now(KST).strftime("%Y-%m-%d")


def now_iso() -> str:
    return datetime.now(KST).isoformat(timespec="seconds")


SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    date        TEXT NOT NULL,          -- 수집 기준일(KST)
    started_at  TEXT NOT NULL,
    finished_at TEXT,
    platform    TEXT NOT NULL,          -- youtube / tiktok
    status      TEXT NOT NULL,          -- running / success / partial / failed
    error       TEXT                    -- 실패한 작업 요약(키·토큰 제외)
);
CREATE TABLE IF NOT EXISTS items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id      INTEGER NOT NULL REFERENCES runs(id),
    date        TEXT NOT NULL,
    platform    TEXT NOT NULL,
    kind        TEXT NOT NULL,          -- keyword / sound / video
    region      TEXT NOT NULL,          -- 국가 코드
    rank        INTEGER NOT NULL,
    external_id TEXT NOT NULL,
    title       TEXT,
    url         TEXT,
    extra       TEXT,                   -- 부가정보 JSON
    -- 같은 날 중복 수집 방지: 플랫폼+종류+국가+날짜+순위는 1건
    UNIQUE (platform, kind, region, date, rank)
);
CREATE INDEX IF NOT EXISTS idx_items_lookup ON items (platform, kind, date);
"""


def connect(readonly=False) -> sqlite3.Connection:
    p = db_path()
    if readonly:
        conn = sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=10)
    else:
        p.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(p, timeout=30)
        # DB 파일 하나만 git에 커밋하므로 WAL(별도 -wal 파일) 대신 기본 모드
        conn.execute("PRAGMA journal_mode=DELETE")
        conn.executescript(SCHEMA)
    conn.row_factory = sqlite3.Row
    return conn


def save_items(conn, run_id, date, platform, kind, region, rows):
    """같은 (플랫폼, 종류, 국가, 날짜)를 새 결과로 교체한다.

    rows가 비어 있으면 호출하지 않는다(기존 데이터를 지우지 않기 위해).
    삭제와 삽입은 한 트랜잭션이라 중간에 실패하면 기존 데이터가 그대로 남는다.
    """
    import json

    with conn:
        conn.execute(
            "DELETE FROM items WHERE platform=? AND kind=? AND region=? AND date=?",
            (platform, kind, region, date),
        )
        conn.executemany(
            "INSERT INTO items (run_id,date,platform,kind,region,rank,external_id,title,url,extra)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            [
                (
                    run_id, date, platform, kind, region, r["rank"], str(r["external_id"]),
                    r.get("title"), r.get("url"),
                    json.dumps(r.get("extra") or {}, ensure_ascii=False),
                )
                for r in rows
            ],
        )
