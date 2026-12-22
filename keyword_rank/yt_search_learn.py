#!/usr/bin/env python3
"""놓친 YouTube 영상에서 검색어 · 나라 배우기(총괄 지시 · 사용자 지시 2026-12-16).

읽기: ../market_ext/double_check_missed.json (총괄 더블 체크 · 하루 2번). 쓰기: history/yt_search_learn.json 만. 네트워크 · API 0.
'오늘' 표본(youtube_monthly/today_youtube.py · 월별 세션)이 부른다. 검색 횟수는 늘리지 않고 q 와 나라만 바꿔 준다.

  import yt_search_learn as L
  searches = L.apply(SEARCHES)          # 같은 개수 · 같은 모양 [(이름, 나라, extra)]
  L.record(searches, by_search, items)  # 회차 끝: by_search = {이름: [영상 id]} · items = 시간당 순 [{id, title}]
  python3 yt_search_learn.py            # 지금 고를 말 · 나라 보기(쓰지 않음)
"""
import json
import re
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
MISSED = HERE.parent / "market_ext" / "double_check_missed.json"
STATE = HERE / "history" / "yt_search_learn.json"
PER_Q = 3         # 검색어 한 줄에 새로 끼우는 말 수
MIN_VIDS = 2      # 서로 다른 놓친 영상 2개 이상에서 나온 말만
REST_RUNS = 6     # 이만큼 써 봤는데 그 말로만 잡힌 위 100 영상이 0 이면 7일 쉼
CC = {"kr": "KR", "jp": "JP", "us": "US", "gb": "GB", "br": "BR"}
STOP = set("""shorts short viral fyp video videos youtube trending trend subscribe the and for you your with this that from
how what why when who was are not but can will his her they them have has had get got out all new one just like
ytshorts youtubeshorts shortsfeed viralshorts viralvideo funny part best most ever día para con que los las
쇼츠 영상 이유 진짜 ショート shortsvideo
real even back time make made into over more than only then there here some very much many really want need know
look good life day days first last little watch people thing things about after before never always still again
down off now too also been being did does doing going come came take took see saw its our their she him""".split())
HOLD = {"한국·일본·쇼츠·검색어": "2026-12-22"}  # 월별이 효과를 시험 중인 갈래 · 이 날까지는 말을 더하지 않음(두 변화가 섞이지 않게)


def _load(p, d):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return d


def _words(title):
    out = set()
    for w in re.findall(r"[^\W_]+", str(title or "").lower()):
        if w.isdigit() or w in STOP:
            continue
        cjk = re.search(r"[぀-ヿ一-鿿가-힯]", w)
        if (cjk and 2 <= len(w) <= 10) or (not cjk and 4 <= len(w) <= 20):
            out.add(w)
    return out


def _ea(w):
    return bool(re.search(r"[぀-ヿ一-鿿가-힯]", w))


def _is_ad(it):
    """광고 추정 영상은 검색어 근거에서 뺌(12/16 사용자 지시)."""
    try:
        import ad_filter
        return it.get("ad_suspect") is True or ad_filter.is_ad(it.get("url") or f"https://youtu.be/{it.get('id')}")
    except Exception:  # noqa: BLE001
        return False


def plan(now=None):
    now = now or datetime.now()
    cut = (now - timedelta(days=14)).strftime("%Y-%m-%d")
    st = _load(STATE, {})
    rest = {w for w, r in (st.get("terms") or {}).items()
            if r.get("runs", 0) >= REST_RUNS and not r.get("only", 0)
            and str(r.get("last", "")) >= (now - timedelta(days=7)).strftime("%Y-%m-%d")}
    terms, cc = Counter(), Counter()
    for it in (_load(MISSED, {}).get("items") or {}).values():
        if it.get("platform") != "youtube" or str(it.get("last_seen") or "9") < cut or _is_ad(it):
            continue
        terms.update(_words(it.get("title")) - rest)
        for c in {s.rsplit("_", 1)[-1] for s in it.get("sources") or []} & set(CC):
            cc[CC[c]] += 1
    ok = [w for w, n in terms.most_common() if n >= MIN_VIDS]
    # 나라: 놓친 수에 비례해 시간대별로 돌림(많이 놓친 나라가 더 자주)
    ring = [c for c, n in cc.most_common() for _ in range(max(1, round(8 * n / max(1, sum(cc.values())))))]
    slot = now.toordinal() * 4 + now.hour // 6
    return {"latin": [w for w in ok if not _ea(w)][:12], "kr_jp": [w for w in ok if _ea(w)][:12],
            "missed_by_country": dict(cc.most_common()), "region": ring[slot % len(ring)] if ring else None,
            "slot": slot, "resting": sorted(rest)}


def apply(searches, now=None):
    """검색 개수는 그대로. q 가 있는 갈래는 앞 말 + 배운 말 PER_Q 개, '조회수' 갈래(q 없음) 첫 번째는 나라만 바꿈. 자료가 없으면 원래대로."""
    try:
        p = plan(now)
        out, used, moved, li = [], set(), False, 0
        for name, region, extra in searches:
            e = dict(extra)
            if e.get("q") and HOLD.get(name, "") > (now or datetime.now()).strftime("%Y-%m-%d"):
                pass
            elif e.get("q"):
                base = e["q"].split("|")
                ea = sum(map(_ea, base)) > len(base) / 2
                pool = [w for w in p["kr_jp" if ea else "latin"] if w not in used and w not in base]
                if pool:
                    k = (p["slot"] + li) % len(pool)
                    new = (pool[k:] + pool[:k])[:PER_Q]
                    used.update(new)
                    e["q"] = "|".join(base + new)
                li += 1
            elif p["region"] and not moved and region != "ALL":
                region, moved = p["region"], True
                name = f"{region}·쇼츠·조회수"
            out.append((name, region, e))
        return out
    except Exception:  # noqa: BLE001 — 배우기가 실패해도 수집은 원래 검색으로
        return list(searches)


def record(searches, by_search, items):
    """말마다 runs(써 본 회차) · only(그 검색으로만 잡힌 위 100 영상 가운데 제목에 그 말이 있는 수), 나라마다 runs · only."""
    try:
        st = _load(STATE, {})
        T, C = st.setdefault("terms", {}), st.setdefault("regions", {})
        today = datetime.now().strftime("%Y-%m-%d")
        top = {z["id"]: str(z.get("title") or "").lower() for z in items[:100]}
        for name, region, extra in searches:
            if name not in by_search:
                continue
            others = {v for n, g in by_search.items() if n != name for v in g}
            only = [v for v in by_search[name] if v in top and v not in others]
            if extra.get("q"):
                for w in extra["q"].lower().split("|"):
                    r = T.setdefault(w, {"runs": 0, "only": 0})
                    r["runs"] += 1
                    r["only"] += sum(w in top[v] for v in only)
                    r["last"] = today
            else:
                r = C.setdefault(region, {"runs": 0, "only": 0})
                r["runs"] += 1
                r["only"] += len(only)
                r["last"] = today
        STATE.parent.mkdir(exist_ok=True)
        tmp = STATE.with_suffix(".tmp")
        tmp.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(STATE)
    except Exception:  # noqa: BLE001
        pass


if __name__ == "__main__":
    print(json.dumps(plan(), ensure_ascii=False, indent=1))
