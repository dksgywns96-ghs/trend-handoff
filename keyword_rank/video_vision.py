#!/usr/bin/env python3
"""영상 · 소리 직접 이해 시험(총괄 12/14 · 사용자 결정: Gemini 무료로 먼저) — 화면에 안 올리는 비교용 시험.

- 대상: 공개 영상 20개(YouTube 10 · TikTok 5 · Instagram 5). 우리 팀 영상 · 비공개는 뺌. 화면 · data/market 에는 쓰지 않음.
- YouTube 는 주소를 그대로 Gemini 에 · TikTok · IG 는 yt-dlp 로 임시 파일(60초 이하 · 용량 상한)을 받아 보내고 바로 지움.
- 같은 영상의 '지금 방식(제목만) 설명'(data/market/video_explain.json)과 '영상을 직접 본 설명'을 나란히 history/vision_pilot/<키>.json 에 저장.
- 키는 루트 .env 의 GEMINI_API_KEY 에서만 읽음(값은 어디에도 출력 · 기록 안 함). 키가 없으면 '키 없음' 한 줄로 조용히 끝(끄기 스위치).
- 안전장치: 하루 영상 시간 합계 상한 4시간(무료 하루 8시간의 50%) · 429 가 나오면 바로 멈춤 · 이미 한 영상은 건너뜀 · 기존 자료는 지우지 않음.
- GPT(OpenAI)는 이 시험에 넣지 않음.
사용: python3 video_vision.py [--list] [--run] [--limit N]   (--list = 후보 20개만 보기 · 키 없이도 됨)
"""
import argparse
import base64
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
ROOT = HERE.parent
REPO = Path.home() / "trend-explain-repo"
OUT = HERE / "history" / "vision_pilot"
USAGE = OUT / "usage.json"
MODEL = os.environ.get("VISION_MODEL", "gemini-flash-latest")
DAY_SECS = 4 * 3600  # 무료 하루 8시간의 50%
MAX_SECS = 60  # TikTok · IG 임시 파일은 60초 이하만
MAX_BYTES = 18_000_000  # 인라인 업로드 상한(20MB 미만)
TARGET = {"YouTube": 10, "TikTok": 5, "Instagram": 5}  # 성공 목표
QUOTA = {"YouTube": 30, "TikTok": 12, "Instagram": 12}  # 후보 풀(긴 영상 · 받기 실패는 건너뛰고 다음 후보)
PROMPT = """너는 한국 유튜브 · 틱톡 기획팀을 돕는 영상 해설가야. 이 영상을 직접 보고 들은 대로만 답해 줘(지어내지 마 · 확실하지 않으면 '확실하지 않음').
JSON 객체 하나만 답해(마크다운 없이 · 모든 글은 쉬운 한국어):
{"what": "무슨 영상인지 2줄", "hook_3s": "첫 3초에 시청자를 붙잡는 장면 · 말", "genre": "게임 / 애니·만화 / 영화·드라마 / 캐릭터·완구 / 음악 / 방송·스포츠 / AI / 기타 중 하나(AI = 생성형 AI 로 만든 영상이거나 AI 가 주제인 영상)",
 "ai_made": {"is_ai": true 또는 false, "evidence": "화면 · 소리에서 본 근거 한 줄"},
 "characters_ip_memes": ["나오는 캐릭터 · IP · 게임 · 밈 이름(모르면 생김새 설명)"],
 "sound": {"speech": "말이 있으면 언어와 요지 한 줄(없으면 없음)", "music": "배경 음악 · 효과음 특징(분위기 · 박자 · 알려진 곡이면 곡명)", "mood": "전체 소리 분위기 한 단어"},
 "format": "연출 형식(예: 애니메이션 · 먹방 · 리액션 · 챌린지)", "length_note": "영상 길이 · 구성 한 줄"}
"""


def log(msg):
    print(f"{datetime.now():%H:%M:%S} {msg}", flush=True)


def get_key():
    """루트 .env 에서만 읽음. 값은 반환만 하고 어디에도 쓰지 않음."""
    try:
        for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
            if line.startswith("GEMINI_API_KEY="):
                v = line.split("=", 1)[1].strip().strip("\"'")
                return v or None
    except OSError:
        pass
    return None


def _j(p, d):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return d


def candidates():
    """공개 영상 20개(팀 영상 제외) · 이미 한 것 제외 · 지금 방식 설명이 있는 것 먼저(비교용). [(플랫폼, 주소, 항목)]"""
    import video_explain as ve
    vids = ve.collect()
    have = _j(REPO / ve.OUT_REL, {}).get("items", {})
    done = {p.stem for p in OUT.glob("*.json") if p.name != "usage.json"}
    out, n = [], {p: 0 for p in QUOTA}
    # 순위가 높은 것부터(브리프 → 순위)
    for k in ve.order(vids, list(vids)):
        v = vids[k]
        plat = v["platform"]
        if plat not in QUOTA or n[plat] >= QUOTA[plat] or k in done or k not in have:
            continue
        u = v["url"]
        if plat == "YouTube" and "/shorts/" not in u:  # 쇼츠만(길이 짧아 하루 한도를 덜 씀)
            continue
        out.append((plat, u, k, v))
        n[plat] += 1
    return out


def used_today():
    d = _j(USAGE, {})
    t = datetime.now().strftime("%Y-%m-%d")
    return d.get("date") == t and d.get("secs", 0) or 0


def add_usage(secs):
    OUT.mkdir(parents=True, exist_ok=True)
    t = datetime.now().strftime("%Y-%m-%d")
    d = _j(USAGE, {})
    if d.get("date") != t:
        d = {"date": t, "secs": 0, "n": 0}
    d["secs"] = d.get("secs", 0) + secs
    d["n"] = d.get("n", 0) + 1
    USAGE.write_text(json.dumps(d), encoding="utf-8")


