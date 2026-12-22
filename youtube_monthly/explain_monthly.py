#!/usr/bin/env python3
"""월별 인기 영상 · 한국어 설명 만들기(맥 · 하루 한 번 · 2026-12-08).

- 매일 08:50 자동 빌드(GitHub Actions)가 끝난 뒤 맥에서 돌아요(launchd com.ghs.youtube-monthly-explain).
- 공개판 암호화 목록(site/data)을 풀어 이번 달 · 지난달 Top 100 영상 중 아직 설명이 없는 것만 골라
  이 맥의 Claude Code(`claude -p` · 회사 계정 사용량 · 추가 요금 없음)로 한국어 제목 뜻 · 무엇 · 왜 뜨나를 써요.
- YouTube API 는 부르지 않아요(사용량 0). 제목 · 채널 · 영상 설명 · 태그 · 숫자만 보고 써서 틀릴 수 있어요(화면에 그렇게 적음).
- 결과는 cache/explain_store.json(이 맥에만 · git 밖)에 모으고, 지금 목록에 든 것만 site/data/explain.enc 로 암호화해 push 해요.
- 비밀번호는 키체인(설명_자동_설치.command 가 넣은 항목)에서 읽고 화면 · 로그에 쓰지 않아요.
- 로그: youtube_monthly/history/explain.log
"""
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
SITE = HERE / "site"
STORE = HERE / "cache" / "explain_store.json"
LOG = HERE / "history" / "explain.log"
KEY = ["-a", "youtube-monthly", "-s", "trend-youtube-monthly"]  # 설명_자동_설치.command 가 넣는 키체인 항목
CLAUDE = shutil.which("claude") or "/opt/homebrew/bin/claude"
NODE = shutil.which("node") or "/opt/homebrew/bin/node"
MODEL = "sonnet"
BATCH = 30        # claude 한 번에 영상 몇 개
MAX_PER_RUN = int(os.environ.get("YM_EXPLAIN_MAX", "300"))  # 한 번에 새로 쓰는 최대 개수(첫날은 며칠에 나눠 채움 · 0 이면 공개판만 다시 만듦)
KST = timezone(timedelta(hours=9))

PROMPT = """너는 한국 콘텐츠 기획팀을 돕는 해설가야. 팀은 '로블록스 애니메이션 쇼츠(스토리형)'를 만들어.
아래는 이번 달 YouTube 인기 영상 목록이야(한 줄에 영상 하나 · JSON).
각 영상마다 아래 항목을 쉬운 한국어로 짧게 써 줘. 영상을 직접 볼 수는 없으니 제목 · 채널 · 설명 · 태그 · 숫자로 판단하고, 모르면 아는 만큼만 써.
- id: 받은 id 그대로
- ko: 제목이 한국어가 아니면 자연스러운 한국어 번역(40자 안). 이미 한국어면 빈 글자 ""
- what: 무슨 영상인지 한 문장(60자 안)
- why: 왜 많이 봤을지 한 문장(60자 안 · 유행 · 유명인 · 형식 등)
답은 JSON 배열 하나만 줘. 다른 말은 쓰지 마.

{items}
"""


def log(msg):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    line = f"{datetime.now():%F %T} {msg}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def git(*a, check=True):
    r = subprocess.run(["git", "-C", str(SITE), *a], capture_output=True, text=True, timeout=300)
    if check and r.returncode:
        raise RuntimeError(f"git {a[0]} 실패: {(r.stderr or r.stdout).strip()[-300:]}")
    return r


def decrypt(pw, out):
    return subprocess.run([NODE, str(HERE / "encrypt_site.mjs"), "--decrypt", str(SITE / "data"), str(out)],
                          capture_output=True, text=True, env={**os.environ, "SITE_PASSWORD": pw}).returncode == 0


def site_password(tmp):
    """키체인 값이 지금 공개판 비밀번호와 같을 때만 돌려줘요(값은 어디에도 쓰지 않음)."""
    r = subprocess.run(["/usr/bin/security", "find-generic-password", *KEY, "-w"], capture_output=True, text=True)
    if r.returncode:
        return None
    out = r.stdout.strip()
    cands = [out]
    try:
        cands.append(bytes.fromhex(out).decode("utf-8"))  # 한글 등이 있으면 security 가 16진수로 줌
    except ValueError:
        pass
    for pw in cands:
        if decrypt(pw, tmp):
            return pw
    return None


