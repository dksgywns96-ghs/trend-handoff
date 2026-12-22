#!/usr/bin/env python3
"""TikTok·Instagram 인기 키워드와 유행 IP 후보를 수집해 history/history.json 에 쌓는다.

    python3 collect.py                  # 지금 수집 (Apify 사용량이 든다)
    python3 collect.py --ip             # 예정일이 된 IP 목록(주·월·분기)만 수집
    python3 collect.py --import-db      # 기존 ../data/trends.db 의 TikTok 기록 가져오기 (무료)

APIFY_TOKEN 은 상위 폴더의 .env 에서 읽는다. 표준 라이브러리만 사용.
"""
import argparse
import json
import os
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
HISTORY = HERE / "history" / "history.json"
KST = timezone(timedelta(hours=9))
TOP = 10  # 2026-12-07 20으로 늘렸다가 Apify 월 한도 때문에 10으로 되돌림
KEEP_DAYS = 31  # 최근 1달(수집한 날짜 기준 31일)만 보관
EVERY_DAYS = 2  # Apify 무료 한도($5/월) 때문에 이틀에 한 번 수집 (2026-12-07 사용자 결정)
WAIT_SEC = 420  # Apify 실행을 기다리는 최대 시간

REGION_TOP = {"GB": 30, "US": 10, "JP": 10}  # 국가별 수집 개수 (영국은 초기 밈을 보려고 30개)
# 유행 IP: 게임·엔터 업종의 7·30·90일 목록. 값은 다시 수집하기까지의 간격(일)
IP_PERIODS = {"7": 7, "30": 14, "90": 28}
IP_REGIONS = ["US", "JP"]
IP_INDUSTRIES = ["Gaming", "Entertainment"]
IP_TOP = 15
ACTOR_TIKTOK = "khadinakbar~tiktok-trending-hashtags-scraper"
# Instagram 은 국가 구분 없이 공개 인기 페이지(instagram.com/popular) 순서를 그대로 가져온다.
ACTOR_INSTAGRAM = "s-r~instagram-trending-scraper"
MAX_CHARGE_USD = 0.05  # 실행 1건당 사용액 상한
FREE_CREDIT_USD = 5.0  # Apify 무료 플랜의 월 크레딧
RUN_RESERVE_USD = 0.25  # 한 번 수집에 필요한 여유분 (상한 합계: 영국 0.07 + 미국·일본 0.03씩 + 인스타 0.03 = 0.16)


def load_token():
    token = os.environ.get("APIFY_TOKEN", "")
    env = HERE.parent / ".env"
    if not token and env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("APIFY_TOKEN="):
                token = line.split("=", 1)[1].strip().strip("\"'")
    return token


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
            raise RuntimeError("Apify 토큰이 거절됨(401). .env 의 APIFY_TOKEN 을 새 토큰으로 바꿔주세요.") from None
        body = e.read().decode("utf-8", "replace")[:200].replace(token, "***")
        raise RuntimeError(f"Apify HTTP {e.code}: {body}") from None


