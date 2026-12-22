"""저장된 cache/*.json 의 Shorts 표시를 새 기준(세로 영상)으로 다시 계산 (videos.list 1유닛/50개)"""
import json, os, urllib.parse
import server as S
for fn in sorted(os.listdir(S.CACHE_DIR)):
    if not fn.endswith(".json") or fn.startswith("_"):
        continue
    p = os.path.join(S.CACHE_DIR, fn)
    d = json.load(open(p, encoding="utf-8"))
    ids = [i["id"] for i in d["items"]]
    if not ids:
        continue
    v = S.yt_get("videos", {"part": "player", "id": ",".join(ids), "maxWidth": "720"}); S.quota_add(1)
    pl = {x["id"]: x.get("player", {}) for x in v.get("items", [])}
    n = 0
    for it in d["items"]:
        q = pl.get(it["id"], {})
        if "embedHeight" in q:
            it["short"] = 0 < it["duration"] <= 180 and int(q["embedHeight"]) > int(q["embedWidth"])
        n += it["short"]
    json.dump(d, open(p, "w", encoding="utf-8"), ensure_ascii=False)
    print(fn, "Shorts", n)
