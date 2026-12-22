#!/usr/bin/env python3
"""공통 메뉴 점검 (읽기만 · 표준 라이브러리만 · 2026-12-08 · 총괄 비서 1)

원본 `sitenav_공통메뉴.html` 의 <nav class="sitenav">…</nav> 와 바로 아래 <script> 를 기준으로
각 사이트 파일이 똑같은지 봐요. class="on" · aria-current 차이는 무시해요.
켜진 탭(class="on")이 사이트마다 기대와 맞는지도 봐요.

쓰는 법:  python3 ops_check/menu_check.py        (문제 있으면 끝 코드 1)
"""
import html, re, sys
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MASTER = ROOT / "sitenav_공통메뉴.html"

# (파일, 기대 켜진 탭 data-sub · None = 켜진 탭 없어야 함 · "ANY1" = 하나만 켜져 있으면 됨)
SITES = [
    ("youtube_monthly/index.html", "youtube/"),
    ("tiktok_tool/index.html", "tools/"),
    ("keyword_rank/index.html", None),
    ("youtube_downloader/index.html", "tools/"),
    ("youtube_downloader/login.html", "tools/"),
    ("account_tracker/web/index.html", None),
]
DASH_SUBS = ("home/", "youtube/", "tiktok/", "instagram/", "china/", "tools/")


def dash_pages():
    """대시보드 페이지: static/ 아래 메뉴가 든 html 전부. 폴더 이름이 탭과 같으면 그 탭이 켜져야 해요."""
    out = []
    for p in sorted((ROOT / "static").rglob("*.html")):
        try:
            if 'class="sitenav"' not in p.read_text(encoding="utf-8", errors="replace"):
                continue
        except OSError:
            continue
        rel = p.relative_to(ROOT).as_posix()
        parts = p.relative_to(ROOT / "static").parts
        want = parts[0] + "/" if len(parts) > 1 and parts[0] + "/" in DASH_SUBS else "ANY1"
        out.append((rel, want))
    return out


class Tabs(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tabs, self._cur = [], None

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            a = dict(attrs)
            cls = (a.get("class") or "").split()
            self._cur = {"sub": a.get("data-sub"), "href": a.get("href"),
                         "on": "on" in cls, "text": ""}

    def handle_data(self, d):
        if self._cur is not None:
            self._cur["text"] += d

    def handle_endtag(self, tag):
        if tag == "a" and self._cur is not None:
            self._cur["text"] = " ".join(self._cur["text"].split())
            self.tabs.append(self._cur)
            self._cur = None


def extract(text):
    """(nav 안 탭 목록, nav 바로 아래 script 본문) · 없으면 None"""
    m = re.search(r'<nav class="sitenav"[^>]*>(.*?)</nav>', text, re.S)
    if not m:
        return None, None
    p = Tabs()
    p.feed(m.group(1))
    # nav 뒤의 스크립트 전부(사이트가 자기 스크립트를 메뉴 스크립트 앞에 둘 수도 있어서)
    return p.tabs, re.findall(r'<script>(.*?)</script>', text[m.end():], re.S)


def norm_script(s):
    s = re.sub(r"^\s*//.*$", "", s, flags=re.M)          # 줄 주석
    s = re.sub(r"/\*.*?\*/", "", s, flags=re.S)           # /* … */ 주석(글 · 설명만 다른 것은 같은 판으로 봐요 · 12/22)
    return re.sub(r"\s+", "", s)


def label(t):
    return f"'{t['text']}'"


def check(rel, want, m_tabs, m_script):
    path = ROOT / rel
    if not path.exists():
        return [f"{rel}: 파일이 없어요"]
    text = path.read_text(encoding="utf-8", errors="replace")
    tabs, scripts = extract(text)
    if tabs is None:
        return [f"{rel}: 공통 메뉴(<nav class=\"sitenav\">)가 없어요"]
    msgs = []
    if len(tabs) != len(m_tabs):
        msgs.append(f"{rel}: 탭이 {len(tabs)}개예요(원본 {len(m_tabs)}개) · 지금: "
                    + " · ".join(t["text"] for t in tabs))
    else:
        for i, (a, b) in enumerate(zip(tabs, m_tabs), 1):
            if a["text"] != b["text"]:
                msgs.append(f"{rel}: {i}번째 탭 이름이 {label(a)} 예요(원본 {label(b)})")
            if a["sub"] != b["sub"]:
                msgs.append(f"{rel}: {label(b)} 탭의 data-sub 가 {a['sub']!r} 예요(원본 {b['sub']!r})")
            if a["href"] != b["href"]:
                msgs.append(f"{rel}: {label(b)} 탭의 주소(href)가 원본과 달라요")
    # 메뉴 갱신 10 의 로고 아이콘 CSS(없으면 로고 SVG 가 크게 깨져 보여요 · 12/8 다운로더에서 실제로 생김)
    if 'class="ic"' in text:
        css = re.sub(r"\s+", "", text)
        for need, what in ((".sitenav.ic{", "아이콘 크기(.sitenav .ic)"), (".sitenav.lb{", "이름 간격(.sitenav .lb)")):
            if need not in css:
                msgs.append(f"{rel}: 메뉴 CSS 에 {what} 가 없어요 → 로고가 크게 깨져 보여요(원본 sitenav_공통메뉴.html 의 CSS 를 넣어야 해요)")
    if not any(norm_script(x) == norm_script(m_script) for x in scripts):
        msgs.append(f"{rel}: 메뉴 스크립트가 원본과 달라요(옛 판일 수 있어요)")
    on = [t for t in tabs if t["on"]]
    names = {t["sub"]: t["text"] for t in m_tabs}
    if want is None:
        if on:
            msgs.append(f"{rel}: 켜진 탭이 없어야 하는데 {', '.join(label(t) for t in on)} 이(가) 켜져 있어요")
    elif want == "ANY1":
        if not on and "sitenav a[data-sub" in text:
            pass  # 페이지 스크립트가 주소(?p=)를 보고 탭을 켜요 → 파일만으로는 확인 못 함(통과)
        elif len(on) != 1:
            msgs.append(f"{rel}: 켜진 탭이 하나여야 하는데 {len(on)}개예요")
    else:
        if [t["sub"] for t in on] != [want]:
            now = ", ".join(label(t) for t in on) or "없음"
            msgs.append(f"{rel}: '{names.get(want, want)}' 탭만 켜져야 하는데 지금은 {now}")
    return msgs


def main():
    m_tabs, m_scripts = extract(MASTER.read_text(encoding="utf-8"))
    m_script = m_scripts[0] if m_scripts else None
    if not m_tabs or m_script is None:
        print("원본 sitenav_공통메뉴.html 에서 메뉴나 스크립트를 못 찾았어요")
        return 2
    targets = dash_pages() + SITES
    bad = 0
    print(f"공통 메뉴 점검 · 원본 탭 {len(m_tabs)}개: " + " · ".join(t["text"] for t in m_tabs))
    for rel, want in targets:
        msgs = check(rel, want, m_tabs, m_script)
        if msgs:
            bad += 1
            for x in msgs:
                print("✗ " + html.unescape(x))
        else:
            print(f"✓ {rel}: 원본과 같아요")
    print(f"결과: {len(targets)}곳 중 {len(targets) - bad}곳 같음 · {bad}곳 다름")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
