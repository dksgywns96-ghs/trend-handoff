#!/usr/bin/env python3
"""음원 분위기 꼬리표(1단계) · 맥 설명 작업(explain_job.py) 안에서 돈다.

- 입력: 대시보드 저장소 `data/trends.db` 의 음원 순위(kind='sound' · 읽기 전용)
        + 팀 레퍼런스 곡 `../팀_레퍼런스곡_2026-12-07.json`(git 밖 · 맥에만 있음 · 읽기만)
- 출력: 대시보드 저장소 `data/music_mood.json`
        {"version":1, "updated":날짜, "moods":[...], "songs":{곡키:{"mood":..,"team_match":..}}, "ids":{음원id:곡키}}
  곡키 = 정규화한 "제목 - 가수". 팀 곡 목록 · 재생목록 이름은 절대 넣지 않는다.
- 분위기 판단은 이 맥의 `claude -p`(추가 요금 없음 · Claude 사용량만). Apify · YouTube 검색은 쓰지 않는다.
- 이미 꼬리표(없음 포함)가 붙은 곡은 다시 묻지 않는다. 실패하면 기존 파일을 그대로 둔다.
"""
import argparse
import json
import re
import sqlite3
import subprocess
import sys
import tempfile
import unicodedata
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEAM = HERE.parent / "팀_레퍼런스곡_2026-12-07.json"
CLAUDE = "/opt/homebrew/bin/claude"
MODEL = "sonnet"
MOODS = ["creepy", "indie", "phonk", "jpop", "meme"]
BATCH = 60

TAIL = re.compile(r"\b(slowed|sped\s*up|speed\s*up|reverb|nightcore|remix|remastered|remaster|version|ver|edit|"
                  r"tiktok|official|audio|video|mv|lyrics?|instrumental|extended|mix|cover|bass\s*boosted)\b")
BRACKETS = re.compile(r"[\(\[\{【（「『<〈].*?[\)\]\}】）」』>〉]")


def norm(s):
    """대소문자 · 괄호 안 글 · slowed/sped up/remix 같은 꼬리 · 기호 · 공백 정리."""
    s = unicodedata.normalize("NFKC", s or "").lower()
    s = BRACKETS.sub(" ", s)
    s = re.sub(r"\b(feat|ft)\.?\s.*$", " ", s)
    s = TAIL.sub(" ", s)
    s = re.sub(r"[^\w\s]", " ", s)  # 다른 글자(일본어 · 한글)는 \w 라서 남는다
    return re.sub(r"\s+", " ", s).strip()


def song_key(title, artist):
    t, a = norm(title), norm(artist)
    return f"{t} - {a}" if a else t


def load_team():
    """팀 곡 → (정규화 제목, 정규화 가수 후보들) 목록. 결과 파일에는 넣지 않는다."""
    try:
        songs = json.loads(TEAM.read_text())["songs"]
    except (OSError, ValueError, KeyError):
        return [], []
    pairs = []
    for s in songs:
        raw = unicodedata.normalize("NFKC", s.get("title") or "")
        ch = norm(re.sub(r"\s*-\s*topic$", "", s.get("channel") or "", flags=re.I))
        parts = re.split(r"\s+[-–—]\s+", BRACKETS.sub(" ", raw), maxsplit=1)
        if len(parts) == 2:  # "가수 - 제목" 또는 "제목 - 가수"
            a, b = norm(parts[0]), norm(parts[1])
            pairs.append((b, {a, ch}))
            pairs.append((a, {b, ch}))
        else:
            pairs.append((norm(raw), {ch}))
    pairs = [(t, {x for x in arts if x}) for t, arts in pairs if len(t) >= 2]
    examples = {m: [s["title"][:60] for s in songs if s.get("mood") == m][:6] for m in MOODS}
    return pairs, examples


def team_match(title, artist, pairs):
    """제목이 정확히 같고 가수도 정확히 같을 때만 True. 애매하면 False."""
    t, a = norm(title), norm(artist)
    if not t or not a or t in ("original sound", "오리지널 사운드", "som original", "sonido original"):
        return False
    return any(t == pt and a in arts for pt, arts in pairs)


def sounds(repo):
    conn = sqlite3.connect(f"file:{repo / 'data' / 'trends.db'}?mode=ro", uri=True, timeout=10)
    rows = conn.execute("select external_id, title, extra from items where kind='sound' order by date desc").fetchall()
    conn.close()
    out = {}
    for eid, title, extra in rows:
        try:
            artist = (json.loads(extra or "{}") or {}).get("artist") or ""
        except ValueError:
            artist = ""
        out.setdefault(eid, (title or "", artist))
    return out