def ask_claude(items):
    lines = [json.dumps({"id": x["id"], "title": x["title"], "channel": x["channel"], "desc": (x.get("desc") or "")[:300],
                         "tags": (x.get("tags") or [])[:6], "views": x.get("views"), "shorts": bool(x.get("short"))},
                        ensure_ascii=False) for x in items]
    with tempfile.TemporaryDirectory() as tmp:  # 상위 폴더의 CLAUDE.md 를 읽지 않도록 빈 폴더에서 실행
        r = subprocess.run([CLAUDE, "-p", "--model", MODEL, "--tools", "", "--strict-mcp-config",
                            "--no-session-persistence", "--output-format", "json"],
                           input=PROMPT.format(items="\n".join(lines)), capture_output=True, text=True, timeout=900, cwd=tmp)
    if r.returncode:
        raise RuntimeError(f"claude 종료 코드 {r.returncode}: {(r.stderr or r.stdout)[-200:]}")
    res = json.loads(r.stdout)
    if res.get("is_error"):
        raise RuntimeError("claude 오류: " + str(res.get("result"))[:200])
    return parse_list(res.get("result", ""))


def parse_list(text):
    """claude 답에서 영상 목록(JSON 배열)을 너그럽게 읽어요: ```json 울타리 · 앞뒤 말 · 끝 쉼표 · {"items":[...]} · 한 줄에 하나씩."""
    text = re.sub(r"```(?:json)?", "", str(text or ""))
    dec = json.JSONDecoder()
    for t in (text, re.sub(r",\s*([\]}])", r"\1", text)):  # 끝 쉼표 지우고 한 번 더
        for m in re.finditer(r"[\[{]", t):
            try:
                v, _ = dec.raw_decode(t, m.start())
            except ValueError:
                continue
            if isinstance(v, dict):
                v = next((x for x in v.values() if isinstance(x, list)), [v] if "id" in v else None)
            if isinstance(v, list) and any(isinstance(x, dict) and x.get("id") for x in v):
                return [x for x in v if isinstance(x, dict)]
    objs = []  # 배열이 깨졌으면 {...} 를 하나씩 주움(잘린 답이어도 앞부분은 살림)
    for m in re.finditer(r"\{", text):
        try:
            v, _ = dec.raw_decode(text, m.start())
        except ValueError:
            continue
        if isinstance(v, dict) and v.get("id"):
            objs.append(v)
    if objs:
        return objs
    raise ValueError("claude 결과에서 JSON 을 찾지 못했어요: " + re.sub(r"\s+", " ", text)[:120])


def clean(x):
    s = lambda v, n: re.sub(r"\s+", " ", str(v or "")).strip()[:n]
    return {"ko": s(x.get("ko"), 60), "what": s(x.get("what"), 120), "why": s(x.get("why"), 120),
            "at": datetime.now(KST).strftime("%Y-%m-%d")}  # '우리 팀에 쓸 점'(use)은 사용자 지시로 뺌(2026-12-08)


