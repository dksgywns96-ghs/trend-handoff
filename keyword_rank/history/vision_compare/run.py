import json, sys, time, glob
from pathlib import Path
H = Path(__file__).resolve().parent; K = H.parent.parent
sys.path.insert(0, str(K))
import vision_frames as F, vision_explain as V
cats = {"만들기·손동작": "a513c669fc1ed79a d285c9d334de5225 c318202039c7d476 3b68c624e833ef3f d987cae4257d3161",
 "스토리·게임·애니": "46979a7dc4907c61 ee6f51340c6e12c3 524474b1d0903171 338e8ed38d422e0e bd8c2c6fdabf648b",
 "대사·노래·효과음": "40460cabc128be9c 7321083079eb77ae f7738d6504942cc2 4e02dfce10a04e0d 1a04d13a9b196e9e",
 "AI 의심": "2b4ed508c5c72ee9 59f4ac6436b271a3 f788dda6da075dbb d56b4ebd9bc46a48",
 "기타": "e00dfb08bc1a1d43"}
src = {}
for d_ in ("vision_pilot", "vision_live"):
    for f in glob.glob(str(K / "history" / d_ / "[0-9a-f]*.json")):
        d = json.load(open(f)); e = d.get("entry") or d.get("vision")
        if e: src[Path(f).stem] = (d, e)
yt = V.YT()
for cat, ks in cats.items():
    for k in ks.split():
        out = H / f"{k}.json"
        if out.exists(): continue
        d, g = src[k]; url = d["url"]
        title, acc, com = d.get("title") or "", d.get("account") or "", []
        vid = V.yt_id(url) if "youtu" in url else None
        if vid:
            it = yt.info(vid)
            if it: title, acc = it["snippet"]["title"], it["snippet"]["channelTitle"]
            try: com = yt.comments(vid)
            except Exception: com = []
        t0 = time.time()
        try:
            r, secs = F.explain(url, title, acc, "숫자 없음", com, V._genres())
        except F.UsageStop as e:
            print("사용량 멈춤"); raise SystemExit
        except Exception as e:
            print(cat, k, "실패", type(e).__name__, str(e)[:100], flush=True); time.sleep(8); continue
        out.write_text(json.dumps({"cat": cat, "url": url, "title": title, "secs": secs, "took": round(time.time()-t0), "comments": len(com),
                                   "frames": r, "gemini": {x: g.get(x) for x in ("what", "why", "genre", "sound")}}, ensure_ascii=False, indent=1))
        print(cat, k, "ok" if r else "건너뜀 " + str(secs), round(time.time()-t0), flush=True)
        time.sleep(7)