def yt_duration(url):
    """YouTube 길이(초) — 하루 시간 합계 계산용. 모르면 60 으로 잡음."""
    try:
        r = subprocess.run(["/opt/homebrew/bin/yt-dlp", "--no-warnings", "--skip-download", "--print", "duration", url],
                           capture_output=True, text=True, timeout=60)
        return int(float(r.stdout.strip().splitlines()[-1]))
    except Exception:  # noqa: BLE001
        return 60


def download(url, td):
    """TikTok · IG 임시 파일(60초 이하 · 용량 상한). (경로, 초) 또는 (None, 사유)."""
    out = str(Path(td) / "v.%(ext)s")
    r = subprocess.run(["/opt/homebrew/bin/yt-dlp", "--no-warnings", "--no-playlist", "--match-filter", f"duration<={MAX_SECS}",
                        "--max-filesize", str(MAX_BYTES), "--no-simulate", "-f", "mp4/best[ext=mp4]/best", "-o", out, "--print", "duration", url],
                       capture_output=True, text=True, timeout=180)
    files = list(Path(td).glob("v.*"))
    if r.returncode or not files:
        return None, "받기 실패(" + (r.stderr.strip().splitlines()[-1][:80] if r.stderr.strip() else "길이/용량 초과") + ")"
    f = files[0]
    if f.stat().st_size > MAX_BYTES:
        return None, "용량 초과"
    try:
        secs = int(float(r.stdout.strip().splitlines()[-1]))
    except Exception:  # noqa: BLE001
        secs = MAX_SECS
    return f, secs


class QuotaStop(Exception):
    pass


def ask_gemini(key, part):
    body = {"contents": [{"parts": [part, {"text": PROMPT}]}],
            "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"}}
    req = urllib.request.Request(f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent",
                                 data=json.dumps(body).encode(), method="POST",
                                 headers={"x-goog-api-key": key, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            res = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 429:
            raise QuotaStop("429 한도")
        raise RuntimeError(f"HTTP {e.code}")
    txt = "".join(p.get("text", "") for p in res["candidates"][0]["content"]["parts"])
    m = re.search(r"\{.*\}", txt, re.S)
    usage = res.get("usageMetadata", {})
    return json.loads(m.group(0)), {"in": usage.get("promptTokenCount"), "out": usage.get("candidatesTokenCount")}


def run(limit=None):
    key = get_key()
    if not key:
        log("키 없음 · 조용히 끝(루트 .env 의 GEMINI_API_KEY 가 필요해요)")
        return 0
    import video_explain as ve
    have = _j(REPO / ve.OUT_REL, {}).get("items", {})
    OUT.mkdir(parents=True, exist_ok=True)
    cands = candidates()[:limit]
    done_n = 0
    ok = {p: len([1 for f in OUT.glob('*.json') if f.name != 'usage.json' and _j(f, {}).get('platform') == p and 'vision' in _j(f, {})]) for p in TARGET}
    for plat, url, k, v in cands:
        if ok[plat] >= TARGET[plat]:
            continue
        if used_today() >= DAY_SECS:
            log("오늘 영상 시간 상한(4시간)에 닿아 멈춤")
            break
        t0 = time.time()
        try:
            if plat == "YouTube":
                secs = yt_duration(url)
                if secs > 90:  # 쇼츠 주소여도 긴 영상은 하루 한도를 많이 써서 건너뜀
                    log(f"건너뜀 YouTube · {secs}초(90초 초과)")
                    (OUT / f"{k}.json").write_text(json.dumps({"url": url, "skipped": f"{secs}초"}), encoding="utf-8")
                    continue
                part = {"file_data": {"file_uri": url}}
                tmp = None
            else:
                tmp = tempfile.TemporaryDirectory()
                f, secs = download(url, tmp.name)
                if f is None:
                    log(f"건너뜀 {plat} · {secs}")
                    tmp.cleanup()
                    continue
                part = {"inline_data": {"mime_type": "video/mp4", "data": base64.b64encode(f.read_bytes()).decode()}}
            try:
                vis, tok = ask_gemini(key, part)
            except RuntimeError:  # 503 등 잠깐 오류는 한 번 다시
                time.sleep(12)
                vis, tok = ask_gemini(key, part)
            if tmp:
                tmp.cleanup()  # 받은 영상 바로 삭제
        except QuotaStop:
            log("429 · 한도에 닿아 멈춤")
            break
        except Exception as e:  # noqa: BLE001
            log(f"실패 {plat} · {type(e).__name__}: {str(e)[:80]}")
            if "tmp" in dir() and tmp:
                tmp.cleanup()
            continue
        e0 = have.get(k, {})
        doc = {"url": url, "platform": plat, "title": v.get("title"), "account": v.get("account"), "secs": secs,
               "model": MODEL, "took_s": round(time.time() - t0), "tokens": tok, "at": datetime.now().isoformat(timespec="seconds"),
               "title_only": {f: e0.get(f) for f in ve.FIELDS}, "vision": vis}
        (OUT / f"{k}.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        add_usage(secs)
        done_n += 1
        ok[plat] += 1
        log(f"완료 {plat} {k} · {secs}초 영상 · {doc['took_s']}초 걸림")
    return done_n


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()
    if a.list or not a.run:
        for plat, u, k, v in candidates():
            print(plat, k, u, "|", str(v.get("title"))[:50], "|", v.get("account"))
    if a.run:
        print("끝 ·", run(a.limit), "개")