def outside_ids(log=print):
    """바깥 순위(vosscore · buzzlytics · chartslist · 키워드 세션이 data/market 에 올린 것 · 읽기만)와 총괄 씨앗(ops_check/recall_seeds.json · 읽기만)의
    YouTube 영상 번호. 공개 빌드가 '전 세계' 후보(길 o)로 섞어 조회수를 직접 확인해요(2026-12-14 · 검색이 못 찾는 큰 영상 대책 · 최근 60일 + month_youtube 달 누적 · 최대 2000개)."""
    root = HERE.parent
    ids = {}
    try:
        for s in json.loads((root / "ops_check" / "recall_seeds.json").read_text(encoding="utf-8")).get("seeds", []):
            if s.get("id"):
                ids[s["id"]] = 1
    except (OSError, ValueError):
        pass
    cut = (datetime.now(KST) - timedelta(days=60)).strftime("%Y-%m-%d")
    pats = ("vosscore_youtube_*", "buzzlytics_youtube_*", "chartslist_youtube_*")
    files = sorted({f for p in pats for f in (root / "data" / "market").glob(p + ".json")}, key=lambda f: f.name[-15:], reverse=True)
    for f in files:
        m = re.search(r"(\d{4}-\d{2}-\d{2})\.json$", f.name)
        if not m or m.group(1) < cut:
            continue
        try:
            for it in json.loads(f.read_text(encoding="utf-8")).get("items", []):
                v = str(it.get("id") or "")
                if re.fullmatch(r"[\w-]{11}", v):
                    ids.setdefault(v, 1)
        except (OSError, ValueError):
            continue
    for f in sorted((root / "data" / "market").glob("month_youtube_*.json"), reverse=True)[:3]:  # 키워드 세션의 달 누적(vosscore 등 · 2026-12-14 총괄 승인)
        try:
            vs = json.loads(f.read_text(encoding="utf-8")).get("videos") or {}
            for v in (vs.keys() if isinstance(vs, dict) else [str(x.get("id") or "") for x in vs]):
                if re.fullmatch(r"[\w-]{11}", v):
                    ids.setdefault(v, 1)
        except (OSError, ValueError, AttributeError):
            continue
    out = list(ids)[:2000]
    reg = {}  # 나라 탭 후보(2026-12-14 총괄 승인 · chartslist 나라별 Shorts 순위 → 그 나라 탭)
    for f in files:
        m = re.search(r"chartslist_youtube_shorts_([a-z]{2})_(\d{4}-\d{2}-\d{2})\.json$", f.name)
        if not m or m.group(2) < cut:
            continue
        try:
            for it in json.loads(f.read_text(encoding="utf-8")).get("items", []):
                v = str(it.get("id") or "")
                if re.fullmatch(r"[\w-]{11}", v):
                    reg.setdefault(m.group(1).upper(), {}).setdefault(v, 1)
        except (OSError, ValueError):
            continue
    reg = {k: list(v)[:500] for k, v in reg.items()}
    log(f"바깥 큰 영상 후보 {len(out)}개(파일 {len(files)}개) · 나라별 " + " ".join(f"{k} {len(v)}" for k, v in sorted(reg.items())))
    return out, reg


def wide_recall(n=100):
    """넓은 대조(2026-12-14 · 총괄 일감 · API 0): 바깥 순위 파일 전부(vosscore · buzzlytics · chartslist 나라별 · month_youtube)를
    영상마다 하나로 합쳐, 그 달 '전체' 꼴찌보다 큰 것 중 조회수 위 n개가 우리 월별 목록(또는 계정 추적)에 있나 봐요.
    날짜: posted · published · (at - age_h) · 우리 목록의 publishedAt 순. ops_check/recall.py 의 도우미를 읽기만 해요."""
    import re as _re, sys as _sys
    _sys.path.insert(0, str(HERE.parent / "ops_check"))
    import recall as R
    trk, _ = R.tracker_state()
    date, months = {}, {}
    for f in (HERE / "plain").glob("*/*.json"):
        try:
            for it in json.loads(f.read_text(encoding="utf-8")).get("items", []):
                if it.get("id") and it.get("publishedAt"):
                    date.setdefault(it["id"], it["publishedAt"][:10])
        except Exception:
            pass

    def pdate(it):
        p = it.get("posted") or it.get("published")
        if p:
            return p[:10]
        if it.get("at") and it.get("age_h") is not None:
            try:
                return (datetime.fromisoformat(it["at"]) - timedelta(hours=float(it["age_h"]))).strftime("%Y-%m-%d")
            except Exception:
                pass
        return date.get(it.get("id"))
    pool = {}
    for f in (HERE.parent / "data" / "market").glob("*.json"):
        b = f.name
        if not _re.match(r"(vosscore_youtube|buzzlytics_youtube|chartslist_youtube|month_youtube)", b):
            continue
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        its = d.get("items") or []
        if isinstance(d.get("videos"), dict):
            its = [dict(v, id=k) for k, v in d["videos"].items() if isinstance(v, dict)]
        for it in its:
            vid = it.get("id")
            if not vid:
                continue
            p, v = (pdate(it) or "")[:7], it.get("views") or 0
            o = pool.get(vid)
            if not o or v > o[1]:
                pool[vid] = (p or (o[0] if o else ""), v, b.split("_2026")[0])
    cand = []
    for vid, (p, v, src) in pool.items():
        if not _re.match(r"\d{4}-\d{2}$", p):
            continue
        cut = R.month_cut(p)
        if cut and v <= cut:
            continue  # 그 달 꼴찌보다 작으면 없어도 정상
        cand.append((v, vid, p, src))
    cand.sort(reverse=True)
    cand = cand[:n]

    def has(vid, m):
        if m not in months:
            months[m] = R.month_ids(m)[0]
        return vid in months[m] or vid in trk
    miss = [{"id": vid, "views": v, "month": p, "src": src} for v, vid, p, src in cand if not has(vid, p)]
    ok = len(cand) - len(miss)
    return {"sample": len(cand), "pool": len(pool), "found": ok,
            "rate": round(ok / len(cand) * 100) if cand else None, "missing": miss[:20]}


