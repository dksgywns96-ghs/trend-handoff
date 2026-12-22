#!/usr/bin/env python3
"""건강 검진 ⑪ 설명 빈칸 (총괄 · 2026-12-08 · 사용자 지시 '정보란이 이런 식으로 된 것들 전부 찾고 전부 해결' · 비용 0 · API 0)

미리보기 창의 '정보' 칸이 '왜 여기 있나 · 캐릭터·완구 · 2건' 처럼 빈약하게 나오는 곳을 세요.
  · 영상 창: 빌드가 만든 data/cnx.json 의 x.what / x.why(Claude 한국어 설명)가 있는지 — 플랫폼별
  · 키워드 창(브리프 카드): 키워드 조사(cross_explain → 빌드 PD.cxp)가 그 카드에 붙었는지
목록 하나가 90% 미만이면 warn · ops_check/기록/explain_latest.json 의 tasks 에 맡을 세션 일감을 남겨요(검사 직원이 바로 보냄).
직접 실행: python3 ops_check/explain.py
"""
import collections, json, os, re, shutil, subprocess, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAME = "⑪ 설명 빈칸"
GOOD = 0.9
KW = "키워드 랭킹 · 자료 만들기"
DASH = "트렌드 대시보드 · 화면·빌드·배포"


def build():
    tmp = tempfile.mkdtemp(prefix="explain_audit_")
    try:
        subprocess.run(["git", "-C", str(ROOT), "fetch", "-q", "origin", "main"], capture_output=True, timeout=60)
        a = subprocess.run(["git", "-C", str(ROOT), "archive", "origin/main"], capture_output=True, timeout=60)
        if a.returncode:
            return None, None
        subprocess.run(["tar", "-x", "-C", tmp], input=a.stdout, capture_output=True, timeout=60)
        env = {k: v for k, v in os.environ.items() if k != "SITE_PASSWORD"}
        env["ACCESS_PATH"] = "local-audit-path-0000000000"
        r = subprocess.run(["python3", "build.py"], cwd=tmp, env=env, capture_output=True, timeout=300)
        d = Path(tmp) / "site" / "local-audit-path-0000000000" / "data"
        if r.returncode or not (d / "platform.json").exists():
            return None, None
        P = json.loads((d / "platform.json").read_text(encoding="utf-8"))
        C = json.loads((d / "cnx.json").read_text(encoding="utf-8")) if (d / "cnx.json").exists() else {}
        return P, C
    except Exception:
        return None, None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def audit(P, C):
    """[(이름, 있음, 전체, 맡을 세션, 고칠 길)]"""
    out = []
    items = (C or {}).get("items") or {}
    by, ok = collections.Counter(), collections.Counter()
    for h, e in items.items():
        s = e.get("s") or "?"
        x = e.get("x") or {}
        by[s] += 1
        ok[s] += bool(x.get("what") or x.get("why"))
    NAMES = {"youtube": "YouTube", "tiktok": "TikTok", "instagram": "Instagram", "bilibili": "빌리빌리", "douyin": "도우인"}
    for s, n in by.items():
        out.append((f"영상 창 설명 · {NAMES.get(s, s)}", ok[s], n, [KW], "창에 뜨는 모든 영상 · 화제에 Claude 한국어 설명(무슨 영상 · 왜 뜨는지 · 용어 풀이)을 채우기"))
    cxp = P.get("cxp") if isinstance(P.get("cxp"), dict) else {}
    b = P.get("brief") or {}
    kn = kh = 0
    for s in b.get("sections", []):
        if s.get("key") == "videos":  # 영상 카드는 영상 설명(cnx)을 써요 — 키워드 조사 대상 아님
            continue
        for r in s.get("rows", []):
            for i in r.get("items", []):
                kn += 1
                kh += any((cxp or {}).get(k) for k in (i.get("xk"), i.get("t"), i.get("o")) if k)  # 화면도 xk → 제목(t) → 원래 이름(o) 순으로 찾음
    if kn:
        out.append(("브리프 카드 키워드 조사", kh, kn, [KW, DASH], "카드마다 키워드 조사(cross_explain: 무엇 · 왜 지금 · 처음 어디서 · 쓰이는 법 · 숫자 · 출처)를 만들고 창에 붙이기(xk)"))
    # 올린 날(사용자 12/8 '업로드 날짜 등록되지 않는 것들 찾아서 등록'): 목록마다 posted · published · pub 있는 줄 몫
    DK = ("posted", "published", "pub", "taken_at", "upload_date", "date", "p")
    def dated(name, rows, who, how):
        rows = [x for x in (rows or []) if isinstance(x, dict)]
        if rows:
            out.append((f"올린 날 · {name}", sum(1 for x in rows if any(x.get(k) for k in DK)), len(rows), who, how))
    g = lambda *ks: (lambda o: [o := (o or {}).get(k) if isinstance(o, dict) else None for k in ks][-1])(P)
    for pl, nm in (("youtube", "YouTube"), ("tiktok", "TikTok")):
        for k, v in ((g(pl, "now") or {}).items()):
            if isinstance(v, dict) and isinstance(v.get("items"), list) and k not in ("keyword", "sound", "hashtag"):
                dated(f"{nm} 지금 뜨는 {k}", v["items"], [DASH], "수집 자료의 올린 날(YouTube publishedAt · TikTok createTime)을 줄에 싣고 창 · 카드에 '올린 날' 표시")
    dated("TikTok 이번 달", g("tiktok", "month", "items"), [KW], "posted 빈 줄을 영상 쪽에서 다시 읽어 채우기")
    dated("Instagram 이번 달", g("instagram", "month", "items"), [KW], "posted 빈 줄을 다시 읽어 채우기")
    dated("빌리빌리 이번 달", g("china", "month", "bilibili"), [KW], "읽을 때 화면의 올린 날(또는 영상 쪽 날짜)을 같이 적기")
    dated("도우인 이번 달", g("china", "month", "douyin"), [KW], "영상 줄은 올린 날 같이 적기(화제 줄은 처음 본 날로 대신)")
    return out


