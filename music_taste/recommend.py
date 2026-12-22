#!/usr/bin/env python3
"""🎵 음악 취향 추천 엔진(맥에서 하루 한 번 · 비용 0).

씨앗(우리 취향 곡) → 맥 `claude -p`(구독)로 '비슷한 곡' 고르기 → iTunes Search API(무료 · 키 없음)로 실제 곡 확인
→ 지금 유행(YouTube 차트 · TikTok 음원 · music_charts.json)과 겹치면 '유행 × 취향' → `out/recs.json`.

- 씨앗: 루트 `팀_레퍼런스곡_2026-12-07.json`(292곡) + `seeds_extra.json` + (있으면) 계정 추적의
  `account_tracker/data/tt_saved_music.json`(TikTok 저장 · 좋아요 음원) + 👍 받은 곡. 모두 읽기만.
- 씨앗 · 결과는 팀 자료라 맥 밖으로 평문으로 내보내지 않아요(밖에는 계정 추적이 암호화한 `data/music.enc` 만).
- Apify · YouTube API 는 부르지 않아요. YouTube 는 검색 주소만 만들어요.
- 실패해도 지난 결과(out/recs.json · cache/pool.json)는 지우지 않아요.

쓰는 법: python3 -B music_taste/recommend.py            (하루 실행 · 씨앗 묶음 몇 개만 새로 물음)
         python3 -B music_taste/recommend.py --all      (처음 · 모든 씨앗 묶음을 물음)
         python3 -B music_taste/recommend.py --no-ask   (claude 없이 점수 · 유행만 다시 계산)
"""
import argparse
import datetime as dt
import glob
import hashlib
import json
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
TEAM = ROOT / "팀_레퍼런스곡_2026-12-07.json"
PLAYLISTS = ROOT / "account_tracker" / "data" / "taste_playlists.json"  # 팀 YouTube 재생목록(맥 안 · 외부 업로드 금지)
PL_MOOD = {"펑크": "phonk", "힙합": "meme", "보컬로이드": "jpop", "jpop": "jpop", "horror_song": "creepy"}
EXTRA = HERE / "seeds_extra.json"
LEARN = ROOT / "account_tracker" / "data" / "music_refs.json"  # 🏠 학습 칸에 사용자가 넣은 곡(맥 안 · 외부 업로드 금지 · 12/16)
LEARN_GROUP = 6      # 새로 넣은 곡은 6곡씩 물어요(곡마다 비슷한 곡이 나오게)
LEARN_NEW_MAX = 4    # 한 회차에 먼저 묻는 새 묶음 수(넘치면 다음 회차)
LEARN_BONUS = 20     # 사용자가 직접 고른 곡과 닮음 = 가장 큰 가산(👍 15 · 핵심 6~10 보다 위)
TT_SAVED = ROOT / "account_tracker" / "data" / "tt_saved_music.json"
IG_SAVED = ROOT / "인스타_내저장_갱신"
TASTE_AUDIO = ROOT / "account_tracker" / "data" / "taste_audio.json"   # ★★ 취향 영상에 쓰인 음원(핵심 씨앗)
HISTORY = HERE / "cache" / "history.json"
FEEDBACK = HERE / "feedback.json"
CACHE = HERE / "cache"
OUT = HERE / "out" / "recs.json"
POOL = CACHE / "pool.json"
ITUNES = CACHE / "itunes.json"
STATE = CACHE / "state.json"
JUDGED = CACHE / "trend_judged.json"

CLAUDE = "/opt/homebrew/bin/claude"
MODEL = "sonnet"
MOODS = ["creepy", "indie", "phonk", "jpop", "meme"]
GROUP = 24          # 한 번에 보여 주는 씨앗 곡 수
PER_GROUP = 12      # 묶음마다 받을 추천 곡 수
DAILY_GROUPS = 3    # 하루 실행 때 새로 물을 묶음 수(돌아가며)
POOL_MAX = 600
OUT_MAX = 150
ITUNES_GAP = 3.2    # 초 · 분당 약 20회 안
UA = "ghs-music-taste/1.0"

TAIL = re.compile(r"\b(slowed|sped\s*up|speed\s*up|reverb|nightcore|remix|remastered|remaster|version|ver|edit|"
                  r"tiktok|official|audio|video|mv|lyrics?|instrumental|extended|mix|cover|bass\s*boosted|"
                  r"illustrated\s*song|music\s*video|full\s*album|complete)\b")
BRACKETS = re.compile(r"[\(\[\{【（「『<〈].*?[\)\]\}】）」』>〉]")
DASH = re.compile(r"\s+[-–—~|]\s+")


def log(msg):
    print(f"{dt.datetime.now():%H:%M:%S} {msg}", flush=True)