def recall_watch(log=print):
    """총괄 놓침 감시 결과(ops_check/기록/recall_날짜.json · 읽기만)의 대조율을 로그 · history/recall_watch.json 에 남김(2026-12-14).
    80% 미만이면 '검색 구간 넓히기' 제안 줄을 붙여요(건강 검진이 읽어 총괄에 알림)."""
    fs = sorted((HERE.parent / "ops_check" / "기록").glob("recall_*.json"))
    if not fs:
        return
    d = json.loads(fs[-1].read_text(encoding="utf-8"))
    a = d.get("auto") or {}
    rate = a.get("rate")
    seeds_miss = [s["id"] for s in d.get("seeds", []) if not s.get("ok")]
    w = {"at": datetime.now(KST).isoformat()[:16], "recall": fs[-1].name, "rate": rate,
         "checked": a.get("checked"), "found": a.get("found"), "seedsMissing": seeds_miss}
    try:
        w["wide"] = wide_recall(100)
        log(f"넓은 대조(위 100) {w['wide']['rate']}% ({w['wide']['found']}/{w['wide']['sample']}) · 합친 바깥 영상 {w['wide']['pool']}")
    except Exception as e:
        log(f"넓은 대조 실패({type(e).__name__}: {str(e)[:120]})")
    if rate is not None and rate < 80:
        w["proposal"] = ("대조율 80% 미만 → 바깥 큰 영상은 다음 빌드에서 후보(길 o)로 직접 확인돼요. 다음날도 80% 미만이면 "
                         "'전 세계' 검색 구간을 4 → 8개로 나누는 안(목록 하나 +800 · 이번 달만)을 총괄에 제안")
    (HERE / "history" / "recall_watch.json").write_text(json.dumps(w, ensure_ascii=False, indent=1), encoding="utf-8")
    log(f"놓침 감시 대조율 {rate}% ({a.get('found')}/{a.get('checked')}) · 씨앗 빠짐 {len(seeds_miss)}" + (" · 80% 미만" if "proposal" in w else ""))


