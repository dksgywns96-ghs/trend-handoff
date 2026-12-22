#!/usr/bin/env python3
"""사용 측정 읽기(12/14 · 읽기 전용): D1 표 events(day,key,n) 의 최근 N일을 JSON 한 줄로 낸다. 총괄 건강 검진이 읽음.
쓰는 것: 루트 .env 의 CLOUDFLARE_API_TOKEN · CLOUDFLARE_ACCOUNT_ID(값은 출력 안 함). wrangler 를 안 써서 OAuth 충돌 없음.
사용: python3 usage_read.py [일수=7]
출력: {"at","days","total","by_day":{날짜:합},"keys":{키:횟수},"unused_tabs":[눌리지 않은 탭 키],"error"?}"""
import json, sys, urllib.request, urllib.error, datetime, pathlib
DB = "71a33e3d-fe3e-4956-b696-07dd1849ba23"   # ghs-usage (비밀 아님 · 토큰 없이는 못 씀)
EXPECT = [f"tab:{p}-{t}" for p in ("youtube", "tiktok", "instagram", "china") for t in ("top", "hot", "taste")] + [f"tab:music-{t}" for t in ("top", "rec", "x")]
def main():
    days = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 7
    now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9)))
    out = {"at": now.isoformat(timespec="seconds"), "days": days}
    try:
        env = dict(l.strip().split("=", 1) for l in (pathlib.Path(__file__).parent / ".env").read_text().splitlines() if "=" in l and not l.startswith("#"))
        tok, acc = env["CLOUDFLARE_API_TOKEN"].strip("\"' "), env["CLOUDFLARE_ACCOUNT_ID"].strip("\"' ")
        since = (now - datetime.timedelta(days=days - 1)).date().isoformat()
        r = urllib.request.Request(f"https://api.cloudflare.com/client/v4/accounts/{acc}/d1/database/{DB}/query", method="POST",
            data=json.dumps({"sql": "SELECT day,key,n FROM events WHERE day>=?", "params": [since]}).encode(),
            headers={"Authorization": "Bearer " + tok, "Content-Type": "application/json"})
        rows = json.load(urllib.request.urlopen(r, timeout=30))["result"][0]["results"]
        keys, by_day = {}, {}
        for x in rows:
            keys[x["key"]] = keys.get(x["key"], 0) + x["n"]; by_day[x["day"]] = by_day.get(x["day"], 0) + x["n"]
        out.update(total=sum(keys.values()), by_day=dict(sorted(by_day.items())), keys=dict(sorted(keys.items(), key=lambda kv: -kv[1])), unused_tabs=[k for k in EXPECT if k not in keys])
    except Exception as e:
        out["error"] = type(e).__name__ + ": " + str(e)[:80]
    print(json.dumps(out, ensure_ascii=False))
main()