def norm(s):
    """대소문자 · 괄호 안 글 · slowed/remix 같은 꼬리 · 기호 · 공백 정리(키워드 music_mood 와 같은 규칙 + 몇 개)."""
    s = unicodedata.normalize("NFKC", s or "").lower()
    s = BRACKETS.sub(" ", s)
    s = re.sub(r"\b(feat|ft)\.?\s.*$", " ", s)
    s = TAIL.sub(" ", s)
    s = re.sub(r"[^\w\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def toks(s):
    return {t for t in norm(s).split() if len(t) > 1 or not t.isascii()}


def rec_id(title, artist):
    return hashlib.sha1(f"{norm(title)} - {norm(artist)}".encode()).hexdigest()[:12]


def jload(p, default):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def jsave(p, data):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(p)


# ───────────────────────── 씨앗 ─────────────────────────
def split_seed(title, channel):
    """'가수 - 제목' 꼴이면 나눠요. 채널 '… - Topic' 은 가수 이름."""
    raw = unicodedata.normalize("NFKC", title or "").strip()
    ch = re.sub(r"\s*-\s*topic$", "", channel or "", flags=re.I).strip()
    clean = re.sub(r"\s+", " ", BRACKETS.sub(" ", raw)).strip() or raw
    parts = DASH.split(clean, maxsplit=1)
    if len(parts) == 2:
        a, b = parts
        if norm(b) and norm(b) == norm(ch):
            return a.strip(), ch
        return b.strip(), a.strip()
    return clean, ch


PL_PARSE = CACHE / "playlist_parse.json"
PL_PROMPT = """아래는 YouTube 재생목록의 영상 제목과 올린 채널이야. 각 영상에서 '노래 이름'과 '가수(원곡 아티스트)'를 알려 줘.
규칙:
- 제목에서 가사/해석/자막/Slowed/Live/MV/Official 같은 꼬리표는 빼고, 노래 이름 · 가수만 공식 표기로.
- 채널이 '○○ - Topic' 이면 ○○ 가 가수. 팬이 올린 번역 · 가사 채널 이름은 가수가 아니야 — 제목이나 네가 아는 것으로 가수를 찾고, 정말 모르면 artist 는 빈 문자열.
- 노래가 아닌 영상(리뷰 · 인터뷰 등)이면 title 도 빈 문자열.
- 답은 JSON 배열만: [{{"id":"...","title":"...","artist":"..."}}]

영상:
{items}
"""


def parse_playlist(songs):
    """제목 · 채널 → (곡 · 가수). 영상마다 한 번만 claude 로 물어 cache/playlist_parse.json 에 기억(끊겨도 이어서 · 실패하면 단순 규칙)."""
    cache = jload(PL_PARSE, {})
    todo = [x for x in songs if x.get("video_id") and x["video_id"] not in cache]
    for i in range(0, len(todo), 40):
        part = todo[i:i + 40]
        rows = "\n".join(json.dumps({"id": x["video_id"], "title": x.get("title"), "channel": x.get("channel")},
                                      ensure_ascii=False) for x in part)
        try:
            got = {g.get("id"): g for g in claude_json(PL_PROMPT.format(items=rows)) if isinstance(g, dict)}
        except Exception as e:  # noqa: BLE001
            log(f"재생목록 제목 풀이 실패 {type(e).__name__}(단순 규칙으로 · 다음에 다시)")
            break
        for x in part:
            g = got.get(x["video_id"])
            if g is not None:
                cache[x["video_id"]] = {"title": str(g.get("title") or "").strip(), "artist": str(g.get("artist") or "").strip()}
        jsave(PL_PARSE, cache)
    return cache


def load_learn():
    """🏠 학습 칸에 넣은 곡(music_refs.json) → 레퍼런스. 파일이 없거나 못 읽으면 빈 목록. 새로 넣은 순."""
    d = jload(LEARN, [])
    rows = d if isinstance(d, list) else (d.get("items") or d.get("songs") or []) if isinstance(d, dict) else []
    rows = [r for r in rows if isinstance(r, dict) and str(r.get("title") or "").strip()]
    bare = []  # 가수 칸이 빈 것은 재생목록과 같은 방법으로 곡 · 가수를 풀어요(영상마다 한 번)
    for r in rows:
        if not str(r.get("artist") or "").strip():
            key = str(r.get("video_id") or "") or hashlib.sha1(str(r.get("url") or r["title"]).encode()).hexdigest()[:16]
            bare.append({"video_id": key, "title": r["title"], "channel": "", "_row": r})
    parsed = parse_playlist(bare) if bare else {}
    fixed = {id(b["_row"]): parsed.get(b["video_id"]) for b in bare}
    out = []
    for r in sorted(rows, key=lambda r: str(r.get("added_at") or ""), reverse=True):
        t, a = str(r["title"]).strip(), str(r.get("artist") or "").strip()
        if not a:
            pr = fixed.get(id(r))
            t, a = (pr["title"], pr["artist"]) if pr and pr.get("title") else split_seed(t, "")
        if not t or re.search(r"original sound|오리지널 사운드|원본 오디오|original audio", t, re.I):
            continue
        out.append({"title": t, "artist": a, "raw": str(r["title"]), "mood": None, "src": "learn_ref"})
    return out


def learn_key(s):
    return f"{norm(s['title'])} - {norm(s['artist'])}"


def load_seeds():
    seeds = load_learn()  # 맨 앞 = 같은 곡이 다른 출처에도 있으면 '넣어 준 곡'이 대표
    team = jload(TEAM, {})
    for s in team.get("songs") or []:
        t, a = split_seed(s.get("title"), s.get("channel"))
        seeds.append({"title": t, "artist": a, "raw": s.get("title") or "", "mood": s.get("mood"),
                      "src": s.get("source") or "youtube"})
    pls = jload(PLAYLISTS, {}).get("songs") or []  # 팀 재생목록(12/15) — 같은 곡이면 기존 씨앗에 '재생목록에도 있음' 표시만
    plp = parse_playlist(pls) if pls else {}
    for s in pls:
        pr = plp.get(s.get("video_id"))
        t, a = (pr["title"], pr["artist"]) if pr else split_seed(s.get("title"), s.get("channel"))
        if t:
            seeds.append({"title": t, "artist": a, "raw": s.get("title") or "", "mood": PL_MOOD.get(s.get("kind")),
                          "src": "playlist", "kind": s.get("kind")})
    ta = jload(TASTE_AUDIO, {})
    core = ta.get("items") if isinstance(ta, dict) and isinstance(ta.get("items"), list) else []
    if not core:
        walk_rows(ta, {}, core)  # 모양이 바뀌어도 title + artist 줄을 모두 줍기
    for r in core:
        t = str(r.get("title") or "").strip()
        if t and not re.search(r"original sound|오리지널 사운드|원본 오디오|original audio|som original|sonido original|оригінальний|оригинальн|オリジナル楽曲|原声|son original|suono originale", t, re.I):
            try:  # 무게 = 쓰인 영상 수 × 평균 ★(많이 · 높게 쓰인 곡일수록 앞 묶음 · 점수 더)
                w = float(r.get("n_videos") or 1) * float(r.get("stars_avg") or r.get("stars") or 2)
            except (TypeError, ValueError):
                w = 2.0
            seeds.append({"title": t, "artist": str(r.get("artist") or ""), "raw": t, "mood": None, "src": "taste_audio", "w": w})
    for f in (EXTRA, TT_SAVED):
        d = jload(f, {})
        for s in (d.get("songs") if isinstance(d, dict) else d) or []:
            if isinstance(s, dict) and s.get("title"):
                seeds.append({"title": s["title"], "artist": s.get("artist") or "", "raw": s["title"],
                              "mood": s.get("mood") if s.get("mood") in MOODS else None,
                              "src": s.get("source") or "tiktok_saved"})
    for f in sorted(glob.glob(str(IG_SAVED / "*.json"))):  # 비서가 읽는 인스타 새 저장(원본 오디오 빼고)
        for s in jload(f, {}).get("new") or []:
            au = str(s.get("audio") or "").strip() if isinstance(s, dict) else ""
            if not au or s.get("original_audio") or re.search(r"original audio|오리지널 오디오|원본 오디오", au, re.I):
                continue
            parts = [p.strip() for p in re.split(r"\s+[·•]\s+", au, maxsplit=1)]
            artist, title = (parts[0], parts[1]) if len(parts) == 2 else ("", parts[0])
            seeds.append({"title": title, "artist": artist, "raw": title, "mood": None, "src": "instagram_saved"})
    pool = jload(POOL, {}).get("items") or {}
    for rid, v in (fb_items()).items():   # 👍 받은 곡은 다음부터 씨앗
        if v.get("v") == "up" and rid in pool:
            p = pool[rid]
            seeds.append({"title": p["title"], "artist": p["artist"], "raw": p["title"], "mood": p.get("mood"),
                          "src": "feedback_up"})
    seen, out, by_title = {}, [], {}
    for s in seeds:
        k = (norm(s["title"]), norm(s["artist"]))
        if not k[0]:
            continue
        twin = seen.get(k)
        if not twin:  # 가수 칸이 비었거나 표기만 다른 같은 곡도 같은 곡으로
            for o in by_title.get(k[0], []):
                if not k[1] or not norm(o["artist"]) or art_match(s["artist"], {norm(o["artist"])}) or art_match(o["artist"], {k[1]}):
                    twin = o
                    break
        if not twin:
            seen[k] = s
            by_title.setdefault(k[0], []).append(s)
            out.append(s)
        elif s.get("src") == "playlist":
            twin["in_playlist"] = True  # 레퍼런스에도 재생목록에도 있는 곡
    return out


def seed_index(seeds):
    """씨앗과 같은 곡인지 보려고: 제목 낱말 묶음 → 가수 후보."""
    idx = {}
    for s in seeds:
        if s.get("src") == "feedback_up":  # 👍 곡은 물을 때만 씨앗 · 결과에서 빼지 않음
            continue
        for t in {norm(s["title"]), norm(s["raw"])} | {norm(x) for x in DASH.split(BRACKETS.sub(" ", s["raw"]))}:
            if len(t) >= 2:
                idx.setdefault(t, set()).update({norm(s["artist"])} - {""})
    return idx


def art_match(artist, arts):
    """가수 이름이 같은지(띄어쓰기 · 채널 이름 차이 허용: 'JackStauber' = 'Jack Stauber')."""
    a = toks(artist)
    ca = norm(artist).replace(" ", "")
    for x in arts:
        cx = x.replace(" ", "")
        if a & set(x.split()) or (len(ca) >= 3 and len(cx) >= 3 and (ca in cx or cx in ca)):
            return True
    return False


def is_seed(title, artist, idx):
    t = norm(title)
    if t not in idx:
        return False
    arts = idx[t]
    return not arts or not toks(artist) or art_match(artist, arts)


def fb_items():
    d = jload(FEEDBACK, {})
    return d.get("items") or {} if isinstance(d, dict) else {}


def groups(seeds):
    """분위기별로 GROUP 곡씩. 분위기 없는 곡은 'mixed'."""
    out = []
    core = sorted([s for s in seeds if s.get("src") == "taste_audio"], key=lambda s: -s.get("w", 0))
    out += [("core", core[i:i + GROUP]) for i in range(0, len(core), GROUP)]
    learn = [s for s in seeds if s.get("src") == "learn_ref"]
    out += [("learn", learn[i:i + LEARN_GROUP]) for i in range(0, len(learn), LEARN_GROUP)]
    seeds = [s for s in seeds if s.get("src") not in ("taste_audio", "learn_ref")]
    for m in MOODS + [None]:
        ss = [s for s in seeds if s.get("mood") == m]
        chunks = [ss[i:i + GROUP] for i in range(0, len(ss), GROUP)]
        if len(chunks) > 1 and len(chunks[-1]) < 8:  # 너무 작은 끝 묶음은 앞 묶음에 붙임
            chunks[-2] += chunks.pop()
        out += [(m or "mixed", c) for c in chunks]
    return out


# ───────────────────────── claude -p ─────────────────────────
def claude_json(prompt):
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
            return [x for x in arr if isinstance(x, dict)]
    raise ValueError("claude 결과에서 JSON 을 찾지 못했어요.")


TEAM_CTX = """우리 팀: 로블록스 · 게임 IP(Poppy Playtime · FNAF 등) 2차창작 애니메이션 쇼츠를 만드는 채널(YouTube · TikTok · Instagram).
쓰는 음악 분위기 묶음:
- creepy: 공포 · 기괴(옛 노래 · 자장가 뒤틀기 반전, 드림코어 · 리미널, slowed+reverb 공포 브금)
- indie: 감성 인디 · 발라드(베드룸팝 · 재즈 발라드) — 감성 · 반전 스토리
- phonk: 펑크 · 폰크 · 비트(브라질 펑크 montagem · 저지클럽 · 타입비트) — 쇼츠 템포
- jpop: 보컬로이드 · J-pop · 게임/애니 OST · 시티팝
- meme: 힙합 · 밈 사운드"""

REC_PROMPT = TEAM_CTX + """

아래는 우리가 실제로 영상에 쓴(좋아하는) 곡들이야(묶음: {mood}). 유튜브 추천 알고리즘처럼,
이 곡들을 좋아하는 사람이 좋아할 '비슷한 곡'을 {n}곡 골라 줘.
예: Jack Stauber 를 좋아하면 → Porter Robinson 'Goodbye To A World', The Caretaker 'Libet's Delay' 처럼
분위기 · 감정선 · 사운드 질감이 닮았지만 듣는 사람이 아직 모를 수 있는 곡.

규칙:
- 아래 목록에 이미 있는 곡은 빼. 같은 가수 곡은 최대 1곡. 목록에 없는 가수를 절반 이상.
- 실제로 발매된 곡만(음원 사이트에서 찾을 수 있게). 제목 · 가수는 공식 표기 그대로(번역하지 마).
- 너무 유명한 곡만 고르지 말고, 숨은 곡과 지금 쇼츠에서 쓰이는 곡을 섞어.
- because: 가장 닮은 씨앗 번호 1~3개(예 ["s3","s7"]).
- why: 왜 닮았는지 한국어 한 줄(40자 안팎).
- mood: creepy|indie|phonk|jpop|meme 중 하나. sim: 씨앗과 닮은 정도 1~5.
- country: 가수가 주로 활동하는 나라 코드 US|JP|BR|ID|KR|OTHER 중 하나.
- 답은 JSON 배열만: [{{"title":"...","artist":"...","because":["s1"],"why":"...","mood":"...","sim":4,"country":"US"}}]

씨앗:
{seeds}
"""

TREND_PROMPT = TEAM_CTX + """

아래는 지금 YouTube · TikTok · Instagram 에서 유행하는 음원이야. 이 중 우리 취향(아래 씨앗 예시)과 맞고
2차창작 애니메이션 쇼츠에 어울리는 곡만 골라 줘. 일반 팝 · 댄스 챌린지 곡 · 라이브 영상처럼 안 맞으면 빼.

규칙:
- key 는 그대로 돌려줘. 맞는 곡만 답에 넣어(안 맞으면 빼기).
- because: 닮은 씨앗 번호 0~3개. why: 왜 우리 취향 · 2차창작 애니메이션에 맞는지 한국어 한 줄. mood: creepy|indie|phonk|jpop|meme. sim: 1~5.
- country: 가수가 주로 활동하는 나라 코드 US|JP|BR|ID|KR|OTHER 중 하나.
- 답은 JSON 배열만: [{{"key":"...","because":["s2"],"why":"...","mood":"...","sim":3,"country":"US"}}]

씨앗 예시:
{seeds}

유행 음원:
{items}
"""


EXPLORE = [
    ("us", "미국 가수의 인디 · 베드룸팝 · 로파이 · 쇼츠에서 쓰이는 곡(영어권 숨은 곡 위주)"),
    ("jp", "일본 가수의 J-rock · 시티팝 · 보컬로이드 · 우타이테 · 애니 쇼츠에서 쓰이는 곡"),
    ("br", "브라질 가수의 브라질 펑크(montagem) · 브라질 인디 · MPB · 보사노바 · 쇼츠에서 쓰이는 곡"),
    ("id", "인도네시아 가수의 인디 · 포크 · 팝 · 틱톡 · 쇼츠에서 쓰이는 곡"),
    ("kr", "한국 인디 · K-OST · 한국 밴드(혁오 · 검정치마 결)"),
    ("anime", "일본 애니 OST · 보컬로이드 · 우타이테"),
    ("game", "게임 OST(인디 게임 · 공포 게임 · 로블록스 · 마인크래프트 결)"),
    ("meme", "쇼츠 · 틱톡 밈 사운드의 원곡(밈으로 쓰인 원래 곡)"),
    ("oldies", "1920~1970년대 올디스 · 재즈 · 크루너(공포 반전용 옛 노래)"),
    ("genre", "씨앗에 거의 없는 장르(앰비언트 · 포스트록 · 라틴 · 클래식 소품 · 칩튠)"),
]

EXPLORE_PROMPT = TEAM_CTX + """

우리 씨앗 곡(아래 예시)은 영어 인디 · 공포 브금 쪽으로 기울어 있어. 음원 다양성을 넓히려고 해.
'{lane}' 안에서 우리 취향 · 2차창작 애니메이션 쇼츠에 어울릴 곡을 {n}곡 골라 줘.

규칙:
- 아래 씨앗 목록에 있는 곡은 빼. 같은 가수 곡은 1곡만. 실제로 발매된 곡만 · 제목 · 가수는 공식 표기 그대로.
- because: 분위기가 닮은 씨앗 번호 0~2개. why: 한국어 한 줄. mood: creepy|indie|phonk|jpop|meme. sim: 1~5.
- country: 가수가 주로 활동하는 나라 코드 US|JP|BR|ID|KR|OTHER 중 하나.
- 답은 JSON 배열만: [{{"title":"...","artist":"...","because":["s1"],"why":"...","mood":"...","sim":3,"country":"US"}}]

씨앗 예시:
{seeds}
"""


def ask_explore(lane, desc, sample):
    arr = claude_json(EXPLORE_PROMPT.format(lane=desc, n=8, seeds=seed_lines(sample)))
    out = []
    for x in arr:
        t, a = str(x.get("title") or "").strip(), str(x.get("artist") or "").strip()
        if t and a:
            out.append({"title": t, "artist": a, "because": map_because(x.get("because"), sample),
                        "why": str(x.get("why") or "")[:120], "use": str(x.get("use") or "")[:120],
                        "mood": x.get("mood") if x.get("mood") in MOODS else None,
                        "sim": int(x["sim"]) if str(x.get("sim") or "").isdigit() else 3, "lane": lane,
                        "country": norm_country(x.get("country"), lane)})
    return out


def seed_lines(ss):
    return "\n".join(f"s{i}: {s['title']} — {s['artist'] or '?'}" for i, s in enumerate(ss))


COUNTRIES = ("US", "JP", "BR", "ID", "KR")


def norm_country(v, lane):
    """가수 나라 코드 — 모르면 None(나중에 보강) · 'OTHER' 는 그대로."""
    v = str(v or "").strip().upper()
    if v in COUNTRIES or v == "OTHER":
        return v
    return {"us": "US", "jp": "JP", "br": "BR", "id": "ID", "kr": "KR"}.get(lane or "")


COUNTRY_PROMPT = TEAM_CTX + """

아래 곡들의 가수가 주로 활동하는 나라를 US|JP|BR|ID|KR|OTHER 중 하나로 골라 줘(모르면 OTHER).
답은 JSON 배열만: [{{"id":"...","country":"US"}}]

{items}
"""


def fill_country(pool, max_batches=6):
    """나라 칸이 빈 곡의 나라를 채움(한글 · 가나는 바로 · 나머지는 claude 한 번에 50곡 · 외부 호출 0)."""
    todo = []
    for x in pool.values():
        if x.get("country"):
            continue
        both = f"{x['title']} {x['artist']}"
        if re.search(r"[가-힣]", both):
            x["country"] = "KR"
        elif re.search(r"[ぁ-んァ-ン]", both):
            x["country"] = "JP"
        else:
            todo.append(x)
    todo.sort(key=lambda x: x.get("score", 0), reverse=True)
    n = 0
    for i in range(0, min(len(todo), 50 * max_batches), 50):
        part = todo[i:i + 50]
        rows = "\n".join(json.dumps({"id": x["id"], "title": x["title"], "artist": x["artist"]}, ensure_ascii=False) for x in part)
        try:
            got = {g.get("id"): g.get("country") for g in claude_json(COUNTRY_PROMPT.format(items=rows))}
        except Exception as e:  # noqa: BLE001
            log(f"나라 채우기 실패 {type(e).__name__}(다음에 다시)")
            continue
        for x in part:
            c = norm_country(got.get(x["id"]), None)
            if c:
                x["country"] = c
                n += 1
    return n


def map_because(bec, ss):
    out = []
    for b in bec or []:
        m = re.match(r"s?(\d+)$", str(b).strip())
        if m and int(m.group(1)) < len(ss):
            s = ss[int(m.group(1))]
            item = {"title": s["title"], "artist": s["artist"]}
            if s.get("src") == "taste_audio":
                item["core"] = True  # 우리 취향 영상에 쓰인 곡
                item["w"] = round(s.get("w", 2.0), 1)
            if s.get("src") == "learn_ref":
                item["learn"] = True  # 🏠 학습 칸에 넣어 준 곡
            if item not in out:
                out.append(item)
    return out[:3]


def ask_group(mood, ss):
    arr = claude_json(REC_PROMPT.format(mood=mood, n=PER_GROUP, seeds=seed_lines(ss)))
    out = []
    for x in arr:
        t, a = str(x.get("title") or "").strip(), str(x.get("artist") or "").strip()
        if not t or not a:
            continue
        bec = map_because(x.get("because"), ss)
        if mood == "learn" and not bec and len(ss) == 1:
            bec = map_because(["s0"], ss)
        out.append({"title": t, "artist": a, "because": bec,
                    "why": str(x.get("why") or "")[:120], "use": str(x.get("use") or "")[:120],
                    "mood": x.get("mood") if x.get("mood") in MOODS else (mood if mood in MOODS else None),
                    "sim": max(1, min(5, int(x.get("sim") or 3))) if str(x.get("sim") or "3").isdigit() else 3,
                    "country": norm_country(x.get("country"), None)})
    return out


# ───────────────────────── iTunes ─────────────────────────
_last = [0.0]


def itunes_search(term, country):
    wait = ITUNES_GAP - (time.time() - _last[0])
    if wait > 0:
        time.sleep(wait)
    url = "https://itunes.apple.com/search?" + urllib.parse.urlencode(
        {"term": term, "entity": "song", "limit": 10, "country": country})
    for attempt in range(3):
        _last[0] = time.time()
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=20) as r:
                return json.loads(r.read().decode("utf-8")).get("results") or []
        except urllib.error.HTTPError as e:
            if e.code in (403, 429):
                time.sleep(30 * (attempt + 1))
                continue
            return None
        except (OSError, ValueError):
            time.sleep(5)
    return None


