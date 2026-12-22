#!/usr/bin/env python3
"""맥 재시작 뒤 확인표(읽기만 · 설정 안 바꿈 · 총괄 관리 · 2026-12-14).

쓰는 법: python3 -B ops_check/reboot_check.py   (재시작 직후 · 1~2분 뒤 한 번 더)
보는 것: ① 자동 작업(launchd) 올라왔나 ② 서버 3개 응답 ③ 인터넷 기록기가 다시 적는가
        ④ 따라잡기(catchup) 기록 ⑤ 깃 저장 안 된 변경 ⑥ 앱 로그인 항목 ⑦ 잠자기 방지 상태
"""
import csv, datetime as dt, json, pathlib, re, subprocess, urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
HOME = pathlib.Path.home()
now = dt.datetime.now()
out, bad = [], []


def run(cmd, t=15):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=t, errors="replace").stdout
    except Exception:
        return ""


def row(ok, name, msg=""):
    out.append(f"{'✅' if ok else '❌'} {name}" + (f" · {msg}" if msg else ""))
    if not ok:
        bad.append(name)


# ① launchd
want = {  # 이름: 'KeepAlive(서버)' 인지
    "account-tracker": True, "ytdl-server": True, "comment-ext": True,
    "net-watch": False, "market-upload": False, "thumb-heal": False, "trend-explain": False,
    "weekly-brief": False, "youtube-monthly-explain": False, "music-taste": False, "brief-hit": False,
    "account-tracker-youtube": False, "account-tracker-tiktok": False,
    "account-tracker-instagram": False, "account-tracker-snapshot": False,
}
lc = run(["launchctl", "list"])
loaded = {l.split()[-1] for l in lc.splitlines() if "com.ghs." in l}
miss = [n for n in want if f"com.ghs.{n}" not in loaded]
row(not miss, f"자동 작업 {len(want) - len(miss)}/{len(want)} 올라옴", ("빠진 것: " + ", ".join(miss)) if miss else "")
for n, srv in want.items():
    if srv:
        m = [l for l in lc.splitlines() if l.endswith(f"com.ghs.{n}")]
        pid = m[0].split()[0] if m else "-"
        row(pid != "-", f"서버 {n} 실행 중", f"pid {pid}")

# ② 서버 응답(맥 안쪽)
for name, url in (("다운로더 8780", "http://127.0.0.1:8780/"), ("계정 추적 8790", "http://127.0.0.1:8790/"), ("댓글 맥서버 8792", "http://127.0.0.1:8792/")):
    try:
        c = urllib.request.urlopen(urllib.request.Request(url), timeout=6).status
    except urllib.error.HTTPError as e:
        c = e.code  # 401·403 도 '살아 있음'
    except Exception as e:
        c = 0
    row(c != 0, f"{name} 응답", f"코드 {c}")

# ③ 인터넷 기록기
logs = sorted((ROOT / "ops_check" / "기록").glob("net_log*.csv"))
if logs:
    last = logs[-1].read_text(encoding="utf-8", errors="replace").strip().splitlines()[-1]
    try:
        t = dt.datetime.strptime(last.split(",")[0], "%Y-%m-%d %H:%M:%S")
        age = (now - t).total_seconds() / 60
        row(age < 5, "인터넷 기록기 다시 적는 중", f"마지막 기록 {age:.0f}분 전")
    except Exception:
        row(False, "인터넷 기록기", "기록 읽기 실패")
else:
    row(False, "인터넷 기록기", "기록 파일 없음")

# ④ catchup
cd = HOME / "Library" / "Application Support" / "ghs-catchup"
stale = []
for f in sorted(cd.glob("*.json")):
    try:
        lo = dt.datetime.fromisoformat(json.loads(f.read_text())["last_ok"])
        if (now - lo).total_seconds() > 36 * 3600 and f.stem != "platform-hints":
            stale.append(f.stem)
    except Exception:
        pass
row(not stale, "따라잡기 기록 최근 36시간 안", ("오래된 것: " + ", ".join(stale)) if stale else "")

# ⑤ 깃
st = run(["git", "-C", str(ROOT), "status", "--short"]).strip().splitlines()
row(len(st) == 0, "깃 저장 안 된 변경 0", f"{len(st)}개" if st else "")

# ⑥ 로그인 항목 · ⑦ 잠자기
li = run(["osascript", "-e", 'tell application "System Events" to get the name of every login item'])
row("Tailscale" in li, "Tailscale 로그인 항목", li.strip()[:60])
if "Claude" not in li:
    out.append("⚠️ Claude 앱은 로그인 항목에 없어요 → 재시작 뒤 앱을 직접 열어야 예약 작업 · 세션이 돌아요")
pm = run(["pmset", "-g"])
m = re.search(r"\n\s*sleep\s+(\d+)(.*)", pm)
out.append(f"ℹ️ 잠자기: sleep={m.group(1) if m else '?'}{(m.group(2).strip() if m else '')[:70]}")

print(f"== 재시작 확인표 {now:%F %H:%M} ==")
print("\n".join(out))
print("\n결론:", "모두 정상" if not bad else f"확인 필요 {len(bad)}건 → " + ", ".join(bad))
