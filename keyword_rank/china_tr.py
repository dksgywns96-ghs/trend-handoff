#!/usr/bin/env python3
"""빌리빌리 · 도우인 제목 한국어 번역 + 장르 (총괄 지시 A · 2026-12-08 · 비용 0)

맥 설명 작업(explain_job.py)이 `market_ext/{bilibili,douyin}_*.json` 을 `data/market/` 으로 올리기 전에 부른다.
- 파일 안에서 `title`(글자) 칸이 있는 줄마다 `title_ko`(짧은 한국어) · `genre` 칸만 더한다. 원래 칸은 건드리지 않는다.
- genre = v2 IP 사전(rules/ip_dict.json)과 같은 분류: 게임 · 애니·만화 · 영화·드라마 · 캐릭터·완구 · 음악 · 방송·스포츠 · 기타
- 번역은 이 맥의 `claude -p`(추가 요금 없음). 한 번 번역한 제목은 캐시(`history/china_tr_cache.json`)에서 다시 쓴다.
- 실패하면 캐시에 있는 것만 붙이고 나머지는 칸 없이 둔다(원래 파일은 그대로 올라감).

시험: python3 -B china_tr.py ../market_ext/douyin_2026-12-08.json  (번역해서 결과 개수만 보여 줌 · 파일은 안 씀)
"""
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
CACHE = HERE / "history" / "china_tr_cache.json"
CLAUDE = "/opt/homebrew/bin/claude"
MODEL = "sonnet"
GENRES = ["게임", "애니·만화", "영화·드라마", "캐릭터·완구", "음악", "방송·스포츠", "AI", "기타"]
BATCH = 80
MAX_NEW = 800  # 한 번에 새로 물을 제목 수 상한(남은 것은 다음 실행 때)

PROMPT = """중국 빌리빌리 · 도우인 인기 영상 / 검색어 제목을 한국 기획자가 읽기 쉽게 옮겨 줘.
- ko: 자연스러운 한국어 한 줄(40자 안 · 뜻 위주 · 고유명사는 한국에서 알려진 이름, 모르면 소리대로). 설명 · 따옴표 붙이지 마.
- genre: 아래 중 하나만. 영상이 다루는 IP · 주제 기준.
  게임(게임 · 게임 실황 · 게임 캐릭터) / 애니·만화(애니 · 만화 · 동화 · 중국 애니 国创 · 2차 창작) / 영화·드라마(영화 · 드라마 · 예능 클립 제외) /
  캐릭터·완구(캐릭터 상품 · 피규어 · 장난감) / 음악(노래 · 춤 · MV · 커버) / 방송·스포츠(예능 · 스포츠 · 뉴스 · 시사 · 라이브) / AI(생성형 AI로 만든 영상이거나 AI · 챗봇 · 모델 · 도구 · AI 로봇이 주제인 영상 · 게임 · 애니 같은 다른 장르와 겹치면 AI 가 분명할 때만 AI) / 기타(일상 · 먹방 · 과학 · 생활 · 그 밖)
- 답은 JSON 배열만: [{{"i": 번호, "ko": "...", "genre": "..."}}]  (i 는 그대로 돌려줘 · 모든 줄에 답해)

제목:
{items}
"""


def _rows(x):
    """title 칸이 글자인 dict 를 모두 찾는다(어느 깊이든)."""
    if isinstance(x, dict):
        if isinstance(x.get("title"), str) and x["title"].strip():
            yield x
        for v in x.values():
            yield from _rows(v)
    elif isinstance(x, list):
        for v in x:
            yield from _rows(v)


def _ask(titles):
    prompt = PROMPT.format(items="\n".join(json.dumps({"i": i, "t": t}, ensure_ascii=False) for i, t in enumerate(titles)))
    with tempfile.TemporaryDirectory() as tmp:  # 상위 폴더 CLAUDE.md 를 읽지 않게 빈 폴더에서
        r = subprocess.run([CLAUDE, "-p", "--model", MODEL, "--tools", "", "--strict-mcp-config",
                            "--no-session-persistence", "--output-format", "json"],
                           input=prompt, capture_output=True, text=True, timeout=900, cwd=tmp)
    if r.returncode:
        raise RuntimeError(f"claude 종료 코드 {r.returncode}")
    res = json.loads(r.stdout)
    if res.get("is_error"):
        raise RuntimeError("claude 오류")
    text, dec = res.get("result", ""), json.JSONDecoder()
    for m in re.finditer(r"\[", text):
        try:
            arr, _ = dec.raw_decode(text, m.start())
        except ValueError:
            continue
        if isinstance(arr, list) and any(isinstance(x, dict) for x in arr):
            out = {}
            for x in arr:
                try:
                    i = int(x.get("i"))
                except (TypeError, ValueError):
                    continue
                ko = str(x.get("ko") or "").strip()[:80]
                g = x.get("genre") if x.get("genre") in GENRES else "기타"
                if 0 <= i < len(titles) and ko:
                    out[titles[i]] = {"ko": ko, "genre": g}
            return out
    raise ValueError("claude 결과에서 JSON 을 찾지 못했어요.")


def load_cache():
    try:
        return json.loads(CACHE.read_text())
    except (OSError, ValueError):
        return {}


def enrich(data, log=print):
    """data(dict)에 title_ko · genre 를 더해 돌려준다. 새로 번역한 수를 함께 돌려준다."""
    cache = load_cache()
    rows = list(_rows(data))
    todo = []
    for r in rows:
        t = r["title"].strip()
        if t not in cache and t not in todo:
            todo.append(t)
    todo = todo[:MAX_NEW]
    new = 0
    for k in range(0, len(todo), BATCH):
        part = todo[k:k + BATCH]
        try:
            got = _ask(part)
        except Exception as e:  # noqa: BLE001 — 실패해도 원래 파일은 올라가야 함
            log(f"  번역 실패(다음 실행 때 다시): {type(e).__name__}")
            break
        cache.update(got)
        new += len(got)
    if new:
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        tmp = CACHE.with_suffix(".tmp")
        tmp.write_text(json.dumps(cache, ensure_ascii=False, indent=0))
        tmp.replace(CACHE)
    for r in rows:
        c = cache.get(r["title"].strip())
        if c:
            r.setdefault("title_ko", c["ko"])
            r.setdefault("genre", c["genre"])
    return data, new


if __name__ == "__main__":
    d = json.loads(Path(sys.argv[1]).read_text())
    d, n = enrich(d)
    rows = list(_rows(d))
    print(f"새 번역 {n} · 줄 {len(rows)} · 한국어 붙은 줄 {sum(1 for r in rows if 'title_ko' in r)}")
    for r in rows[:5]:
        print(" ", r["title"][:30], "→", r.get("title_ko"), "·", r.get("genre"))