def main():
    lock = open(HERE / "cache" / ".explain.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        log("이미 돌고 있어서 건너뜀")
        return
    git("pull", "-q", "--rebase", "origin", "main")
    with tempfile.TemporaryDirectory() as tmp:
        plain = Path(tmp) / "plain"
        pw = site_password(plain)
        if not pw:
            log("키체인 비밀번호가 없거나 공개판과 달라요 → 설명_자동_설치.command 를 다시 실행해 주세요")
            return
        try:  # 비슷한 채널 후보 파일(market_ext · 공개판에 안 올림) · 실패해도 설명은 계속
            import candidates_monthly
            candidates_monthly.make(plain, log)
        except Exception as e:
            log(f"후보 채널 파일 실패({type(e).__name__}: {str(e)[:120]})")
        try:  # 맥 안 평문 사본(계정 추적 '전체 기간' 바탕 · 2026-12-08 · 공개판에 안 올림 · git 밖)
            arch = HERE / "plain" / "archive"
            arch.mkdir(parents=True, exist_ok=True)
            names = []
            for f in sorted(plain.glob("*.json")):
                if re.fullmatch(r"\d{4}-\d{2}_[A-Z]+(?:_g\w+)?", f.stem):
                    (arch / f.name).write_bytes(f.read_bytes())
                    names.append(f.stem)
            man = json.loads((plain / "manifest.json").read_text(encoding="utf-8"))
            (arch / "index.json").write_text(json.dumps({
                "about": "월별 인기 영상 목록 평문 사본(맥 안만) · 이름 = 달_나라[_g애니 anim · 게임 20] · items = 조회수순 TOP 100",
                "updated": datetime.now(KST).isoformat()[:16], "built": man.get("built"), "deep": man.get("deep"),
                "lists": names}, ensure_ascii=False, indent=1), encoding="utf-8")
            log(f"평문 사본 {len(names)}개 → plain/archive")
        except Exception as e:
            log(f"평문 사본 실패({type(e).__name__}: {str(e)[:120]})")
        try:
            recall_watch(log)
        except Exception as e:
            log(f"놓침 감시 읽기 실패({type(e).__name__}: {str(e)[:120]})")
        now = datetime.now(KST)
        cur = now.strftime("%Y-%m")
        prev = (now.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
        best = {}  # 영상 번호 → (가장 높은 순위, 영상)
        for f in sorted(plain.glob("*.json")):
            m = re.fullmatch(r"(\d{4}-\d{2})_[A-Z]+(?:_g\w+)?", f.stem)
            if not m or m.group(1) not in (cur, prev):
                continue
            try:
                items = json.loads(f.read_text(encoding="utf-8")).get("items", [])
            except (OSError, ValueError):
                continue
            for rank, x in enumerate(items, 1):
                if x.get("id") and (x["id"] not in best or rank < best[x["id"]][0]):
                    best[x["id"]] = (rank, x)
        try:
            store = json.loads(STORE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            store = {}
        todo = [x for _, x in sorted(best.values(), key=lambda t: (t[0], -(t[1].get("views") or 0))) if x["id"] not in store]
        log(f"이번 달 · 지난달 영상 {len(best)}개 · 설명 있음 {len(best) - len(todo)} · 새로 쓸 것 {len(todo)}(이번에 최대 {MAX_PER_RUN})")
        made, fails = 0, 0
        for k in range(0, min(len(todo), MAX_PER_RUN), BATCH):
            batch = todo[k:k + BATCH]
            got = None
            for t in range(2):  # 실패한 묶음은 한 번 더
                try:
                    got = {str(x.get("id")): x for x in ask_claude(batch)}
                    break
                except Exception as e:
                    log(f"claude 묶음 {k // BATCH + 1} 실패({t + 1}번째 · {type(e).__name__}: {str(e)[:140]})")
            if got is None:  # 그 묶음만 건너뛰고 다음 묶음(다음 실행 때 다시 시도) · 연속 3묶음 실패면 멈춤
                fails += 1
                if fails >= 3:
                    log("연속 3묶음 실패 · 오늘은 여기서 멈춤")
                    break
                continue
            fails = 0
            for x in batch:
                if x["id"] in got:
                    store[x["id"]] = clean(got[x["id"]])
                    made += 1
            STORE.parent.mkdir(parents=True, exist_ok=True)
            STORE.write_text(json.dumps(store, ensure_ascii=False), encoding="utf-8")
        # 지금 목록에 든 영상의 설명만 공개판에 실음(암호화)
        pub = {i: {k: v for k, v in store[i].items() if k not in ("at", "use")} for i in best if i in store}
        out = Path(tmp) / "pub"
        out.mkdir()
        (out / "explain.json").write_text(json.dumps(pub, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        try:  # 바깥 큰 영상 후보(공개 빌드가 '전 세계' 후보로 씀 · 암호화)
            ids, reg = outside_ids(log)
            (out / "outside.json").write_text(json.dumps({"at": datetime.now(KST).isoformat()[:16], "ids": ids, "regions": reg},
                                                        separators=(",", ":")), encoding="utf-8")
        except Exception as e:
            log(f"바깥 후보 실패({type(e).__name__}: {str(e)[:120]})")
        r = subprocess.run([NODE, str(HERE / "encrypt_site.mjs"), str(out), str(SITE / "data")], capture_output=True, text=True,
                           env={**os.environ, "SITE_PASSWORD": pw})
        if r.returncode:
            log("암호화 실패 · 공개판은 그대로")
            return
    git("add", "data/explain.enc", "data/outside.enc")
    if git("diff", "--cached", "--quiet", check=False).returncode == 0:
        log(f"새로 쓴 설명 {made}개 · 공개판 바뀐 것 없음")
        return
    git("-c", "user.name=youtube-monthly-explain", "-c", "user.email=noreply@users.noreply.github.com",
        "commit", "-q", "-m", f"explain: {datetime.now(KST):%Y-%m-%d %H:%M} 한국어 설명 {len(pub)}개(새 {made})")
    for _ in range(3):
        if git("push", "-q", "origin", "HEAD:main", check=False).returncode == 0:
            log(f"공개판 push 완료 · 설명 {len(pub)}개(새 {made})")
            return
        git("pull", "-q", "--rebase", "origin", "main", check=False)
    log("push 실패 · 다음 실행 때 다시")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log(f"멈춤: {type(e).__name__}: {str(e)[:200]}")
        sys.exit(1)