def match_score(t, a, r):
    rt, ra = toks(r.get("trackName")), toks(r.get("artistName"))
    ct, ca = toks(t), toks(a)
    if not ct or not rt:
        return 0
    tt = len(ct & rt) / max(len(ct), 1)
    if norm(t) == norm(r.get("trackName")):
        tt = 1.2
    at = 1 if not ca else len(ca & ra) / max(len(ca), 1)
    if tt < 0.6 or at < 0.5:
        return 0
    bad = 0.15 if re.search(r"remix|live|karaoke|instrumental|cover", (r.get("trackName") or "").lower()) \
        and not re.search(r"remix|live|instrumental|cover", t.lower()) else 0
    return tt + at - bad


def itunes_find(t, a, mood, cache, country=None):
    key = f"{norm(t)} - {norm(a)}"
    hit = cache.get(key)
    if hit and (hit.get("ok") or hit.get("at", "") >= (dt.date.today() - dt.timedelta(days=14)).isoformat()):
        return hit if hit.get("ok") else None
    both = f"{t} {a}"
    if country in ("BR", "ID") and not re.search(r"[가-힣ぁ-んァ-ン]", both):
        countries = [country, "US"]
    elif re.search(r"[가-힣]", both):
        countries = ["KR", "US"]
    elif mood == "jpop" or re.search(r"[ぁ-んァ-ン一-龥]", both):
        countries = ["JP", "US"]
    else:
        countries = ["US", "KR"]
    best, best_s, failed = None, 0, False
    for c in countries:
        res = itunes_search(f"{a} {t}".strip(), c)
        if res is None:
            failed = True
            continue
        for r in res:
            s = match_score(t, a, r)
            if s > best_s:
                best, best_s = r, s
        if best:
            break
    if failed and not best:
        return None  # 네트워크 문제는 기록하지 않고 다음에 다시
    if not best:
        cache[key] = {"ok": False, "at": dt.date.today().isoformat()}
        return None
    art = (best.get("artworkUrl100") or "").replace("100x100bb", "600x600bb")
    cache[key] = {"ok": True, "at": dt.date.today().isoformat(), "title": best.get("trackName"),
                  "artist": best.get("artistName"), "cover": art, "preview": best.get("previewUrl"),
                  "itunes_url": (best.get("trackViewUrl") or "").split("&uo=")[0],
                  "genre": best.get("primaryGenreName"), "year": (best.get("releaseDate") or "")[:4]}
    return cache[key]


