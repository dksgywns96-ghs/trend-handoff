#!/usr/bin/env python3
"""키워드 랭킹(TikTok 해시태그 · Instagram 인기 주제 · 유행 IP) 수집 — 통합 3단계에서 맥 launchd 대신 GitHub Actions 가 돌린다.

    python3 collect_kr.py            # 오늘이 수집일이면 수집, 오늘 빠진 목록이 있으면 그것만 다시 (Apify 사용량이 든다)
    python3 collect_kr.py --ip       # 예정일이 된 IP 목록(주·월·분기)만 수집
    python3 collect_kr.py --plan     # 오늘 할 일만 보여 주기 (무료, Apify 호출 없음)
    python3 collect_kr.py --todo     # 설명할 키워드 목록 data/explain_todo.json 만들기 (무료)

원본은 keyword_rank/collect.py (맥). 같은 규칙을 지키되 바뀐 점:
  - 저장 위치: data/keyword_rank/history.json (같은 형식)
  - 31일 지나도 지우지 않음 (통합 원칙: 데이터 삭제 없음)
  - 수집일: 기준일 2026-12-07 로부터 짝수 날 (마지막 수집일 기준이 아니라 고정 → 날짜가 밀리지 않음)
  - 안전장치 check_free(무료 플랜 · 여유분 $0.25)는 그대로. 확인이 안 되면 수집하지 않는다.
APIFY_TOKEN 은 환경 변수(Actions Secrets) 또는 이 폴더의 .env 에서 읽는다. 표준 라이브러리만 사용.
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
HISTORY = HERE / "data" / "keyword_rank" / "history.json"
TODO = HERE / "data" / "explain_todo.json"
KST = timezone(timedelta(hours=9))
TOP = 10  # Instagram 개수 (2026-12-07 20으로 늘렸다가 Apify 월 한도 때문에 10으로 되돌림)
REF_DAY = date(2026, 12, 7)  # 이 날부터 짝수 날에 수집 (이틀에 한 번 · 사용자 결정 2026-12-07)
EVERY_DAYS = 2
WAIT_SEC = 420  # Apify 실행을 기다리는 최대 시간

# 국가별 수집 개수 (사용자 결정 2026-12-07 갱신: 한국 기준 + 미국 · 일본 · 브라질 · 영국 각 10개, 영국 30 → 10).
# 대시보드 TikTok 해시태그도 이 수집을 같이 쓴다(build.py).
REGION_TOP = {"KR": 10, "US": 10, "JP": 10, "BR": 10, "GB": 10}
# 유행 IP: 게임·엔터 업종의 7·30·90일 목록. 값은 마지막 수집일부터 다시 수집하기까지의 간격(일)
IP_PERIODS = {"7": 7, "30": 14, "90": 28}
IP_REGIONS = ["US", "JP"]
IP_INDUSTRIES = ["Gaming", "Entertainment"]
IP_TOP = 15
ACTOR_TIKTOK = "khadinakbar~tiktok-trending-hashtags-scraper"
ACTOR_INSTAGRAM = "s-r~instagram-trending-scraper"  # 국가 구분 없는 공개 인기 페이지 순서
FREE_CREDIT_USD = 5.0  # Apify 무료 플랜의 월 크레딧
RUN_RESERVE_USD = 0.25  # 한 번 수집에 필요한 여유분 — 낮추지 않는다 (상한 합계: 해시태그 5개국 0.03씩 + 인스타 0.03 = 0.18)


def load_token():
    token = os.environ.get("APIFY_TOKEN", "")
    env = HERE / ".env"
    if not token and env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("APIFY_TOKEN="):
                token = line.split("=", 1)[1].strip().strip("\"'")
    return token


def scrub(text, token):
    return text.replace(token, "***") if token else text


def apify_call(token, path, payload=None, timeout=60):
    req = urllib.request.Request(
        "https://api.apify.com/v2/" + path, method="POST" if payload is not None else "GET",
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise RuntimeError("Apify 토큰이 거절됨(401). APIFY_TOKEN 을 확인해 주세요.") from None
        body = scrub(e.read().decode("utf-8", "replace")[:200], token)
        raise RuntimeError(f"Apify HTTP {e.code}: {body}") from None


def apify(token, actor, payload, cap, wait=WAIT_SEC, sleep=time.sleep):
    """실행을 시작하고 끝날 때까지 기다린 뒤 결과를 받는다. 실행 1건 사용액은 cap 으로 막는다."""
    run = apify_call(token, f"acts/{actor}/runs?timeout={wait - 30}&maxTotalChargeUsd={cap}", payload)["data"]
    waited = 0
    while run.get("status") in ("READY", "RUNNING"):
        if waited >= wait:
            raise RuntimeError(f"{wait}초 안에 끝나지 않았어요")
        sleep(10)
        waited += 10
        run = apify_call(token, f"actor-runs/{run['id']}")["data"]
    if run.get("status") != "SUCCEEDED":
        raise RuntimeError(f"Apify 실행 상태 {run.get('status')}")
    data = apify_call(token, f"datasets/{run['defaultDatasetId']}/items?clean=true&format=json", timeout=120)
    if not isinstance(data, list):
        raise RuntimeError("예상치 못한 응답 형식")
    return data


def apify_get(token, path):
    return apify_call(token, path, timeout=30)["data"]


def check_free(token, reserve=RUN_RESERVE_USD, get=apify_get):
    """무료 플랜이고 이번 주기 남은 크레딧이 reserve 이상일 때만 통과. 확인할 수 없으면 수집하지 않는다."""
    plan = get(token, "users/me").get("plan") or {}
    if "FREE" not in (str(plan.get("id")).upper(), str(plan.get("tier")).upper()):
        raise RuntimeError(f"무료 플랜이 아니거나 확인할 수 없어요(plan={plan.get('id')}). 비용 방지를 위해 수집하지 않아요.")
    d = get(token, "users/me/limits")
    try:
        used = float(d["current"]["monthlyUsageUsd"])
        limit = min(float(d["limits"]["maxMonthlyUsageUsd"]), FREE_CREDIT_USD)
    except (KeyError, TypeError, ValueError):
        raise RuntimeError("남은 크레딧을 확인할 수 없어 수집하지 않아요.") from None
    if limit - used < reserve:
        raise RuntimeError(f"이번 주기의 크레딧이 부족해요(사용 ${used:.2f} / ${limit:.2f}). 다음 주기에 다시 시도하세요.")
    print(f"크레딧 확인: 이번 주기 ${used:.2f} / ${limit:.2f} 사용")
    return used


def tiktok(token, region, count, period="7", industry=None):
    payload = {"timePeriod": period, "country": region, "maxResults": count, "fullRankings": True}
    if industry:
        payload["industry"] = industry
    data = apify(token, ACTOR_TIKTOK, payload, cap=round(count * 0.002 + 0.01, 3))
    rows = []
    for d in data:
        name = (d.get("hashtag_name") or "").lstrip("#")
        if not name or not d.get("rank"):
            continue
        rows.append({
            "rank": int(d["rank"]),
            "key": name.lower(),
            "title": "#" + name,
            "url": "https://www.tiktok.com/tag/" + urllib.parse.quote(name),
            "posts": d.get("post_count"),
            "views": d.get("video_views"),
            "spark": [[p.get("time"), p.get("value")] for p in d.get("sparkline_data") or []],
            "stage": d.get("trend_stage"),
            "industry": d.get("industry_name"),
            "creators": [c.get("handle") for c in (d.get("top_creators") or [])[:3] if c.get("handle")],
        })
    rows = sorted(rows, key=lambda r: r["rank"])[:count]
    return [{**r, "rank": i} for i, r in enumerate(rows, 1)]  # 빠진 순번 없이 1부터


def instagram_rows(data):
    # 공개 인기 페이지에는 주제 목록이 여러 개 있고 목록마다 순위가 1부터 다시 시작한다. 첫 번째 목록만 쓴다.
    rows, last = [], 0
    for d in data:
        if d.get("record_type") != "trending_topic" or not d.get("topic") or not d.get("rank"):
            continue
        if int(d["rank"]) <= last:
            break
        last = int(d["rank"])
        rows.append({
            "rank": len(rows) + 1,
            "key": d.get("keyword_slug") or d["topic"].lower(),
            "title": d["topic"],
            "url": d.get("url"),
            "posts": d.get("media_count"),
            # 대표 릴스(주제마다 다름). trending_creators · trending_reel_count 는 페이지 전체 값이라 저장하지 않는다.
            "reel": d.get("featured_reel_shortcode"),
            "thumb": d.get("thumbnail_url"),  # Instagram CDN 서명 주소 · 며칠 뒤 만료될 수 있음(화면은 안 뜨면 숨김)
        })
    return rows[:TOP]


def instagram(token):
    return instagram_rows(apify(token, ACTOR_INSTAGRAM, {"maxKeywords": TOP, "expandRelatedTopics": False}, cap=0.03))


def load_history():
    if HISTORY.exists():
        return json.loads(HISTORY.read_text(encoding="utf-8"))
    return {"snapshots": [], "ip": []}


def save_history(h):
    """정렬만 하고 지우지 않는다 (맥 원본의 31일 정리는 통합 원칙 때문에 뺐다)."""
    h["snapshots"] = sorted(h["snapshots"], key=lambda s: s["at"])
    h["ip"] = sorted(h.get("ip", []), key=lambda e: e["at"])
    HISTORY.parent.mkdir(parents=True, exist_ok=True)
    tmp = HISTORY.with_suffix(".tmp")
    tmp.write_text(json.dumps(h, ensure_ascii=False), encoding="utf-8")
    tmp.replace(HISTORY)


def expected():
    return [f"tiktok:{r}" for r in REGION_TOP] + ["instagram:GLOBAL"]


def is_collect_day(today):
    return (today - REF_DAY).days % EVERY_DAYS == 0


def plan(h, today):
    """오늘 할 일: "retry"(오늘 빠진 목록만 다시), "skip"(이미 다 모았거나 수집일이 아님), "full"."""
    todays = [s for s in h["snapshots"] if s["at"][:10] == today.isoformat()]
    if todays:
        return "retry" if max(todays, key=lambda s: s["at"]).get("missing") else "skip"
    return "full" if is_collect_day(today) else "skip"


def collect(h, today):
    """수집해서 h 에 넣는다. 오늘 일부만 모았다면 빠진 목록만 다시 받아 같은 스냅샷에 채운다.
    (저장할 것이 있는지, 문제가 있었는지)를 돌려준다."""
    what = plan(h, today)
    if what == "skip":
        print(f"키워드 랭킹: 오늘({today}) 할 일 없음 (수집일은 기준일 {REF_DAY} 로부터 짝수 날)")
        return False, False
    snap = None
    if what == "retry":
        snap = max((s for s in h["snapshots"] if s["at"][:10] == today.isoformat()), key=lambda s: s["at"])
    want = snap["missing"] if snap else expected()
    token = load_token()
    if not token:
        print("APIFY_TOKEN 이 없어요.")
        return False, True
    try:
        check_free(token)
    except (RuntimeError, OSError) as e:
        print(scrub(str(e), token))
        return False, True
    jobs = [(f"tiktok:{r}", lambda r=r, n=n: tiktok(token, r, n)) for r, n in REGION_TOP.items()]
    jobs.append(("instagram:GLOBAL", lambda: instagram(token)))
    jobs = [j for j in jobs if j[0] in want]
    print(("오늘 빠진 목록만 다시 받아요: " if snap else "키워드 랭킹 수집: ") + ", ".join(want))
    lists = {}
    for name, job in jobs:
        try:
            rows = job()
            if not rows:
                raise RuntimeError("빈 결과")
            lists[name] = rows
            print(f"  성공 {name}: {len(rows)}개")
        except Exception as e:  # 하나가 실패해도 나머지는 계속
            print(f"  실패 {name}: {scrub(str(e), token)}")
            if "401" in str(e):
                break
    if not lists:
        return False, True
    if snap:
        snap["lists"].update(lists)
    else:
        snap = {"at": datetime.now(KST).isoformat(timespec="seconds"), "lists": lists}
        h["snapshots"].append(snap)
    missing = [n for n in expected() if n not in snap["lists"]]
    if missing:
        snap["missing"] = missing  # 화면은 이 스냅샷을 순위 비교에서 빼고, 다음 실행이 빠진 것만 다시 받는다
        print("  빠진 목록: " + ", ".join(missing))
    else:
        snap.pop("missing", None)
    return True, bool(missing)


def ip_due(h, today):
    due = []
    for period, every in IP_PERIODS.items():
        last = max((e["at"][:10] for e in h.get("ip", []) if e["period"] == period), default=None)
        if not last or (today - date.fromisoformat(last)).days >= every:
            due.append(period)
    return due


def collect_ip(h, today):
    """예정일이 된 기간만 수집한다. 기간 하나가 끝날 때마다 저장. (저장했는지, 문제가 있었는지)를 돌려준다."""
    due = ip_due(h, today)
    if not due:
        print("IP 수집 예정 없음")
        return False, False
    token = load_token()
    if not token:
        print("APIFY_TOKEN 이 없어요.")
        return False, True
    saved = problem = False
    cost = len(IP_REGIONS) * len(IP_INDUSTRIES) * (IP_TOP * 0.002 + 0.01)
    for period in due:
        try:
            check_free(token, reserve=RUN_RESERVE_USD + cost)
        except (RuntimeError, OSError) as e:
            print(f"  실패 IP {period}일: {scrub(str(e), token)}")
            return saved, True
        lists = {}
        for region in IP_REGIONS:
            for industry in IP_INDUSTRIES:
                name = f"{region}:{industry}"
                try:
                    rows = tiktok(token, region, IP_TOP, period, industry)
                    if not rows:
                        raise RuntimeError("빈 결과")
                    lists[name] = rows
                    print(f"  성공 IP {period}일 {name}: {len(rows)}개")
                except Exception as e:
                    print(f"  실패 IP {period}일 {name}: {scrub(str(e), token)}")
                    problem = True
        if lists:
            h.setdefault("ip", []).append(
                {"at": datetime.now(KST).isoformat(timespec="seconds"), "period": period, "lists": lists})
            save_history(h)  # 과금한 결과를 잃지 않게
            saved = True
    return saved, problem


# ── "곧 인스타로 올 유행"(TikTok → Instagram 예측 · 참고용) ──
PRED = HERE / "data" / "keyword_rank" / "ig_predictions.json"
PRED_FROM = ["tiktok:US", "tiktok:GB"]  # Instagram 인기 주제가 미국 중심이라 미국 · 영국 해시태그로 본다
PRED_TT_DAYS = 5   # 최근 며칠의 TikTok 순위
PRED_IG_DAYS = 7   # 이 기간 Instagram 인기 주제에 없으면 후보
PRED_HIT_DAYS = 14  # 예측 뒤 이 기간 안에 Instagram 에 나오면 "적중"
PRED_TOP = 10


def _norm(s):  # 화면(v2.html)의 norm 과 같게
    return re.sub(r"[#\s_\-:'’.]", "", str(s).lower())


def _rules():
    def load(name, default):
        p = HERE / "rules" / name
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default
    g = load("generic_tags.json", {})
    gen = {_norm(t) for t in g.get("tags", [])}
    pats = [re.compile(p) for p in g.get("patterns", [])]  # 달 · 날짜 · 요일 · 계절 태그
    f = load("filters.json", {})
    exact = {_norm(t) for t in f.get("exact", [])} | gen
    contains = [_norm(t) for t in f.get("contains", []) if _norm(t)]
    return lambda title: (_norm(title) in exact or any(c in _norm(title) for c in contains)
                          or any(p.search(_norm(title)) for p in pats))


def predict(h, skip=None):
    """가장 최근 TikTok 스냅샷 날짜 기준: 최근 며칠 미국 · 영국 해시태그 순위권인데 최근 7일 Instagram 인기 주제에 없는 것."""
    skip = skip or _rules()
    snaps = sorted(h["snapshots"], key=lambda s: s["at"])
    tts = [s for s in snaps if any(n in s["lists"] for n in PRED_FROM)]
    if not tts:
        return None
    base = date.fromisoformat(tts[-1]["at"][:10])
    near = lambda s, days: 0 <= (base - date.fromisoformat(s["at"][:10])).days < days
    ig = {_norm(r["key"]) for s in snaps if near(s, PRED_IG_DAYS) for r in s["lists"].get("instagram:GLOBAL", [])}
    found = {}
    for s in tts:
        if not near(s, PRED_TT_DAYS):
            continue
        for name in PRED_FROM:
            for r in s["lists"].get(name, []):
                k = _norm(r["key"])
                if not k or k in ig or skip(r["title"]):
                    continue
                m = found.setdefault(k, {"key": k, "title": r["title"], "score": 0, "where": {}})
                m["score"] += 31 - int(r["rank"])
                region = name.split(":")[1]
                m["where"][region] = min(m["where"].get(region, 99), int(r["rank"]))
    items = sorted(found.values(), key=lambda m: (-m["score"], m["key"]))[:PRED_TOP]
    for m in items:
        m["where"] = [f"{reg} {rk}위" for reg, rk in sorted(m["where"].items(), key=lambda x: x[1])]
    return {"at": base.isoformat(), "items": items}


def update_predictions(h):
    """예측을 TikTok 수집일마다 한 번 기록하고, 지난 예측이 Instagram 에 나왔는지(적중) 표시한다. 기록은 지우지 않는다."""
    data = json.loads(PRED.read_text(encoding="utf-8")) if PRED.exists() else {"predictions": []}
    new = predict(h)
    if new and new["items"] and all(p["at"] != new["at"] for p in data["predictions"]):
        data["predictions"].append(new)
    ig_by_day = {}
    for s in h["snapshots"]:
        for r in s["lists"].get("instagram:GLOBAL", []):
            ig_by_day.setdefault(_norm(r["key"]), []).append(s["at"][:10])
    for p in data["predictions"]:
        start = date.fromisoformat(p["at"])
        for m in p["items"]:
            if m.get("hit"):
                continue
            days = [d for d in ig_by_day.get(m["key"], []) if 0 < (date.fromisoformat(d) - start).days <= PRED_HIT_DAYS]
            if days:
                m["hit"] = min(days)
    PRED.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"인스타 예측: 기록 {len(data['predictions'])}회 · 최신 {new['at'] if new else '-'} 후보 {len(new['items']) if new else 0}개")


def explain_todo(h):
    """맥 설명 작업(keyword_rank/explain.py)이 읽을 목록: 순위에 오른 모든 키워드를 중요한 순서로.
    최신 수집 → 이전 수집 → 유행 IP. 어떤 것을 설명할지(없음 · 낮은 확신 재시도)는 맥이 정한다."""
    order, info = [], {}

    def add(it, where):
        k = it["key"]
        if k not in info:
            info[k] = {"key": k, "title": it["title"], "where": [], "creators": it.get("creators") or []}
            order.append(k)
        if where not in info[k]["where"]:
            info[k]["where"].append(where)

    for s in sorted(h["snapshots"], key=lambda s: s["at"], reverse=True):
        for name, rows in s["lists"].items():
            for it in sorted(rows, key=lambda r: int(r["rank"])):
                add(it, name.replace("tiktok:", "TikTok ").replace("instagram:GLOBAL", "Instagram"))
    for e in sorted(h.get("ip", []), key=lambda e: e["at"], reverse=True):
        for name, rows in e["lists"].items():
            for it in rows:
                add(it, f"TikTok {name.replace(':', ' ')}")
    return [info[k] for k in order]


def write_todo(h):
    todo = explain_todo(h)
    TODO.write_text(json.dumps(todo, ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"설명 목록 {len(todo)}개 → {TODO.relative_to(HERE)}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ip", action="store_true", help="유행 IP 목록 수집(예정일이 된 기간만)")
    ap.add_argument("--plan", action="store_true", help="오늘 할 일만 보여 주기(무료)")
    ap.add_argument("--todo", action="store_true", help="data/explain_todo.json 만들기(무료)")
    args = ap.parse_args()
    today = datetime.now(KST).date()
    h = load_history()
    if args.plan:
        print(f"{today}: 키워드 {plan(h, today)} · IP 예정 {ip_due(h, today) or '없음'}")
        return
    if args.todo:
        write_todo(h)
        update_predictions(h)
        return
    if args.ip:
        _, problem = collect_ip(h, today)
    else:
        saved, problem = collect(h, today)
        if saved:
            save_history(h)
    write_todo(h)
    update_predictions(h)
    if problem:
        sys.exit("키워드 랭킹 수집에 문제가 있었어요. 기존 기록은 그대로예요.")


if __name__ == "__main__":
    main()
