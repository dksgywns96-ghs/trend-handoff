"""바깥 순위 Instagram 위 30줄 '직접 읽은 값'(12/15 총괄 승인 · 비용 0 · Graph 공식 API)

- 무엇: 대시보드 `_ig_outside` 와 같은 기준(최신 vosscore · buzzlytics IG 주간 위 20 합집합 · 같은 영상은 큰 값 · 조회수 큰 순 30)의
  릴스를 그 계정의 공개 프로페셔널 계정 조회(business_discovery · 최근 50개)로 읽어 지금 조회수 · 좋아요 · 댓글을 맞춤(shortcode).
- 호출: 계정당 1회 · 하루 1번 · 최대 IG_RR_MAX(30)회 · 그 칸의 다른 읽기와 합쳐 시간당 60 넘지 않게(collect.ig_step 이 남은 몫을 줌)
  · 사용률 80%↑ · 한도(4 · 17 · 32 · 613) · Meta 막힘이면 그날 멈춤 · 개인 · 비공개 · 없는 계정은 건너뜀(notpro).
- 언제: 12/16(살살 모드 끝난 뒤)부터 IG 12:50 칸(12~15시)에서 · 쉬는 중(ig_pause.on) · 살살 모드면 안 돎.
- 결과: 루트 `market_ext/ig_reread_날짜.json` → 키워드 업로더가 `data/market/` 로 → 대시보드 IG 줄 dr(직접)
  형식은 `자료형식_data_market.md` 의 ig_reread 줄. 같은 날 다시 돌려도 앞서 읽은 값은 덮어쓰지 않음.
"""
import json
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import instagram

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
MARKET = ROOT / "data" / "market"
OUTDIR = ROOT / "market_ext"
KST = timezone(timedelta(hours=9))
IG_RR_FROM = "2026-12-16"
IG_RR_MAX = 30       # 하루 호출 합계 상한(12/15 승인 그대로 · 여러 회차에 나눠 써도 합은 30)
TOP_EACH, TOP_N = 50, 50   # 12/17 총괄(검사 직원 제안 2): 대시보드 IG '지금 뜨는 것'과 같은 줄(사이트마다 위 50 합집합 · 조회수 큰 순 50 · build.py NOW_N · MONTH_N)
OLD_FIRST_AT = 0.7   # 직접값이 이만큼 넘으면 '오래된 직접값 먼저'(12/17 총괄 승인)
CARRY_H = 48         # 앞 이틀 안에 직접 읽은 값은 다시 읽지 않고 가져와 씀(읽은 시각 read_at 그대로 · 이미 읽은 줄 반복 줄이기)
CODE_RE = re.compile(r"instagram\.com/(?:[A-Za-z0-9._]+/)?(?:reels?|p|tv)/([A-Za-z0-9_-]{5,40})")
HOURS = (12, 24)  # 12:50 칸부터 그날 끝까지(12/17 · 회차 몫이 남는 칸에서 이어 읽기 · 하루 합 IG_RR_MAX)


def now():
    return datetime.now(KST)


def targets():
    """[(shortcode, url, account, {출처: {rank, views, file}})] · 조회수 큰 순 TOP_N"""
    U = {}
    for src in ("vosscore", "buzzlytics"):
        fs = sorted(MARKET.glob(f"{src}_instagram_weekly_*.json"))
        if not fs:
            continue
        try:
            items = json.loads(fs[-1].read_text(encoding="utf-8")).get("items") or []
        except (OSError, ValueError):
            continue
        for x in items[:TOP_EACH]:
            if not isinstance(x, dict) or not isinstance(x.get("views"), (int, float)):
                continue
            m = CODE_RE.search(str(x.get("url") or ""))
            code = str(x.get("id") or (m.group(1) if m else ""))
            acc = str(x.get("account") or "").lstrip("@").lower()
            if not re.fullmatch(r"[A-Za-z0-9_-]{5,40}", code) or not instagram.NAME_RE.fullmatch(acc):
                continue
            listed = {"rank": x.get("rank"), "views": x["views"], "file": fs[-1].name}
            if code not in U:
                U[code] = [x["views"], f"https://www.instagram.com/reel/{code}/", acc, {}]
            U[code][0] = max(U[code][0], x["views"])
            U[code][3][src] = listed
    top = sorted(U.items(), key=lambda kv: -kv[1][0])[:TOP_N]
    return [(c, v[1], v[2], v[3]) for c, v in top]


