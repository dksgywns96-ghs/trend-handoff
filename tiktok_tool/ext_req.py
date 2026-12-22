#!/usr/bin/env python3
"""댓글 분석 '비서 읽기' 요청 관리(2026-12-08 · 인스타그램 · 도우인 · X · 빌리빌리).

  python3 tiktok_tool/ext_req.py pending          # 새 요청(읽을 것) · 없으면 '0' 한 줄 · 0.1초
  python3 tiktok_tool/ext_req.py list             # 최근 요청 전체 상태
  python3 tiktok_tool/ext_req.py add <주소>        # 맥에서 바로 요청 넣기(시험 · 총괄용)
  python3 tiktok_tool/ext_req.py take <rid>       # 읽기 시작 표시(같은 요청을 두 비서가 잡지 않게)
  python3 tiktok_tool/ext_req.py submit <rid> <읽은파일.json>   # 결과 넣기(번역 · 그림 저장 · 움짤 TOP)
  python3 tiktok_tool/ext_req.py fail <rid> "까닭"              # 못 읽음(로그인 벽 · 캡차 등)

읽는 법 · 파일 모양: market_ext/댓글_읽는법.md
"""
import json, os, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
EXT_DIR = os.path.join(HERE, "ext_requests")


def load_all():
    out = []
    if os.path.isdir(EXT_DIR):
        for n in os.listdir(EXT_DIR):
            if n.endswith(".json"):
                try:
                    with open(os.path.join(EXT_DIR, n), encoding="utf-8") as f:
                        out.append(json.load(f))
                except Exception:
                    pass
    return sorted(out, key=lambda r: r.get("at", 0))


def line(r):
    t = time.strftime("%m/%d %H:%M", time.localtime(r.get("at", 0)))
    return f"{r.get('rid')}  {r.get('state'):8}  {r.get('platform'):9}  {t}  {r.get('url')}"


def main(a):
    cmd = a[0] if a else "pending"
    if cmd == "pending":
        rs = [r for r in load_all() if r.get("state") == "pending"
              or (r.get("state") == "reading" and time.time() - r.get("taken_at", 0) > 3 * 3600)]   # 3시간 넘게 멈춘 읽기도 다시
        print(len(rs))
        for r in rs: print(line(r))
        return 0
    if cmd == "list":
        for r in load_all()[-40:]: print(line(r) + (f"  · {r.get('msg')}" if r.get("state") == "failed" else ""))
        return 0
    if cmd == "add" and len(a) >= 2:
        sys.path.insert(0, HERE)
        import server as S
        code, r = S.ext_request(a[1], force="--force" in a)
        print(code, json.dumps(r, ensure_ascii=False)); return 0 if code == 200 else 1
    if cmd in ("take", "submit", "fail") and len(a) >= 2:
        sys.path.insert(0, HERE)
        sys.argv = [sys.argv[0], "--no-open"]
        import server as S
        rid = a[1]
        r = S.ext_load(rid)
        if not r:
            print("없는 요청 번호예요:", rid); return 1
        if cmd == "take":
            r.update(state="reading", msg="비서가 읽는 중", taken_at=int(time.time())); S.ext_save(r)
            print("읽기 시작:", line(r)); return 0
        if cmd == "fail":
            S.ext_fail(rid, " ".join(a[2:]) or "비서가 읽지 못했어요.")
            print("못 읽음으로 표시:", rid); return 0
        if len(a) < 3:
            print("읽은 파일 경로를 주세요."); return 1
        with open(a[2], encoding="utf-8") as f:
            data = json.load(f)
        t = time.time()
        try:
            res = S.ext_ingest(rid, data)
        except Exception as e:
            S.ext_fail(rid, f"결과 넣기 실패: {e}")
            print("실패:", e); return 1
        print(f"완료 {rid} · 댓글 {len(res['top'])} · 움짤 TOP {len(res['media_top'])} · 번역 {res.get('translator')} · {time.time() - t:.1f}초")
        return 0
    print(__doc__); return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