PROMPT = """너는 쇼츠 애니메이션 팀의 음악 담당이야. TikTok 인기 음원 각각을 아래 분위기 묶음 중 딱 하나로 나누거나, 어디에도 맞지 않으면 null 로 해.

묶음:
{moods}

규칙:
- 곡을 잘 알면 그 곡의 실제 분위기로 판단해. 모르면 제목 · 가수로 짐작하되 확신이 없으면 null.
- 크리스마스 캐럴 · 일반 팝 · 댄스 챌린지 곡처럼 묶음과 상관없으면 null.
- 답은 JSON 배열만: [{{"key": "...", "mood": "creepy|indie|phonk|jpop|meme|null"}}]  (key 는 그대로 돌려줘)

곡:
{items}
"""


def ask(batch, moods_txt):
    prompt = PROMPT.format(moods=moods_txt, items="\n".join(
        json.dumps({"key": k, "title": t, "artist": a}, ensure_ascii=False) for k, t, a in batch))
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
            return arr
    raise ValueError("claude 결과에서 JSON 을 찾지 못했어요.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=str(Path.home() / "trend-explain-repo"))
    ap.add_argument("--max", type=int, default=400, help="한 번에 새로 물을 곡 수 상한")
    args = ap.parse_args()
    repo = Path(args.repo)
    outp = repo / "data" / "music_mood.json"
    try:
        old = json.loads(outp.read_text())
    except (OSError, ValueError):
        old = {}
    cache = old.get("songs") or {}

    pairs, examples = load_team()
    if not pairs:
        print("음원 분위기: 팀 레퍼런스 곡 파일을 못 읽어서 건너뜀(기존 파일 그대로)")
        return 0
    try:
        team = json.loads(TEAM.read_text())["moods"]
        moods_txt = "\n".join(f"- {m}: {team[m]['name']} — {team[m]['desc']} · 예: {' / '.join(examples[m])}"
                              for m in MOODS)
    except (OSError, ValueError, KeyError):
        print("음원 분위기: 분위기 설명을 못 읽어서 건너뜀")
        return 0

    found = sounds(repo)
    ids, todo, seen = {}, [], set()
    for eid, (title, artist) in found.items():
        k = song_key(title, artist)
        if not k:
            continue
        ids[eid] = k
        if k not in cache and k not in seen:
            seen.add(k)
            todo.append((k, title, artist))
    todo = todo[:args.max]

    new, failed = {}, 0
    for i in range(0, len(todo), BATCH):
        batch = todo[i:i + BATCH]
        try:
            got = {x.get("key"): x.get("mood") for x in ask(batch, moods_txt) if isinstance(x, dict)}
        except Exception as e:  # noqa: BLE001  한 묶음이 실패해도 다음 실행 때 다시 묻는다
            failed += len(batch)
            print(f"음원 분위기: 묶음 실패 {type(e).__name__}")
            continue
        for k, _, _ in batch:
            if k in got:
                m = got[k]
                new[k] = m if m in MOODS else None

    songs = {}
    for eid, k in ids.items():
        title, artist = found[eid]
        prev = cache.get(k) or {}
        if k in new:
            mood = new[k]
        elif "mood" in prev:
            mood = prev["mood"]
        else:
            continue  # 아직 못 물은 곡은 다음 실행 때
        songs[k] = {"mood": mood, "team_match": team_match(title, artist, pairs)}
    for k, v in cache.items():  # 지난 순위에서 빠진 곡도 지우지 않는다
        songs.setdefault(k, {"mood": v.get("mood"), "team_match": bool(v.get("team_match"))})
    ids = {e: k for e, k in ids.items() if k in songs}
    ids.update({e: k for e, k in (old.get("ids") or {}).items() if e not in ids and k in songs})

    data = {"version": 1, "updated": date.today().isoformat(), "moods": MOODS,
            "songs": dict(sorted(songs.items())), "ids": dict(sorted(ids.items()))}
    if data["songs"] != old.get("songs") or data["ids"] != old.get("ids"):
        tmp = outp.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n")
        tmp.replace(outp)
    cnt = {m: sum(1 for v in songs.values() if v["mood"] == m) for m in MOODS}
    print(f"음원 분위기: 새로 {len(new)}곡 · 전체 {len(songs)}곡 · 꼬리표 {sum(cnt.values())}곡 "
          f"({' '.join(f'{m} {n}' for m, n in cnt.items())}) · 없음 {len(songs) - sum(cnt.values())} · "
          f"team_match {sum(v['team_match'] for v in songs.values())}" + (f" · 실패 {failed}곡(다음에 다시)" if failed else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
