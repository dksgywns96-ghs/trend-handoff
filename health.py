"""워크플로 마지막 점검. 문제가 있으면 exit 1 → job 실패 → GitHub가 이메일로 알림.

수집이 실패해도 기존 데이터와 사이트는 그대로 두고(앞 단계에서 이미 커밋·배포),
실패 사실만 숨기지 않고 알리기 위한 단계.

검사 항목
1. 오늘(KST) 각 플랫폼의 마지막 수집 상태가 success가 아니면 실패
   (failed / partial / skipped / running). YouTube는 오늘 수집 기록이 없어도 실패.
2. 최신 데이터 날짜가 너무 오래됨: YouTube 2일 초과, TikTok 15일 초과(격주 수집이므로).

    python3 health.py
    python3 health.py --simulate-failure   # 알림 동작 확인용(항상 실패)
"""
import argparse
import sys
from datetime import date

import db

MAX_AGE_DAYS = {"youtube": 2, "tiktok": 15}  # TikTok은 격주 수집


def check(conn, today: str):
    problems = []
    for p in ("youtube", "tiktok"):
        last = conn.execute(
            "SELECT status, error FROM runs WHERE platform=? AND date=? ORDER BY id DESC LIMIT 1", (p, today)
        ).fetchone()
        if last is None:
            if p == "youtube":
                problems.append(f"{p}: 오늘 수집 기록이 없음")
        elif last["status"] != "success":
            first_err = (last["error"] or "").splitlines()[:3]
            problems.append(f"{p}: 오늘 수집 {last['status']} - " + " / ".join(first_err))

        latest = conn.execute("SELECT MAX(date) FROM items WHERE platform=?", (p,)).fetchone()[0]
        if latest is None:
            problems.append(f"{p}: 데이터가 하나도 없음")
        else:
            age = (date.fromisoformat(today) - date.fromisoformat(latest)).days
            if age > MAX_AGE_DAYS[p]:
                problems.append(f"{p}: 최신 데이터가 {age}일 전({latest}), 기준 {MAX_AGE_DAYS[p]}일")
    return problems


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--simulate-failure", action="store_true")
    args = ap.parse_args()
    conn = db.connect(readonly=True)
    problems = check(conn, db.today_kst())
    conn.close()
    if args.simulate_failure:
        problems.append("알림 동작 확인용 모의 실패(--simulate-failure)")
    if problems:
        for msg in problems:
            print(f"::error::{msg}")  # GitHub Actions 요약에 빨간 오류로 표시
        sys.exit(1)
    print("점검 통과: 오늘 수집 정상, 데이터 최신")


if __name__ == "__main__":
    main()