# ───────────────────────── 지금 유행 ─────────────────────────
def repo_dir():
    r = Path.home() / "trend-explain-repo"
    return r if (r / "data").is_dir() else ROOT


GRADE_THIRD = re.compile(r"kworb|metricool|apify|tokchart|spytrend|buzzlytics|vosscore|chartslist|hypeauditor", re.I)


def source_of(platform, chart, src=""):
    """유행 출처 이름 · 등급(공식 · 공식 협업 · 제3자). 모르는 곳은 '제3자'(부풀리지 않음)."""
    p, c, s = (platform or "").lower(), (chart or "").lower(), (src or "").lower()
    key = f"{p} {c} {s}"
    if GRADE_THIRD.search(key):
        name = "Spotify 차트(kworb 집계)" if "kworb" in key or p == "spotify" else (src or p or "바깥 집계")
        return name, "제3자"
    if "billboard" in key:
        return "TikTok Billboard Top 50", "공식 협업"
    if p == "youtube" and c in ("shorts_songs", "songs"):
        return "YouTube 차트", "공식"
    if p == "youtube" and c == "music_videos":
        return "YouTube 인기 음악 영상(YouTube 인기 목록)", "공식"
    if p == "tiktok" and c in ("sounds", "sound"):
        return "TikTok 인기 음원(Apify 수집)", "제3자"
    if "creative" in key:
        return "TikTok Creative Center", "공식"
    if p in ("apple", "apple_music", "applemusic") or "apple" in s:
        return "Apple Music 공식 차트(RSS)", "공식"
    if p == "spotify":
        return "Spotify 차트(kworb 집계)", "제3자"
    if "shazam" in key:
        return "Shazam 차트", "공식"
    if p == "instagram" and "creators" in key:
        return "Instagram @creators", "공식"
    return (src or p or "바깥 자료"), "제3자"


def walk_rows(obj, ctx, out):
    """music_charts.json 모양이 바뀌어도 읽게: title + artist 가 있는 dict 를 모두 줍기."""
    if isinstance(obj, dict):
        c = dict(ctx)
        for k in ("platform", "source", "src", "trust", "chart", "country", "region", "period"):
            if isinstance(obj.get(k), str):
                c[k] = obj[k]
        if (obj.get("title") or obj.get("track")) and ("artist" in obj or "author" in obj):
            out.append({"title": obj.get("title") or obj.get("track"), "artist": obj.get("artist") or obj.get("author") or "",
                        "platform": c.get("platform") or c.get("source") or "?", "chart": c.get("chart"),
                        "country": c.get("country") or c.get("region"), "rank": obj.get("rank"),
                        "src": c.get("source") or c.get("src"), "trust": c.get("trust"), "hit": obj.get("hit_score"),
                        "cover": obj.get("cover") or obj.get("thumb"), "url": obj.get("url")})
        for k, v in obj.items():
            if isinstance(v, (dict, list)):
                walk_rows(v, {**c, "platform": c.get("platform") or (k if k in ("youtube", "tiktok", "instagram") else None)}, out)
    elif isinstance(obj, list):
        for v in obj:
            walk_rows(v, ctx, out)


MISSED_SRC = "바깥 차트 여러 곳(놓친 인기곡)"


def load_missed():
    """키워드의 data/market/recall_music.json missed_top = 바깥 차트 여러 곳에 있는데 우리 음원 목록에 없는 곡(12/14 승인 · 후보로 편입)."""
    d = jload(repo_dir() / "data" / "market" / "recall_music.json", {})
    out = []
    for m in d.get("missed_top") or []:
        t, a = str(m.get("title") or "").strip(), str(m.get("artist") or "").strip()
        if t:
            out.append({"id": rec_id(t, a), "title": t, "artist": a, "charts": int(m.get("charts") or 0),
                        "best_rank": m.get("best_rank")})
    return out


