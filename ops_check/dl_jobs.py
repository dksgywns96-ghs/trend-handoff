"""다운로더 받기 결과(youtube_downloader/jobs.jsonl · 시각 · 플랫폼 · 성공 여부 · 까닭 분류만) 최근 24시간 실패 보기. 읽기만 · 비용 0.
실패 3번 이상이면서 셋 중 하나 넘게 실패하면 주의로 올려요(한두 번 실패는 비공개 · 지운 영상일 수 있음)."""
import json
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

LOG = Path(__file__).resolve().parent.parent / "youtube_downloader/jobs.jsonl"
KST = timezone(timedelta(hours=9))


def rows(now):
    out = []
    try:
        text = LOG.read_text(encoding="utf-8")
    except OSError:
        return out
    for line in text.splitlines():
        try:
            r = json.loads(line)
            t = datetime.fromisoformat(r["t"])
        except (ValueError, KeyError, TypeError):
            continue
        t = t if t.tzinfo else t.replace(tzinfo=KST)
        if now - t < timedelta(hours=24):
            out.append(r)
    return out


def check_gate(add, ideas):
    """유튜브 문지기(yt_gate.py · 12/21) 상태: 쉬는 중이면 주의 · 24시간 막힘 3번 이상이면 요청 줄이기 일감."""
    try:
        import yt_gate
        st = yt_gate.status()
    except Exception as e:  # noqa: BLE001
        add("warn", "㉛ 유튜브 문지기", f"상태를 못 읽음({type(e).__name__})")
        return
    text = f"최근 1시간 {st['calls_1h']}번 · 24시간 막힘 {st['blocks_24h']}번"
    if st["cooldown"]:
        add("warn", "㉛ 유튜브 문지기", f"쉬는 중 · 약 {st['minutes_left']}분 남음(단계 {st['level']}) · {text}")
    elif st["blocks_24h"] >= 3:
        add("warn", "㉛ 유튜브 문지기", text + " — 간격 · 예산을 더 보수적으로")
        ideas.append(("영상 다운로더", "유튜브 접속 의심이 하루 3번 이상", text + " · ops_check/yt_gate.py 의 PACE · MAX_10MIN 을 낮추기 · 계정 추적 유튜브 호출 양 확인"))
    else:
        add("ok", "㉛ 유튜브 문지기", text)


def check(add, ideas, now):
    now = now if now.tzinfo else now.replace(tzinfo=KST)
    check_gate(add, ideas)
    r = rows(now)
    bad = [x for x in r if not x.get("ok")]
    if not r:
        add("ok", "㉛ 다운로더 받기", "최근 24시간 받기 기록 없음")
        return
    why = " · ".join(f"{p} {w} {n}" for (p, w), n in Counter((x.get("plat"), x.get("why")) for x in bad).most_common(3))
    text = f"최근 24시간 {len(r)}번 중 실패 {len(bad)}번" + (f" ({why})" if bad else "")
    warn = len(bad) >= 3 and len(bad) * 3 > len(r)
    add("warn" if warn else "ok", "㉛ 다운로더 받기", text)
    if warn:
        ideas.append(("영상 다운로더", "받기 실패가 많음", text))
