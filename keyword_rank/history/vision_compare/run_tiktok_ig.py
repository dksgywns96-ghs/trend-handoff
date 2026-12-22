"""비교 나머지(TikTok · IG 15개): 같은 영상을 장면 방식(Gemini 답 없이)과 Gemini 로 한 번씩.
Gemini 결과는 버리지 않고 정식 설명(history/vision_live → video_explain.json)으로 올림. 20개가 차면 아무것도 안 함."""
import json, sys, time, glob
from pathlib import Path
H = Path(__file__).resolve().parent; K = H.parent.parent
sys.path.insert(0, str(K))
import vision_frames as F, vision_explain as V, video_vision as VV
def done():
    out = []
    for f in glob.glob(str(H / "[0-9a-f]*.json")):
        d = json.load(open(f))
        if d.get("frames") and d.get("gemini"): out.append(f)
    return out
key = VV.get_key()
left = 20 - len(done())
if not key or left <= 0: raise SystemExit
pool = {"TikTok": [], "Instagram": []}
for k, v in V.candidates():
    if v["platform"] in pool and not (V.STATE / f"{k}.json").exists() and not (H / f"{k}.json").exists():
        pool[v["platform"]].append((k, v))
order = [x for pair in zip(pool["TikTok"][:40], pool["Instagram"][:40]) for x in pair]
t0, tried = time.time(), 0
for k, v in order:
    if left <= 0 or tried >= 45 or time.time() - t0 > 2400: break
    if F.blocked_today(v["url"]): continue
    tried += 1
    out = H / f"{k}.json"
    prev = json.loads(out.read_text()) if out.exists() else {}
    try:
        r, secs = F.explain(v["url"], v.get("title") or "", v.get("account") or "", "숫자 없음", [], V._genres())
    except F.UsageStop:
        V.log("비교: Claude 사용량 멈춤"); break
    except Exception as e:
        V.log(f"비교: 장면 실패 {v['platform']} {type(e).__name__}"); continue
    if not r: continue
    try:
        called = V.one(k, v, key, V.YT(), {})
    except V.Stop as e:
        V.log(f"비교: {e}"); break
    except Exception as e:
        V.log(f"비교: Gemini 실패 {type(e).__name__}"); time.sleep(15); continue
    if not called: continue
    g = json.loads((V.STATE / f"{k}.json").read_text())["entry"]
    out.write_text(json.dumps({"cat": v["platform"], "url": v["url"], "title": v.get("title"), "secs": secs, "comments": 0,
                               "frames": r, "gemini": {x: g.get(x) for x in ("what", "why", "genre", "hook_3s", "ai_made")}}, ensure_ascii=False, indent=1))
    left -= 1
    time.sleep(15)
V.publish()
V.log(f"비교: 지금 {len(done())}/20")
