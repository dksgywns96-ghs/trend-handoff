"""㉝ 자동 작업 밀림(잠자기 뒤 따라잡기) · ㉞ 주간 브리프 빠진 칸 점검 (총괄 · 2026-12-22 · 사용자 지시 · 읽기만 · 비용 0)
㉝: catchup_status.jobs() 로 작업마다 '가장 최근 예정 시각'을 마지막 성공과 견줘요. 90분 넘게 밀렸거나 같은 시각에 실패가 3번이면 warn.
   (맥이 막 깨어난 직후 20분은 따라잡는 중이라 봐줘요.)
㉞: weekly_brief/latest.json 의 errors(빠진 칸)가 있으면 warn · 이번 주(월요일) 브리프가 없으면 warn."""
import datetime as dt, json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def check(add, ideas, now):
    # ㉝
    try:
        import catchup as C, catchup_status as S
        rows = []
        n = dt.datetime.now()
        for name, (slots, wd) in S.jobs().items():
            sl = [tuple(int(x) for x in s.split(":")) for s in slots.split(",")]
            slot = C.latest_slot(n, sl, int(wd) if wd is not None else None)
            try:
                st = json.loads((C.STATE / f"{name}.json").read_text())
                last = dt.datetime.fromisoformat(st["last_ok"])
                tries = max((st.get("tries") or {"": 0}).values())
            except Exception:
                continue
            if slot and last < slot:
                rows.append((name, int((n - slot).total_seconds() / 60), tries))
        bad = [r for r in rows if r[1] > 90 or r[2] >= 3]
        if C.wake_age() < 1200:
            bad = []
        if bad:
            add("warn", "㉝ 자동 작업 밀림", " · ".join(f"{a} {m}분 밀림" + (f"(실패 {t}번)" if t else "") for a, m, t in bad[:6]))
        else:
            add("ok", "㉝ 자동 작업 밀림", "밀린 작업 없음" + (f"(막 깨어나 따라잡는 중 {len(rows)}개)" if rows else ""))
    except Exception as e:
        add("warn", "㉝ 자동 작업 밀림", f"점검 실행 실패({type(e).__name__})")
    # ㉞
    try:
        d = json.loads((ROOT / "weekly_brief/latest.json").read_text(encoding="utf-8"))
        monday = (dt.date.today() - dt.timedelta(days=dt.date.today().weekday())).isoformat()
        errs = d.get("errors") or []
        if d.get("week") != monday and dt.datetime.now().hour >= 12:
            add("warn", "㉞ 주간 브리프", f"이번 주({monday}) 브리프가 아직 없어요(마지막 {d.get('week')})")
        elif errs:
            add("warn", "㉞ 주간 브리프", f"{d.get('week')} 주 빠진 칸 {len(errs)}개: " + " · ".join(str(e)[:50] for e in errs[:3]))
            ideas.append("주간 브리프 빠진 칸 다시 채우기(키워드 세션 · 재시도 장치)")
        else:
            add("ok", "㉞ 주간 브리프", f"{d.get('week')} 주 · 모든 칸 있음")
    except Exception as e:
        add("warn", "㉞ 주간 브리프", f"점검 실행 실패({type(e).__name__})")