def tracker_audit():
    """계정 추적 목록(report.json recs · monthly · wide · alltime_export)의 영상이 설명 자료(video_explain · china_explain)에 있는지 — 12/14 사용자 화면 '이 영상 설명을 만들고 있어요' 빈틀 발견 뒤 추가(키워드 세션 요청)."""
    import hashlib
    from urllib.parse import parse_qs, urlsplit

    def key_src(u):
        u = str(u)
        base = u.split("?")[0]
        if base.endswith("/watch") and "youtube.com" in base:
            return "https://www.youtube.com/watch?v=" + (parse_qs(urlsplit(u).query).get("v") or [""])[0]
        m = re.match(r"https?://(?:www\.)?youtu\.be/([\w-]{11})", base)
        return f"https://www.youtube.com/watch?v={m[1]}" if m else base

    def kof(u):
        return hashlib.sha1(key_src(u).encode()).hexdigest()[:16]

    have = set()
    for f in ("video_explain.json", "china_explain.json"):
        try:
            # origin/main 먼저(12/16 키워드 제안): 방금 push 된 설명이 이 폴더에 pull 되기 전에 헛 일감이 나가지 않게
            g = subprocess.run(["git", "-C", str(ROOT), "show", f"origin/main:data/market/{f}"], capture_output=True, timeout=60)
            d = json.loads(g.stdout if g.returncode == 0 else (ROOT / "data" / "market" / f).read_text(encoding="utf-8"))
            for k, e in (d.get("items") or {}).items():
                if isinstance(e, dict) and (e.get("what") or e.get("why") or e.get("summary")):
                    have.add(k)
        except Exception:
            pass
    srcs = {"추천 · 이번 달": ("web/report.json", "recs"), "월별 TOP": ("web/report.json", "monthly"),
            "넓게 모으기": ("web/report.json", "wide"), "전체 기간 TOP": ("data/alltime_export.json", None)}
    out = []
    cache = {}
    for name, (rel, top) in srcs.items():
        try:
            if rel not in cache:
                cache[rel] = json.loads((ROOT / "account_tracker" / rel).read_text(encoding="utf-8"))
            root = cache[rel][top] if top else cache[rel]
        except Exception:
            continue
        urls, stack = set(), [root]
        while stack:
            o = stack.pop()
            if isinstance(o, dict):
                u = o.get("url")
                if isinstance(u, str) and u.startswith("http") and not o.get("own") and (str(o.get("title") or "").strip()):  # 제목이 빈 줄(IG 릴스 등)은 설명을 지어낼 수 없어 분모에서 뺌
                    urls.add(u)
                stack.extend(v for v in o.values() if isinstance(v, (dict, list)))
            elif isinstance(o, list):
                stack.extend(x for x in o if isinstance(x, (dict, list)))
        if urls:
            out.append((f"영상 창 설명 · 계정 추적 {name}", sum(1 for u in urls if kof(u) in have), len(urls), [KW],
                        "계정 추적 목록 영상도 설명 대상에 넣기(video_explain.collect)"))
    return out


