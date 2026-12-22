"""'AI' 장르 되짚기(사용자 직접 요청 · 총괄 12/14) — 이미 쌓인 영상 중 제목 · 설명에 AI 신호가 있는 것을 맥 claude -p 로 50개씩 물어 genre 를 'AI' 로 고침.

- 대상: data/market/china_explain.json · video_explain.json 의 items(ko_title · what · ko_desc) · history/china_tr_cache.json(원제목 · 한국어) → 빌리 · 도우인 날짜 파일 · alltime_* 줄의 genre
- 'AI' 뜻: 생성형 AI 로 만든 영상이거나 AI(챗봇 · 모델 · 도구 · AI 로봇)가 주제인 영상. 게임 · 애니와 겹치면 AI 가 분명할 때만.
- 진행 기록 history/genre_ai_done.json {종류:키: true|false} — 이미 물은 것은 다시 안 물음. 실패하면 그 묶음만 건너뛰고 기존 장르는 지우지 않음.
- '캐릭터·완구' · '방송·스포츠' 값은 자료에서 지우지 않음(화면 선택 항목에서만 빠짐).
- 비용 0(맥 claude -p). `python3 genre_ai.py` · `--dry`(후보 수만).
"""
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
REPO = Path.home() / "trend-explain-repo"
M = REPO / "data" / "market"
DONE = HERE / "history" / "genre_ai_done.json"
CLAUDE = "/opt/homebrew/bin/claude"
BATCH = 50
# AI 신호(느슨하게 · 걸러 낸 뒤 claude 가 판단)
SIG = re.compile(r"(?<![A-Za-z])(AI|A\.I\.|GPT|ChatGPT|Claude|Gemini|Grok|Sora|Veo|Midjourney|Suno|Kling|Runway|Copilot|LLM|AIGC|Deepseek|DeepSeek|OpenAI)(?![a-z])|"
                 r"인공지능|생성형|챗봇|딥페이크|딥러닝|로봇|AI|人工智能|智能|生成|机器人|大模型|豆包|文心|通义|即梦|可灵|数字人|换脸", re.I)

PROMPT = """아래 영상이 'AI 장르'인지 판단해 줘.
AI 장르 = 생성형 AI(이미지 · 영상 · 음악 · 글 생성 도구)로 만든 영상이거나, AI(챗봇 · 모델 · 도구 · AI 로봇)가 주제인 영상.
게임 · 애니 · 음악 같은 다른 장르와 겹치면 AI 가 분명할 때만 true. 단순히 로봇 장난감 · 로봇 캐릭터 · 로봇이 나오는 게임 · 영화는 false.
답은 JSON 배열만: [{{"i": 번호, "ai": true|false}}]  (i 는 그대로 · 모든 줄에 답해)

영상:
{items}
"""


def load(p, d):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return d


def ask(texts):
    prompt = PROMPT.format(items="\n".join(json.dumps({"i": i, "t": t}, ensure_ascii=False) for i, t in enumerate(texts)))
    with tempfile.TemporaryDirectory() as tmp:
        r = subprocess.run([CLAUDE, "-p", "--model", "sonnet", "--tools", "", "--strict-mcp-config",
                            "--no-session-persistence", "--output-format", "json"],
                           input=prompt, capture_output=True, text=True, timeout=900, cwd=tmp)
    if r.returncode:
        raise RuntimeError(f"claude 종료 코드 {r.returncode}")
    res = json.loads(r.stdout)
    if res.get("is_error"):
        raise RuntimeError("claude 오류")
    txt = res.get("result") or ""
    m = re.search(r"\[.*\]", txt, re.S)
    arr = json.loads(m.group(0)) if m else []
    out = {}
    for x in arr:
        if isinstance(x, dict) and isinstance(x.get("i"), int) and 0 <= x["i"] < len(texts) and isinstance(x.get("ai"), bool):
            out[x["i"]] = x["ai"]
    return out


def candidates():
    """[(종류:키, 판단용 글)] · 아직 안 물은 것 중 AI 신호가 있는 것."""
    done = load(DONE, {})
    out = []
    for kind in ("china_explain", "video_explain"):
        for k, v in (load(M / f"{kind}.json", {}).get("items") or {}).items():
            key = f"{kind}:{k}"
            if key in done or v.get("genre") == "AI":
                continue
            txt = " · ".join(str(v.get(f) or "") for f in ("ko_title", "what", "ko_desc") if v.get(f))
            if SIG.search(txt):
                out.append((key, txt[:300]))
    for t, v in load(HERE / "history" / "china_tr_cache.json", {}).items():
        key = f"tr:{t}"
        if key in done or v.get("genre") == "AI":
            continue
        txt = f"{t} · {v.get('ko') or ''}"
        if SIG.search(txt):
            out.append((key, txt[:300]))
    return out, done


