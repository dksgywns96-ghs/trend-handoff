"""영상 설명 한꺼번에 채우기(12/14 사용자 지시 · 하루 300 한도 없이) — video_explain.run 을 600개씩 끝날 때까지 이어서 돌림.
묶음마다 올리고(push) 이미 있는 것은 건너뜀 · 실패해도 기존 설명은 그대로. `python3 video_explain_catchup.py`"""
import sys
import time
sys.path.insert(0, __file__.rsplit("/", 1)[0])
import video_explain as ve

tot = 0
for rnd in range(1, 15):
    n, s = ve.run(limit=600)
    tot += n
    print(f"회차 {rnd} · 새 설명 {n}개 · {s}초 · 누적 {tot}", flush=True)
    if n == 0:
        break
    time.sleep(5)
print("끝", tot)