def load_trending():
    repo = repo_dir()
    rows = []
    for m in load_missed():
        rows.append({"title": m["title"], "artist": m["artist"], "platform": "recall", "chart": "missed_top",
                     "country": None, "rank": m["best_rank"], "src": MISSED_SRC})
    mc = repo / "data" / "market" / "music_charts.json"
    if mc.exists():
        walk_rows(jload(mc, {}), {}, rows)
    for f in sorted(glob.glob(str(ROOT / "market_ext" / "music_trial_*.json")))[-1:]:  # 비서 시험 읽기(공식 집계 출처)
        walk_rows(jload(f, {}), {}, rows)
    yc = sorted(glob.glob(str(repo / "data" / "market" / "ytcharts_*.json")))
    if yc:
        for ch in jload(yc[-1], {}).get("charts") or []:
            for r in ch.get("rows") or []:
                rows.append({"title": r.get("title"), "artist": r.get("artist") or "", "platform": "youtube",
                             "chart": ch.get("chart"), "country": ch.get("country"), "rank": r.get("rank"),
                             "cover": r.get("cover"), "url": r.get("url")})
    db = repo / "data" / "trends.db"
    if db.exists():
        since = (dt.date.today() - dt.timedelta(days=21)).isoformat()
        try:
            conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=10)
            q = ("select title, region, min(rank), extra from items where platform='tiktok' and kind='sound' "
                 "and date>=? group by external_id, region")
            for title, region, rank, extra in conn.execute(q, (since,)):
                try:
                    ex = json.loads(extra or "{}")
                except ValueError:
                    ex = {}
                rows.append({"title": title, "artist": ex.get("artist") or "", "platform": "tiktok",
                             "chart": "sound", "country": region, "rank": rank, "cover": ex.get("cover")})
            conn.close()
        except sqlite3.Error as e:
            log(f"유행: trends.db 읽기 실패 {type(e).__name__}")
    rows = [r for r in rows if r.get("title") and norm(r["title"]) not in ("original sound", "오리지널 사운드", "")]
    return rows


def chart_rows(top=20):
    """① 인기 음원: music_charts.json 이 있으면 그 id 그대로, 없으면 같은 규칙(rec_id)으로 ytcharts · TikTok 음원."""
    repo = repo_dir()
    mc = jload(repo / "data" / "market" / "music_charts.json", {})
    rows = []
    for ch in mc.get("charts") or []:
        for r in ch.get("rows") or []:
            if (r.get("rank") or 99) <= top and r.get("title"):
                rows.append({"id": r.get("id") or rec_id(r["title"], r.get("artist") or ""), "title": r["title"],
                             "artist": r.get("artist") or "", "itunes_url": r.get("itunes_url"),
                             "verified": bool(r.get("itunes_url")), "year": r.get("year"), "genre": r.get("genre"),
                             "from_chart": True, "trending": [dict(zip(("source", "grade"), (source_of(ch.get("platform"), ch.get("chart"), ch.get("src") or "")[0],
                                                                                              ch.get("trust") or source_of(ch.get("platform"), ch.get("chart"), ch.get("src") or "")[1])),
                                                                   platform=ch.get("platform"), chart=ch.get("chart"),
                                                                   country=ch.get("country"), rank=r.get("rank"))]})
    if not rows:
        for r in load_trending():
            if (r.get("rank") or 99) <= top:
                rows.append({"id": rec_id(r["title"], r["artist"]), "title": r["title"], "artist": r["artist"],
                             "itunes_url": None, "verified": False, "from_chart": True,
                             "trending": [dict(zip(("source", "grade"), source_of(r["platform"], r.get("chart"), r.get("src") or "")),
                                               **{k: r.get(k) for k in ("platform", "chart", "country", "rank")})]})
    out = {}
    for r in rows:  # 같은 곡은 한 줄 · 나온 곳은 모아 둠
        if r["id"] in out:
            out[r["id"]]["trending"] += [t for t in r["trending"] if t not in out[r["id"]]["trending"]]
        else:
            out[r["id"]] = r
    return list(out.values())


def trend_tags(title, artist, trend_idx):
    t = norm(title)
    out = []
    for r in trend_idx.get(t, []):
        ra = toks(r["artist"])
        if not ra or not toks(artist) or ra & toks(artist):
            chart = "sounds" if r.get("chart") == "sound" else r.get("chart")
            name, grade = source_of(r["platform"], chart, r.get("src") or "")
            grade = r.get("trust") or grade  # 키워드 music_charts 의 등급(trust)이 있으면 그것을 씀
            tag = {"platform": r["platform"], "chart": chart, "country": r.get("country"), "rank": r.get("rank"),
                   "source": name, "grade": grade}
            if isinstance(r.get("hit"), (int, float)):
                tag["hit_score"] = r["hit"]
            if not any((t["platform"], t["chart"], t["country"]) == (tag["platform"], tag["chart"], tag["country"]) for t in out):
                out.append(tag)
    return out


# ───────────────────────── 점수 · 결과 ─────────────────────────
FILL_PROMPT = TEAM_CTX + """

아래 곡마다 빈 why 를 채워 줘. why = 왜 우리 취향 · 2차창작 애니메이션 쇼츠에 맞는지 한국어 한 줄.
곡을 잘 모르면 제목 · 가수 · 분위기로 짐작하되 지어낸 사실(차트 · 수상)은 쓰지 마.
답은 JSON 배열만: [{{"id":"...","why":"..."}}]

곡:
{items}
"""


def fill_missing(items, pool):
    """'왜 2차창작에 맞나'(use) · why 가 빈 곡을 채움(빈 줄 0 목표 · 모음에도 저장)."""
    todo = [x for x in items if not (x.get("why") or "").strip()]  # '2차창작 쓰임'(use)은 만들지 않음(사용자 12/8)
    for i in range(0, len(todo), 30):
        part = todo[i:i + 30]
        rows = "\n".join(json.dumps({"id": x["id"], "title": x["title"], "artist": x["artist"], "mood": x.get("mood"),
                                      "why": x.get("why") or "", "use": x.get("use") or ""}, ensure_ascii=False) for x in part)
        try:
            got = {g.get("id"): g for g in claude_json(FILL_PROMPT.format(items=rows))}
        except Exception as e:  # noqa: BLE001
            log(f"빈 칸 채우기 실패 {type(e).__name__}(다음에 다시)")
            continue
        for x in part:
            g = got.get(x["id"]) or {}
            for k in ("why",):
                if not (x.get(k) or "").strip() and (g.get(k) or "").strip():
                    x[k] = str(g[k])[:120]
                    if x["id"] in pool:
                        pool[x["id"]][k] = x[k]
    return len(todo)


def diversity(show, today):
    """분위기 쏠림 · 매일 같은 곡 반복률(위 30곡 기준 · 어제와 비교)."""
    hist = jload(HISTORY, {})
    top = [x["id"] for x in show[:30]]
    prev_days = sorted(d for d in hist if d < today)
    prev = set(hist[prev_days[-1]]) if prev_days else set()
    hist[today] = top
    for d in sorted(hist)[:-14]:
        del hist[d]
    jsave(HISTORY, hist)
    share = lambda xs: {m: round(sum(1 for x in xs if x.get("mood") == m) / max(len(xs), 1), 2) for m in MOODS}
    return {"mood_share_all": share(show), "mood_share_top30": share(show[:30]),
            "top30_repeat": round(len(prev & set(top)) / len(top), 2) if prev and top else None,
            "new_today": sum(1 for x in show if x.get("first_seen") == today),
            "new_artist": sum(1 for x in show if x.get("new_artist")),
            "lanes": {k: sum(1 for x in show if x.get("lane") == k) for k, _ in EXPLORE},
            "country_all": {c: sum(1 for x in show if (x.get("country") or "?") == c) for c in (*COUNTRIES, "OTHER", "?")},
            "country_top30": {c: sum(1 for x in show[:30] if (x.get("country") or "?") == c) for c in (*COUNTRIES, "OTHER", "?")},
            "why_filled": sum(1 for x in show if (x.get("why") or "").strip()),
            "vids3": sum(1 for x in show if len(x.get("vids") or []) >= 3)}