def apply(done):
    """판정이 true 인 것을 자료에 고침(기존 장르 값은 'AI' 로만 바뀜 · 다른 건 안 건드림). 바뀐 상대 경로 목록."""
    changed = []
    ai_titles = set()
    for kind in ("china_explain", "video_explain"):
        p = M / f"{kind}.json"
        d = load(p, None)
        if not d:
            continue
        n = 0
        for k, v in (d.get("items") or {}).items():
            if done.get(f"{kind}:{k}") is True and v.get("genre") != "AI":
                v["genre"] = "AI"
                n += 1
        if n:
            p.write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            changed.append(f"data/market/{kind}.json")
    cp = HERE / "history" / "china_tr_cache.json"
    cache = load(cp, {})
    n = 0
    for t, v in cache.items():
        if done.get(f"tr:{t}") is True:
            ai_titles.add(t)
            if v.get("genre") != "AI":
                v["genre"] = "AI"
                n += 1
    if n:
        cp.write_text(json.dumps(cache, ensure_ascii=False, indent=0), encoding="utf-8")
    # 날짜 파일 줄(빌리 · 도우인 · 전체 기간)의 genre
    if ai_titles:
        for f in sorted(M.glob("*.json")):
            if not re.match(r"(bilibili|douyin|alltime_bilibili|alltime_douyin)", f.name):
                continue
            d = load(f, None)
            if d is None:
                continue
            cnt = [0]

            def walk(x):
                if isinstance(x, dict):
                    t = x.get("title")
                    if isinstance(t, str) and t.strip() in ai_titles and x.get("genre") not in (None, "AI"):
                        x["genre"] = "AI"
                        cnt[0] += 1
                    for v in x.values():
                        walk(v)
                elif isinstance(x, list):
                    for v in x:
                        walk(v)
            walk(d)
            if cnt[0]:
                f.write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
                changed.append(f"data/market/{f.name}")
    return changed


def count_ai():
    n = {}
    for kind in ("china_explain", "video_explain"):
        n[kind] = sum(1 for v in (load(M / f"{kind}.json", {}).get("items") or {}).values() if v.get("genre") == "AI")
    return n


def run(dry=False, log=print):
    import china_explain
    cands, done = candidates()
    log(f"AI 신호 후보 {len(cands)}개 (이미 판정 {len(done)}개)")
    if dry or not cands:
        return count_ai()
    lock = china_explain.lock_wait()
    if not lock:
        log("잠금을 못 얻음 · 다음에")
        return count_ai()
    try:
        china_explain.git(REPO, "pull", "-q", "--rebase", "--autostash", "origin", "main")
        for k in range(0, len(cands), BATCH):
            part = cands[k:k + BATCH]
            try:
                got = ask([t for _, t in part])
            except Exception as e:  # noqa: BLE001
                log(f"  묶음 {k // BATCH + 1} 실패({type(e).__name__}) · 다음에 다시")
                continue
            for i, (key, _) in enumerate(part):
                if i in got:
                    done[key] = got[i]
            DONE.write_text(json.dumps(done, ensure_ascii=False), encoding="utf-8")  # 묶음마다 저장(끊겨도 이어감)
            log(f"  {min(k + BATCH, len(cands))}/{len(cands)} · AI {sum(1 for v in done.values() if v is True)}")
        changed = apply(done)
        if changed:
            china_explain.git(REPO, "add", "--", *changed)
            china_explain.git(REPO, "commit", "-q", "-m", f"market: 'AI' 장르 되짚기(AI {sum(1 for v in done.values() if v is True)}개 · 12-14)\n\nCo-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>")
            for _ in range(3):
                if china_explain.git(REPO, "push", "-q", "origin", "main").returncode == 0:
                    log("올림: " + ", ".join(changed))
                    break
                china_explain.git(REPO, "pull", "-q", "--rebase", "--autostash", "origin", "main")
    finally:
        lock.close()
    return count_ai()


if __name__ == "__main__":
    print(run(dry="--dry" in sys.argv))