def apify(token, actor, payload, cap=MAX_CHARGE_USD, wait=WAIT_SEC, sleep=time.sleep):
    """실행을 시작하고 끝날 때까지 기다린 뒤 결과를 받는다.

    예전에는 동기 호출(150초 제한)이라 영국 30개 요청이 시간 초과로 빠지곤 했다.
    실행 시간을 기다리는 것만 길어질 뿐 Apify 사용료는 같다.
    """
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
    req = urllib.request.Request("https://api.apify.com/v2/" + path,
                                 headers={"Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)["data"]
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise RuntimeError("Apify 토큰이 거절됨(401). .env 의 APIFY_TOKEN 을 새 토큰으로 바꿔주세요.") from None
        raise RuntimeError(f"Apify HTTP {e.code}") from None


def check_free(token, get=apify_get, use_prepaid=False, reserve=RUN_RESERVE_USD):
    """추가 비용 없이 수집할 수 있을 때만 통과. 확인할 수 없으면 수집하지 않는다.

    무료 플랜은 월 $5 크레딧, 유료 플랜은 use_prepaid 일 때 요금에 포함된 크레딧까지만 허용.
    """
    plan = get(token, "users/me").get("plan") or {}
    if "FREE" in (str(plan.get("id")).upper(), str(plan.get("tier")).upper()):
        credit = FREE_CREDIT_USD
    elif use_prepaid and isinstance(plan.get("monthlyUsageCreditsUsd"), (int, float)):
        credit = float(plan["monthlyUsageCreditsUsd"])
    else:
        raise RuntimeError(f"무료 플랜이 아니거나 확인할 수 없어요(plan={plan.get('id')}). 비용 방지를 위해 수집하지 않아요.")
    d = get(token, "users/me/limits")
    try:
        used = float(d["current"]["monthlyUsageUsd"])
        limit = min(float(d["limits"]["maxMonthlyUsageUsd"]), credit)
    except (KeyError, TypeError, ValueError):
        raise RuntimeError("남은 크레딧을 확인할 수 없어 수집하지 않아요.") from None
    if limit - used < reserve:
        raise RuntimeError(f"이번 주기의 크레딧이 부족해요(사용 ${used:.2f} / ${limit:.2f}). 다음 주기에 다시 시도하세요.")
    print(f"크레딧 확인: 이번 주기 ${used:.2f} / ${limit:.2f} 사용")


def tiktok(token, region, count=TOP, period="7", industry=None):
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
    # 공개 인기 페이지에는 주제 목록이 여러 개 있고 목록마다 순위가 1부터 다시 시작한다.
    # 서로 섞지 않고 페이지의 첫 번째 목록만 쓴다.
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
        })
    return rows[:TOP]


def instagram(token):
    return instagram_rows(apify(token, ACTOR_INSTAGRAM, {"maxKeywords": TOP, "expandRelatedTopics": False}, cap=0.03))


def load_history():
    if HISTORY.exists():
        return json.loads(HISTORY.read_text(encoding="utf-8"))
    return {"snapshots": []}


def save_history(h):
    snaps = sorted(h["snapshots"], key=lambda s: s["at"])
    if snaps:
        newest = datetime.fromisoformat(snaps[-1]["at"]).date()
        first = (newest - timedelta(days=KEEP_DAYS - 1)).isoformat()
        snaps = [s for s in snaps if s["at"][:10] >= first]
        ips = sorted(h.get("ip", []), key=lambda e: e["at"])
        latest = {e["period"]: e["at"] for e in ips}  # 기간별 최신 1건은 항상 남긴다
        h["ip"] = [e for e in ips if e["at"][:10] >= first or e["at"] == latest[e["period"]]]
    h["snapshots"] = snaps
    HISTORY.parent.mkdir(exist_ok=True)
    tmp = HISTORY.with_suffix(".tmp")
    tmp.write_text(json.dumps(h, ensure_ascii=False), encoding="utf-8")
    tmp.replace(HISTORY)


def import_db(h):
    db = HERE.parent / "data" / "trends.db"
    conn = sqlite3.connect(f"{db.as_uri()}?mode=ro", uri=True)
    q = ("SELECT i.date, r.started_at, i.region, i.rank, i.title, i.url, i.extra FROM items i "
         "JOIN runs r ON r.id=i.run_id WHERE i.platform='tiktok' AND i.kind='keyword' AND i.rank<=? "
         "ORDER BY i.date, i.region, i.rank")
    by_date = {}
    for date, at, region, rank, title, url, extra in conn.execute(q, (10,)):
        snap = by_date.setdefault(date, {"at": at, "lists": {}})
        snap["at"] = max(snap["at"], at)
        e = json.loads(extra or "{}")
        snap["lists"].setdefault(f"tiktok:{region}", []).append({
            "rank": rank, "key": title.lstrip("#").lower(), "title": title, "url": url,
            "posts": e.get("posts"), "views": e.get("views")})
    for snap in by_date.values():
        for name, rows in snap["lists"].items():
            snap["lists"][name] = [{**r, "rank": i} for i, r in enumerate(rows, 1)]
    have = {s["at"] for s in h["snapshots"]}
    added = [s for s in by_date.values() if s["at"] not in have]
    h["snapshots"] += added
    print(f"기존 DB에서 스냅샷 {len(added)}개를 가져왔어요.")
    return bool(added)


def expected():
    return [f"tiktok:{r}" for r in REGION_TOP] + ["instagram:GLOBAL"]


