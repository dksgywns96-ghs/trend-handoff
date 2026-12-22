"""뜨는 속도 — 사이트 공통 계산(루트 design_공통기준.md '## 뜨는 속도' · 2026-12-07 · 사용자 지시 · 총괄 정함)

- 하루 증가 = (가장 최근 값 − 바로 전 기록 값) ÷ 두 기록 사이 날 수 · 두 기록이 20시간 이상 떨어져 있을 때만(아니면 None → 화면 "—")
- 시간당 조회수 = 누적 ÷ 올린 뒤 지난 시간(최소 1시간)
- 정렬 '빨리 크는 순' = 하루 증가 큰 순 · 하루 증가가 없으면 시간당 × 24 로 대신(그 줄은 '(추정)')
- 값은 조회수 · 조회수가 없으면(Instagram 사진 등) 좋아요 + 댓글(부르는 쪽이 값을 골라 넘김)
"""
from datetime import datetime, timezone

MIN_HOURS = 20


def _dt(s):
    if not s:
        return None
    s = s.replace("Z", "+00:00").replace("+0000", "+00:00")
    if len(s) == 10:  # 날짜만 있으면 그날 정오(한국)
        s += "T12:00:00+09:00"
    try:
        d = datetime.fromisoformat(s)
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def calc(snaps, total, published, now=None):
    """snaps: [(at_iso, 값)] 오래된 순 · total: 지금 누적 · published: 올린 시각 → (하루 증가 | None, 시간당 | None)"""
    now = now or datetime.now(timezone.utc)
    pts = [(_dt(a), v) for a, v in snaps if v is not None and _dt(a)]
    pts.sort(key=lambda x: x[0])
    per_day = None
    if len(pts) >= 2:
        (t0, v0), (t1, v1) = pts[-2], pts[-1]
        h = (t1 - t0).total_seconds() / 3600
        if h >= MIN_HOURS:
            per_day = round((v1 - v0) / (h / 24))
    per_hour = None
    p = _dt(published)
    if total is not None and p:
        per_hour = round(total / max(1.0, (now - p).total_seconds() / 3600), 1)
    return per_day, per_hour


def sort_key(per_day, per_hour):
    """빨리 크는 순 비교값(큰 게 앞) · (값, 추정인지)"""
    if per_day is not None:
        return per_day, False
    if per_hour is not None:
        return per_hour * 24, True
    return float("-inf"), True


def value_at(snaps, when):
    """읽은 시각 맞추기(12/8 · 총괄 승인): snaps [(at_iso, 값)] 와 다른 출처가 읽은 시각 when → 그 시각의 우리 값(추정) | None
    - 두 기록 사이면 직선으로 이음 · 마지막 기록 뒤면 마지막 두 기록의 속도로 늘림(최대 48시간까지) · 첫 기록 앞이면 None"""
    w = _dt(when) if isinstance(when, str) else when
    pts = sorted(((_dt(a), v) for a, v in snaps if v is not None and _dt(a)), key=lambda x: x[0])
    if not w or not pts:
        return None
    if w < pts[0][0]:
        return None
    for (t0, v0), (t1, v1) in zip(pts, pts[1:]):
        if t0 <= w <= t1:
            span = (t1 - t0).total_seconds()
            return round(v0 + (v1 - v0) * ((w - t0).total_seconds() / span)) if span > 0 else v1
    tl, vl = pts[-1]
    gap = (w - tl).total_seconds() / 3600
    if gap > 48:
        return None
    if gap <= 0.5 or len(pts) < 2:
        return vl if gap <= 0.5 else None
    (t0, v0) = pts[-2]
    h = (tl - t0).total_seconds() / 3600
    return round(vl + max(0, vl - v0) / h * gap) if h > 0 else vl