def check(add, ideas, now):
    P, C = build()
    tasks = []
    if P is None:
        add("warn", NAME, "대시보드 임시 빌드 실패 — 설명 빈칸을 셀 수 없어요")
    else:
        bad = []
        for name, have, n, to, how in audit(P, C) + tracker_audit():
            if n and have / n < GOOD:
                bad.append(f"{name} {have}/{n}")
                ideas.append((" · ".join(to), "설명 빈칸", f"{name} {have}/{n} — {how}"))
                tasks.append({"to": to, "what": f"{name} {have}/{n}", "how": how})
        add("warn" if bad else "ok", NAME, " · ".join(bad) + " (설명 있는 창/전체)" if bad else "모든 창 설명 90% 이상")
    # 12/21 사용자 지시 '모든 설명란을 영상 보고 + 댓글 모양으로 통일' — 영상을 보고 쓴 설명 비율(정보 · 늘어나는지 지켜봄)
    try:
        items = json.loads((ROOT / "data/market/video_explain.json").read_text(encoding="utf-8")).get("items", {})
        tot = len(items)
        seen = sum(1 for v in items.values() if str(v.get("basis") or "title") in ("video", "video+comments", "frames", "frames+comments"))
        cm = sum(1 for v in items.values() if v.get("top_comments"))
        if tot:
            add("ok", NAME, f"영상 보고 쓴 설명 {seen}/{tot} ({seen * 100 // tot}%) · 대표 댓글 있는 설명 {cm}개 (통일안 `설명란_통일안.md` · 늘어나는지 지켜봄)")
            log = ROOT / "ops_check" / "기록" / "explain_vision.csv"
            new = not log.exists()
            with log.open("a", encoding="utf-8") as f:
                if new:
                    f.write("at,total,seen,comments\n")
                f.write(f"{now.strftime('%Y-%m-%dT%H:%M')},{tot},{seen},{cm}\n")
    except Exception:
        pass
    try:
        (ROOT / "ops_check" / "기록" / "explain_latest.json").write_text(
            json.dumps({"at": now.strftime("%Y-%m-%dT%H:%M"), "tasks": tasks}, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception:
        pass


if __name__ == "__main__":
    P, C = build()
    if P is None:
        print("임시 빌드 실패")
    else:
        for name, have, n, to, how in audit(P, C) + tracker_audit():
            print(f"{(have / n * 100 if n else 0):5.0f}%  {have:4d}/{n:<4d} {name}  → {' · '.join(to)}")