def plan(h, today):
    """오늘 할 일: "retry"(오늘 빠진 목록만 다시), "skip"(이미 다 모았거나 수집하는 날이 아님), "full"."""
    snaps = sorted(h["snapshots"], key=lambda s: s["at"])
    todays = [s for s in snaps if s["at"][:10] == today.isoformat()]
    if todays:
        return "retry" if todays[-1].get("missing") else "skip"
    last = snaps[-1]["at"][:10] if snaps else None
    if last and (today - datetime.fromisoformat(last).date()).days < EVERY_DAYS:
        return "skip"
    return "full"


def collect(h, use_prepaid=False):
    """수집해서 h 에 넣는다. 오늘 일부만 모았다면 빠진 목록만 다시 받아 같은 스냅샷에 채운다."""
    today = datetime.now(KST).date()
    snap = next((s for s in reversed(h["snapshots"]) if s["at"][:10] == today.isoformat() and s.get("missing")), None)
    want = snap["missing"] if snap else expected()
    token = load_token()
    if not token:
        print("APIFY_TOKEN 이 .env 에 없어요.")
        return False
    try:
        check_free(token, use_prepaid=use_prepaid)
    except (RuntimeError, OSError) as e:
        print(e)
        return False
    jobs = [(f"tiktok:{r}", lambda r=r, n=n: tiktok(token, r, n)) for r, n in REGION_TOP.items()]
    jobs.append(("instagram:GLOBAL", lambda: instagram(token)))
    jobs = [j for j in jobs if j[0] in want]
    if snap:
        print("오늘 빠진 목록만 다시 받아요: " + ", ".join(want))
    lists = {}
    for name, job in jobs:
        try:
            rows = job()
            if not rows:
                raise RuntimeError("빈 결과")
            lists[name] = rows
            print(f"  성공 {name}: {len(rows)}개")
        except Exception as e:  # 하나가 실패해도 나머지는 계속
            print(f"  실패 {name}: {e}")
            if "401" in str(e):
                break
    if not lists:
        return False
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
    return True


def ip_due(h, today):
    due = []
    for period, every in IP_PERIODS.items():
        last = max((e["at"][:10] for e in h.get("ip", []) if e["period"] == period), default=None)
        if not last or (today - datetime.fromisoformat(last).date()).days >= every:
            due.append(period)
    return due


def collect_ip(h, use_prepaid=False):
    """예정일이 된 기간만 수집한다. (저장한 것이 있는지, 문제가 있었는지)를 돌려준다."""
    due = ip_due(h, datetime.now(KST).date())
    if not due:
        print("IP 수집 예정 없음")
        return False, False
    token = load_token()
    saved = problem = False
    cost = len(IP_REGIONS) * len(IP_INDUSTRIES) * (IP_TOP * 0.002 + 0.01)
    for period in due:
        try:
            check_free(token, use_prepaid=use_prepaid, reserve=RUN_RESERVE_USD + cost)
        except (RuntimeError, OSError) as e:
            print(f"  실패 IP {period}일: {e}")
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
                    print(f"  실패 IP {period}일 {name}: {e}")
                    problem = True
        if lists:
            h.setdefault("ip", []).append(
                {"at": datetime.now(KST).isoformat(timespec="seconds"), "period": period, "lists": lists})
            save_history(h)  # 기간 하나가 끝날 때마다 저장(과금한 결과를 잃지 않게)
            saved = True
    return saved, problem


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--import-db", action="store_true")
    ap.add_argument("--use-prepaid", action="store_true",
                    help="유료 플랜의 요금에 포함된 크레딧 안에서 수집")
    ap.add_argument("--ip", action="store_true", help="유행 IP 목록 수집(예정일이 된 기간만)")
    args = ap.parse_args()
    h = load_history()
    if args.ip:
        _, problem = collect_ip(h, args.use_prepaid)
        sys.exit(1 if problem else 0)
    ok = import_db(h) if args.import_db else collect(h, args.use_prepaid)
    if ok:
        save_history(h)
    elif not args.import_db:
        sys.exit("새로 저장한 데이터가 없어요. 기존 기록은 그대로예요.")


if __name__ == "__main__":
    main()