def score(item, fb):
    s = item.get("sim", 3) * 14 + min(len(item.get("because") or []), 3) * 3
    if item.get("trending"):
        s += 10 + min(int(max([t.get("hit_score") or 0 for t in item["trending"]]) // 20), 5)  # 여러 곳 · 높은 순위면 최대 +5
    cw = max([b.get("w", 2.0) for b in item.get("because") or [] if b.get("core")] or [0])
    if cw:
        s += 6 + min(int(cw // 3), 4)  # 핵심 씨앗 +6 · 무게(영상 수 × ★) 클수록 최대 +4
    if any(b.get("learn") for b in item.get("because") or []):
        s += LEARN_BONUS
    if item.get("new_artist"):
        s += 3
    if item.get("first_seen", "") >= (dt.date.today() - dt.timedelta(days=2)).isoformat():
        s += 4  # 새 곡이 위로(매일 같은 곡만 보이는 쏠림 줄이기)
    if item.get("lane") == "meme":
        s += 10  # 밈 칸 유지(12/14 +4→+7 · 12/15 위 30곡에서 또 0% 라 +10)
    s += {"US": 5, "JP": 5, "BR": 5, "ID": 5, "KR": 4}.get(item.get("country"), 0)  # 12/14 사용자 지시: US · JP · BR · ID 를 한국보다 더
    if fb == "up":
        s += 15
    return min(100, int(s))


REGION_MIN = {"ID": 8, "BR": 10}   # 150곡 안 최소 곡 수(12/14 사용자 지시: 인도네시아 · 브라질 비중 높이기)
REGION_TOP30 = {"ID": 2, "BR": 3}  # 위 30곡 안 최소 곡 수


def region_quota(show, rest):
    """뽑힌 곡에 ID · BR 이 너무 적으면, 모음에서 점수 높은 그 나라 곡을 끌어올림(외부 호출 0 · 순서만 바꿈)."""
    moved = {}
    show = list(show)
    rest = list(rest)
    for c, need in REGION_MIN.items():
        have = sum(1 for x in show if x.get("country") == c)
        pool_c = [x for x in rest if x.get("country") == c]
        while have < need and pool_c:
            cand = pool_c.pop(0)
            # 맨 아래에서부터 'OTHER · US · KR' 중 👍 아닌 곡 하나를 내보냄
            for i in range(len(show) - 1, 29, -1):
                if show[i].get("country") not in REGION_MIN and show[i].get("feedback") != "up":
                    rest.append(show[i])
                    show[i] = cand
                    have += 1
                    moved[c] = moved.get(c, 0) + 1
                    break
            else:
                break
    for c, need in REGION_TOP30.items():  # 위 30곡에 최소 몇 곡: 150 안의 그 나라 곡 중 가장 위의 것을 30 안으로
        have = sum(1 for x in show[:30] if x.get("country") == c)
        lower = [i for i in range(30, len(show)) if show[i].get("country") == c]
        slot = 29
        while have < need and lower:
            j = lower.pop(0)
            while slot >= 0 and show[slot].get("country") in REGION_MIN:
                slot -= 1
            if slot < 0:
                break
            show[slot], show[j] = show[j], show[slot]
            have += 1
            slot -= 1
            moved["top30_" + c] = moved.get("top30_" + c, 0) + 1
    return show, moved


def learn_why(x):
    """넣어 준 곡과 닮은 줄은 why 앞에 '넣어 준 「곡명」과 닮음'(출력에만 · 모음의 why 는 그대로)."""
    b = next((b for b in x.get("because") or [] if b.get("learn")), None)
    why = x.get("why")
    if not b:
        return why
    head = f"넣어 준 「{b['title']}」과 닮음"
    return f"{head} · {why}" if (why or "").strip() else head


def yt_search(title, artist):
    return "https://www.youtube.com/results?" + urllib.parse.urlencode({"search_query": f"{artist} {title}".strip()})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true", help="모든 씨앗 묶음을 물어요(처음 한 번)")
    ap.add_argument("--groups", type=int, default=DAILY_GROUPS)
    ap.add_argument("--no-ask", action="store_true", help="claude 를 부르지 않고 다시 계산만")
    ap.add_argument("--no-yt", action="store_true", help="새 곡 YouTube 영상 찾기(yt_video.py)를 건너뜀")
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--chart-top", type=int, default=100, help="① 인기 음원 정보 칸을 만들 순위(기본 100 = 화면에 보이는 전부 · 12/14에 20 에서 올림)")
    ap.add_argument("--chart-new", type=int, default=300, help="한 번에 새로 조사할 인기 음원 곡 수")
    ap.add_argument("--judge-max", type=int, default=400, help="한 번에 취향 판정할 유행 곡 수")
    a = ap.parse_args()

    seeds = load_seeds()
    if len(seeds) < 10:
        log("씨앗 파일을 못 읽어서 멈춰요(지난 결과 그대로).")
        return 1
    sidx = seed_index(seeds)
    seed_artists = set()
    for s in seeds:
        seed_artists |= {norm(s["artist"])} - {""}
    gs = groups(seeds)
    pool_d = jload(POOL, {})
    pool = pool_d.get("items") or {}
    icache = jload(ITUNES, {})
    state = jload(STATE, {})
    judged = jload(JUDGED, {})
    fb = fb_items()
    today = dt.date.today().isoformat()

    # 1) 씨앗 묶음 → 비슷한 곡
    cands, failed = [], 0
    if not a.no_ask:
        start = int(state.get("next_group", 0)) % max(len(gs), 1)
        rot = [g for g in gs if g[0] != "core"]
        cores = [g for g in gs if g[0] == "core"][:5]  # 핵심 씨앗(우리 취향 영상 음원)은 매일 물음
        start %= max(len(rot), 1)
        asked = set(state.get("learn_asked") or [])
        fresh = [s for s in seeds if s.get("src") == "learn_ref" and learn_key(s) not in asked]
        first = [("learn", fresh[i:i + LEARN_GROUP]) for i in range(0, len(fresh), LEARN_GROUP)][:LEARN_NEW_MAX]
        if first:
            log(f"새로 넣어 준 곡 {len(fresh)}곡 · 묶음 {len(first)}개를 먼저 물어요")
        turn = [rot[(start + i) % len(rot)] for i in range(min(a.groups, len(rot)))]
        firstk = {learn_key(s) for _, ss in first for s in ss}
        turn = [g for g in turn if not (g[0] == "learn" and any(learn_key(s) in firstk for s in g[1]))]
        pick = gs if a.all else first + cores + turn
        log(f"씨앗 {len(seeds)}곡 · 묶음 {len(gs)}개 중 {len(pick)}개를 물어요")
        sample = [s for i, s in enumerate(seeds) if i % max(len(seeds) // 40, 1) == 0][:40]
        FIXED = ("us", "jp", "br", "id", "kr", "meme")  # 12/14 사용자 지시: 나라 칸(US · JP · BR · ID) · 한국 · 밈 칸은 매일 · 나머지 4칸은 돌아가며 1개
        fixed = [e for e in EXPLORE if e[0] in FIXED]
        rest = [e for e in EXPLORE if e[0] not in FIXED]
        ln = int(state.get("next_lane", 0)) % len(rest)
        lanes = EXPLORE if a.all else fixed + [rest[ln]]
        if not a.all:
            state["next_lane"] = ln + 1
        with ThreadPoolExecutor(a.workers) as ex:
            futs = [ex.submit(ask_group, m, ss) for m, ss in pick] + [ex.submit(ask_explore, k, d, sample) for k, d in lanes]
            for n, f in enumerate(futs):
                try:
                    cands += f.result()
                except Exception as e:  # noqa: BLE001  한 묶음이 실패해도 나머지는 씀
                    failed += 1
                    log(f"묶음 실패 {type(e).__name__}")
                    continue
                if n < len(pick) and pick[n][0] == "learn":  # 답을 받은 곡만 '물었음'
                    asked |= {learn_key(s) for s in pick[n][1]}
        state["learn_asked"] = sorted(asked)
        if not a.all:
            state["next_group"] = (start + a.groups) % max(len(rot), 1)

    # 2) 지금 유행 → 우리 취향과 맞는 것(처음 보는 곡만 물음)
    trend = load_trending()
    tidx = {}
    for r in trend:
        tidx.setdefault(norm(r["title"]), []).append(r)
    if not a.no_ask:
        todo, seen = [], set()
        for r in trend:
            k = f"{norm(r['title'])} - {norm(r['artist'])}"
            if k not in judged and k not in seen and not is_seed(r["title"], r["artist"], sidx):
                seen.add(k)
                todo.append((k, r))
        sample = [s for i, s in enumerate(seeds) if i % max(len(seeds) // 40, 1) == 0][:40]
        for i in range(0, min(len(todo), a.judge_max), 80):
            batch = todo[i:i + 80]
            items = "\n".join(json.dumps({"key": k, "title": r["title"], "artist": r["artist"]}, ensure_ascii=False)
                              for k, r in batch)
            try:
                got = {x.get("key"): x for x in claude_json(TREND_PROMPT.format(seeds=seed_lines(sample), items=items))}
            except Exception as e:  # noqa: BLE001
                log(f"유행 고르기 실패 {type(e).__name__}(다음에 다시)")
                continue
            for k, r in batch:
                x = got.get(k)
                judged[k] = {"at": today, "fit": bool(x), "id": rec_id(r["title"], r["artist"])}
                if x:
                    judged[k].update({"sim": int(x["sim"]) if str(x.get("sim") or "").isdigit() else 3,
                                      "use": str(x.get("use") or "")[:120],
                                      "mood": x.get("mood") if x.get("mood") in MOODS else None})
                if x:
                    cands.append({"title": r["title"], "artist": r["artist"], "because": map_because(x.get("because"), sample),
                                  "why": str(x.get("why") or "")[:120], "use": str(x.get("use") or "")[:120],
                                  "mood": x.get("mood") if x.get("mood") in MOODS else None,
                                  "sim": int(x["sim"]) if str(x.get("sim") or "").isdigit() else 3,
                                  "country": norm_country(x.get("country"), None),
                                  "from_trend": True, "trend_cover": r.get("cover")})

    # 2-2) 끊겨도 claude 답을 잃지 않게: 받은 후보를 먼저 저장 · 지난번에 끊긴 후보가 있으면 이어서(규칙 9)
    pend = CACHE / "cands_pending.json"
    cands = (jload(pend, {}).get("items") or []) + cands
    jsave(pend, {"at": today, "items": cands})

    # 3) iTunes 로 확인 → 모음(pool)에 더하기
    added, skipped_seed, missing = 0, 0, 0
    mbc = jload(CACHE / "mb.json", {})
    for c in cands:
        if is_seed(c["title"], c["artist"], sidx):
            skipped_seed += 1
            continue
        hit = itunes_find(c["title"], c["artist"], c.get("mood"), icache, c.get("country"))
        if not hit:
            missing += 1
            if c.get("from_trend"):
                hit = {"title": c["title"], "artist": c["artist"], "cover": c.get("trend_cover"), "preview": None,
                       "itunes_url": None, "genre": None, "year": None}
            else:
                import info as I  # 늦게 불러옴(info 가 이 파일을 씀)
                mb = I.mb_find(c["title"], c["artist"], mbc)
                if not mb:
                    continue
                hit = {"title": c["title"], "artist": c["artist"], "cover": None, "preview": None, "itunes_url": None,
                       "genre": None, "year": (mb.get("first") or "")[:4] or None, "mb": True}
        rid = rec_id(hit["title"], hit["artist"])
        if is_seed(hit["title"], hit["artist"], sidx):
            skipped_seed += 1
            continue
        old = pool.get(rid) or {}
        item = {**old, "id": rid, "title": hit["title"], "artist": hit["artist"], "cover": hit.get("cover"),
                "preview": hit.get("preview"), "itunes_url": hit.get("itunes_url"), "genre": hit.get("genre"),
                "year": hit.get("year"), "yt_search": yt_search(hit["title"], hit["artist"]),
                "why": c["why"] or old.get("why"), "use": c["use"] or old.get("use"), "mood": c.get("mood") or old.get("mood"),
                "sim": max(c.get("sim", 3), old.get("sim", 0)), "verified": bool(hit.get("itunes_url")),
                "first_seen": old.get("first_seen") or today, "last_seen": today,
                "picked": int(old.get("picked", 0)) + 1,
                "from_chart": bool(c.get("from_trend")) or old.get("from_chart", False),
                "lane": c.get("lane") or old.get("lane"),
                "country": c.get("country") or old.get("country")}
        bec = list(old.get("because") or [])
        for b in c["because"]:
            if b not in bec:
                bec.append(b)
        bec.sort(key=lambda b: not b.get("learn"))
        item["because"] = bec[:3]
        if not old:
            added += 1
        pool[rid] = item
        if len(icache) % 10 == 0:
            jsave(ITUNES, icache)
            jsave(POOL, {"version": 1, "updated": today, "items": pool})
    jsave(ITUNES, icache)
    jsave(CACHE / "mb.json", mbc)
    jsave(POOL, {"version": 1, "updated": today, "items": pool})
    pend.unlink(missing_ok=True)  # 후보를 모음에 다 넣었으니 이어하기 목록 비움

    # 3-2) 아직 확인 못 한 곡은 다시 찾아봄(한 번에 40곡 · 못 찾은 기록은 14일 뒤 다시)
    for it in [v for v in pool.values() if not v.get("verified")][:40]:
        hit = itunes_find(it["title"], it["artist"], it.get("mood"), icache, it.get("country"))
        if hit:
            it.update({k: hit.get(k) or it.get(k) for k in ("cover", "preview", "itunes_url", "genre", "year")})
            it["verified"] = True
    jsave(ITUNES, icache)

    # 3-2b) 미리듣기가 없는 곡은 다른 나라 iTunes 가게도 한 번씩(같은 출처 · 하루 30곡 · 가게 3곳까지 · 12/15)
    tried = 0
    cut = (dt.date.today() - dt.timedelta(days=14)).isoformat()
    for it in sorted([v for v in pool.values() if not v.get("preview") and v.get("preview_tried", "") < cut],
                     key=lambda v: v.get("score", 0), reverse=True)[:30]:
        it["preview_tried"] = today  # 못 찾아도 14일은 다시 안 찾음
        both = f"{it['title']} {it['artist']}"
        order = ["JP", "KR", "US", "GB", "BR", "ID"]
        tried_c = set(["KR", "US"] if re.search(r"[가-힣]", both) else ["JP", "US"] if re.search(r"[ぁ-んァ-ン一-龥]", both) else ["US", "KR"])
        for c in [c for c in order if c not in tried_c][:3]:
            res = itunes_search(f"{it['artist']} {it['title']}".strip(), c)
            best, best_s = None, 0
            for r in res or []:
                sc = match_score(it["title"], it["artist"], r)
                if sc > best_s and r.get("previewUrl"):
                    best, best_s = r, sc
            if best:
                it["preview"] = best.get("previewUrl")
                if not it.get("cover"):
                    it["cover"] = (best.get("artworkUrl100") or "").replace("100x100bb", "600x600bb")
                if not it.get("itunes_url"):
                    it["itunes_url"] = (best.get("trackViewUrl") or "").split("&uo=")[0]
                    it["verified"] = True
                tried += 1
                break
    if tried:
        log(f"미리듣기 다른 나라 가게에서 {tried}곡 더 찾음")

    # 3-3) 나라 칸 보강(claude 만 · 외부 호출 0)
    ncty = fill_country(pool)
    if ncty:
        log(f"나라 칸 {ncty}곡 채움")
        jsave(POOL, {"version": 1, "updated": today, "items": pool})

    # 4) 점수 · 유행 표시 · 👎 빼기
    for rid in [k for k, v in pool.items() if is_seed(v["title"], v["artist"], sidx)]:
        del pool[rid]
    lkeys = {learn_key(s) for s in seeds if s.get("src") == "learn_ref"}
    for rid, it in pool.items():
        for b in it.get("because") or []:
            if learn_key(b) in lkeys:
                b["learn"] = True
            else:
                b.pop("learn", None)
        it["trending"] = trend_tags(it["title"], it["artist"], tidx)
        it["trend_x_taste"] = bool(it["trending"])
        it["new_artist"] = not art_match(it["artist"], seed_artists)
        f = (fb.get(rid) or {}).get("v")
        it["feedback"] = f if f in ("up", "down") else None
        it["score"] = score(it, it["feedback"])
    if len(pool) > POOL_MAX:  # 오래 안 뽑히고 점수 낮은 것부터 덜어 냄(👍 는 남김)
        keep = sorted(pool.values(), key=lambda x: (x.get("feedback") == "up", x["score"], x.get("last_seen", "")), reverse=True)
        pool = {x["id"]: x for x in keep[:POOL_MAX]}
    jsave(POOL, {"version": 1, "updated": today, "items": pool})
    jsave(STATE, state)
    jsave(JUDGED, judged)

    show = [x for x in pool.values() if x.get("feedback") != "down"]
    hist0 = jload(HISTORY, {})
    recent = [hist0[d] for d in sorted(d for d in hist0 if d < today)[-3:]]  # 오늘 앞 최근 3일의 위 30곡
    def pen(x):  # 최근 3일 위 30에 있던 곡은 하루마다 -5(최대 -15) · 👍 는 깎지 않음(지난 결과로 시험: 겹침 100% → 30%)
        return 0 if x.get("feedback") == "up" else min(15, 5 * sum(1 for ids in recent if x["id"] in ids))
    show.sort(key=lambda x: (x["score"] - pen(x), any(b.get("learn") for b in x.get("because") or []),
                             x.get("verified", False), x.get("last_seen", "")), reverse=True)
    kept, titles, artists, dup = [], set(), [], 0
    for x in show:  # 점수 높은 것부터 · 같은 제목(버전만 다른 것) · 같은 가수는 1곡
        t = norm(x["title"])
        if t in titles or any(art_match(x["artist"], {a}) for a in artists if a):
            dup += 1
            continue
        titles.add(t)
        artists.append(norm(x["artist"]))
        kept.append(x)
    show = kept[:OUT_MAX]
    show, moved = region_quota(show, kept[OUT_MAX:])
    if moved:
        log(f"나라 최소 보장: {moved}")
    if not a.no_ask:
        nfill = fill_missing(show, pool)
        if nfill:
            log(f"빈 칸(why · use) {nfill}곡 채움")
            jsave(POOL, {"version": 1, "updated": today, "items": pool})
    if not show:
        log("결과가 비어서 지난 recs.json 을 그대로 둬요.")
        return 1
    fields = ["id", "title", "artist", "cover", "preview", "itunes_url", "yt_search", "because", "why", "use",
              "mood", "score", "trending", "trend_x_taste", "new_artist", "verified", "genre", "year",
              "first_seen", "feedback", "lane", "country", "version", "check", "trust", "info", "vids"]
    import info as I
    try:  # '추정' 요약에 YouTube 근거를 붙여 올림(하루 100곡 안 · 네트워크 0 · 12/15)
        up = I.upgrade_estimated(100)
        log(f"정보: '추정' 요약 {up[0]}곡에 YouTube 근거를 붙임 · 아직 추정 {up[1]} · 근거 못 찾음 {up[2]}")
    except Exception as e:  # noqa: BLE001
        log(f"정보: 추정 올리기 실패 {type(e).__name__}")
    try:
        I.enrich(show, "② 추천")
    except Exception as e:  # noqa: BLE001  정보 칸이 실패해도 추천은 냄
        log(f"정보 칸 실패 {type(e).__name__}")
    try:
        import vids as V
        V.attach(show)
    except Exception as e:  # noqa: BLE001  대표 영상이 실패해도 추천은 냄
        log(f"대표 영상 실패 {type(e).__name__}")
    chart_info = {}
    try:
        chart_items = chart_rows(a.chart_top)
        have = {x["id"] for x in chart_items}
        for m in load_missed():  # 놓친 인기곡도 같은 길(iTunes 조회 · 정보 칸)로
            if m["id"] in have:
                continue
            h = itunes_find(m["title"], m["artist"], None, icache) or {}
            chart_items.append({"id": m["id"], "title": m["title"], "artist": m["artist"], "itunes_url": h.get("itunes_url"),
                                "verified": bool(h.get("itunes_url")), "year": h.get("year"), "genre": h.get("genre"),
                                "from_chart": True, "trending": [dict(source=MISSED_SRC, grade="제3자", platform="recall",
                                                                      chart="missed_top", country=None, rank=m["best_rank"])]})
            have.add(m["id"])
        jfit = {}
        for k, v in judged.items():  # 옛 기록(id · 점수 없음)은 키 · 모음에서 되짚기
            i = v.get("id") or hashlib.sha1(k.encode()).hexdigest()[:12]
            if v.get("fit") and "sim" not in v and i in pool:
                v = dict(v, sim=pool[i].get("sim"), use=pool[i].get("use"), mood=pool[i].get("mood"))
            jfit[i] = v
        for x in chart_items:
            x["use"] = (jfit.get(x["id"]) or {}).get("use")
        I.enrich(chart_items, "① 인기 음원", max_new=a.chart_new)
        chart_info = {}
        for x in chart_items:
            if not x.get("info"):
                continue
            j = jfit.get(x["id"]) or {}
            chart_info[x["id"]] = dict(x["info"], version=x.get("version"), check=x.get("check"), trust=x.get("trust"),
                                       taste=j.get("sim", 0) if j.get("fit") else (0 if j else None),
                                       mood=j.get("mood"))
    except Exception as e:  # noqa: BLE001
        log(f"인기 음원 정보 칸 실패 {type(e).__name__}")
    missed_out = []
    try:  # 놓친 인기곡 칸(최대 20줄) — 정보는 chart_info[id] 에 있음
        mrows = {}
        for ch in jload(repo_dir() / "data" / "market" / "music_charts.json", {}).get("charts") or []:
            for rr in ch.get("rows") or []:
                if rr.get("id") and rr.get("itunes_url"):
                    mrows.setdefault(rr["id"], rr)
        for m in load_missed()[:20]:
            h = icache.get(f"{norm(m['title'])} - {norm(m['artist'])}") or {}
            rr = mrows.get(m["id"]) or {}  # 차트 자료에 이미 iTunes 결과가 있으면 그것도 씀
            h = {"cover": h.get("cover") or rr.get("itunes_cover"), "preview": h.get("preview") or rr.get("preview"),
                 "itunes_url": h.get("itunes_url") or rr.get("itunes_url")}
            ci = chart_info.get(m["id"]) or {}
            missed_out.append({"id": m["id"], "title": m["title"], "artist": m["artist"], "charts": m["charts"],
                               "best_rank": m["best_rank"], "cover": h.get("cover"), "preview": h.get("preview"),
                               "itunes_url": h.get("itunes_url"), "taste": ci.get("taste"), "mood": ci.get("mood"),
                               "source": f"바깥 차트 {m['charts']}곳 · 최고 {m['best_rank']}위(kworb · Apple · soundcharts 등 집계)",
                               "has_info": bool(ci)})
    except Exception as e:  # noqa: BLE001
        log(f"놓친 인기곡 칸 실패 {type(e).__name__}")
    by_mood = {m: sum(1 for s in seeds if s.get("mood") == m) for m in MOODS}
    data = {
        "version": 1, "updated": today, "generated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "seeds": {"count": len(seeds), "by_mood": by_mood},
        "moods": {m: (jload(TEAM, {}).get("moods") or {}).get(m, {}).get("name", m) for m in MOODS},
        "counts": {"items": len(show), "trend_x_taste": sum(1 for x in show if x["trend_x_taste"]),
                   "verified": sum(1 for x in show if x.get("verified"))},
        "feedback_hint": "👍/👎 는 music_taste/feedback.json 의 items[id] = {v: up|down, at} 로 받아요(자료형식_music.md).",
        "items": [dict({k: x.get(k) for k in fields}, why=learn_why(x)) for x in show],
        "chart_info": chart_info,
        "missed_top": missed_out,
        "diversity": diversity(show, today),
    }
    try:  # 곡마다 YouTube 영상 · 조회수(yt_video.py 가 찾아 둔 캐시를 적용 · 네트워크 0)
        import yt_video
        log(f"YouTube 영상 적용 {yt_video.apply_all(data, jload(yt_video.CACHE, {}))}곡")
    except Exception as e:  # noqa: BLE001
        log(f"YouTube 영상 적용 실패 {type(e).__name__}")
    jsave(OUT, data)
    if "--no-yt" not in sys.argv:  # 새로 들어온 곡만 영상 찾기(곡당 약 13초 · 하루 수십 곡) — 끝나면 recs.json 에 다시 적용
        try:
            subprocess.run([sys.executable, "-B", str(HERE / "yt_video.py")], timeout=3000, cwd=str(HERE))
        except Exception as e:  # noqa: BLE001
            log(f"영상 찾기 못 끝냄 {type(e).__name__}(다음에 이어서)")
    log(f"겹침 뺌 {dup}곡(같은 곡 다른 버전 · 같은 가수) · 인기 음원 정보 {len(chart_info)}곡")
    log(f"끝: 후보 {len(cands)} · 새로 {added} · 씨앗과 같아 뺌 {skipped_seed} · iTunes 못 찾음 {missing} · "
        f"묶음 실패 {failed} · 모음 {len(pool)} · 결과 {len(show)}곡(유행 × 취향 {data['counts']['trend_x_taste']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