def _carried(day):
    """앞 이틀(CARRY_H) 안 파일 + 오늘 파일에서 직접 읽은 값 {code: 줄} · 오늘 쓴 호출 수"""
    got, calls_today = {}, 0
    cut = (now() - timedelta(hours=CARRY_H)).isoformat(timespec="minutes")
    for f in sorted(OUTDIR.glob("ig_reread_????-??-??.json"))[-4:]:
        if f.is_symlink():
            continue
        try:
            j = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if f.name == f"ig_reread_{day}.json":
            calls_today = int(j.get("calls_day") or j.get("calls") or 0)
        for k, v in (j.get("items") or {}).items():
            if isinstance(v, dict) and isinstance(v.get("views"), int) and str(v.get("read_at") or "") >= cut:
                if k not in got or str(v.get("read_at")) > str(got[k].get("read_at")):
                    got[k] = v
    return got, calls_today


def run(log=print, budget=IG_RR_MAX, force=False, fetch=None):
    """하루 여러 번 불러도 됨(호출 합 IG_RR_MAX) · 직접값 없는 위쪽 줄부터 → {"file", "n", "rows", "calls", "stop"} | None"""
    fetch = fetch or instagram.fetch
    t = now()
    day = t.strftime("%Y-%m-%d")
    out_f = OUTDIR / f"ig_reread_{day}.json"
    if not force:
        if day < IG_RR_FROM or not (HOURS[0] <= t.hour < HOURS[1]):
            return None
        if instagram.paused() or instagram.gentle() or instagram.RUN_OUT:
            return None
    tg = targets()
    have, used_today = _carried(day)
    budget = max(0, min(IG_RR_MAX - used_today, budget))
    todo = [x for x in tg if x[0] not in have]
    cov = (len(tg) - len(todo)) / len(tg) if tg else 0
    stale = cov >= OLD_FIRST_AT  # 12/17 총괄 승인: 직접값이 70% 넘으면 오늘 안 읽은 오래된 직접값도 다시(하루 30회 그대로)
    if not tg or not budget or not (todo or stale):
        return None
    by_acc, pos = {}, {}
    for i, (code, url, acc, listed) in enumerate(tg):
        by_acc.setdefault(acc, []).append((code, url, listed))
        pos.setdefault(acc, i)
    # 직접값 없는 줄이 있는 계정만 · 화면 위쪽(조회수 큰 순) 계정부터 · 한 번 부르면 그 계정 줄은 다 맞춤
    order = sorted((a for a, rows in by_acc.items() if any(c not in have for c, _u, _l in rows)), key=lambda a: pos[a])
    if stale:  # 직접값 없는 줄 다 읽은 뒤 → 읽은 지 오래된 계정부터(오늘 읽은 것은 빼기)
        def _old(a):
            return min(str(have[c].get("read_at") or "") for c, _u, _l in by_acc[a] if c in have)
        order += sorted((a for a in by_acc if a not in order and _old(a)[:10] != day), key=_old)
    items, calls, stop = {}, 0, None
    for code, url, acc, listed in tg:
        if code in have:
            items[code] = dict(have[code], listed=listed, carried=have[code].get("read_at", "")[:10] != day or None)
    for acc in order:
        rows = by_acc[acc]
        at = now().isoformat(timespec="minutes")
        if stop or calls >= budget:
            for code, url, listed in rows:
                if code not in items:
                    items[code] = {"url": url, "account": acc, "views": None, "read_at": at, "listed": listed,
                                   "error": "오늘 몫 끝" if not stop else "멈춤: " + stop[:60]}
            continue
        if calls:
            time.sleep(instagram.PAUSE)
        calls += 1
        try:
            b, usage = fetch(acc, instagram.IG_WIDE_N)
        except instagram.BudgetOut:  # 이번 회차 몫(수집 늘리기 시험)을 다 씀 → 보내지 않았으니 세지 않고 다음 회차에
            calls -= 1
            stop = "이번 회차 몫 끝 · 다음 회차에"
            for code, url, listed in rows:
                items.setdefault(code, {"url": url, "account": acc, "views": None, "read_at": at, "listed": listed, "error": stop})
            continue
        except instagram.NotPro:
            for code, url, listed in rows:
                items[code] = {"url": url, "account": acc, "views": None, "read_at": at, "listed": listed, "error": "개인 · 비공개 · 없는 계정(건너뜀)"}
            continue
        except Exception as e:  # noqa: BLE001
            msg = instagram.scrub(str(e))[:120]
            for code, url, listed in rows:
                items[code] = {"url": url, "account": acc, "views": None, "read_at": at, "listed": listed, "error": msg}
            if any(w in msg for w in ("한도", "막", "blocked", "만료", "연결", "끊김")):
                stop = msg  # 한도 · 막힘 · 열쇠 · 인터넷 → 그날 멈춤(기존 수집을 밀어내지 않기)
                log(f"  ⚠ IG 바깥 다시 읽기 멈춤: {msg[:60]}")
            continue
        media = {}
        for m in ((b.get("media") or {}).get("data") or []):
            mm = CODE_RE.search(str(m.get("permalink") or ""))
            if mm:
                media[mm.group(1)] = m
        for code, url, listed in rows:
            m = media.get(code)
            if not m:
                if code not in items:
                    items[code] = {"url": url, "account": acc, "views": None, "read_at": at, "listed": listed, "error": f"최근 {instagram.IG_WIDE_N}개 밖"}
                continue
            iv = lambda k: m.get(k) if isinstance(m.get(k), int) else None  # noqa: E731
            items[code] = {"url": url, "account": acc, "views": iv("view_count"), "likes": iv("like_count"), "comments": iv("comments_count"),
                           "published": m.get("timestamp"), "read_at": at, "listed": listed}
        if usage >= instagram.USAGE_STOP:
            stop = f"Meta 사용률 {usage}%"
            log(f"  ⚠ IG 바깥 다시 읽기: 사용률 {usage}% → 나머지는 다음에")
    try:  # 같은 날 다시 돌려도 앞서 읽은 값은 남김
        old = json.loads(out_f.read_text(encoding="utf-8")).get("items") or {} if out_f.exists() else {}
        for k, v in old.items():
            if isinstance(v, dict) and v.get("views") is not None and (items.get(k) or {}).get("views") is None:
                items[k] = v
    except (OSError, ValueError, AttributeError):
        pass
    OUTDIR.mkdir(exist_ok=True)
    res = {"read_at": now().isoformat(timespec="minutes"), "source": "Instagram Graph API business_discovery(계정 추적 맥 · 공개 프로페셔널 계정만)",
           "rule": "vosscore · buzzlytics IG 주간 최신 파일 위 50 합집합 · 조회수 큰 순 50(대시보드와 같은 줄) · 직접값 없는 위쪽 줄의 계정부터 · 계정당 1회(최근 50개에서 shortcode 맞춤) · 앞 48시간 안 직접값은 가져와 씀(carried) · 하루 호출 합 30 · 한도 · 막힘이면 멈춤",
           "calls": calls, "calls_day": used_today + calls, "stop": stop, "items": items}
    tmp = out_f.with_suffix(".tmp")
    tmp.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(out_f)
    ok = sum(1 for v in items.values() if v.get("views") is not None)
    log(f"  · IG 바깥 위 {TOP_N} 다시 읽기: 직접값 {ok}/{len(tg)}줄(새로 {ok - sum(1 for k in have if k in items)}) · 호출 {calls}(오늘 {used_today + calls}/{IG_RR_MAX})" + (f" · 멈춤({stop[:40]})" if stop else "") + f" → {out_f.name}")
    return {"file": out_f.name, "n": ok, "rows": len(tg), "calls": calls, "stop": stop}


if __name__ == "__main__":
    import sys
    print(json.dumps([(c, a) for c, _u, a, _l in targets()], ensure_ascii=False) if "--targets" in sys.argv else "사용: --targets(호출 0)")
