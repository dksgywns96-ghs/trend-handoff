#!/usr/bin/env python3
"""자동 작업 따라잡기 현황(읽기만 · 총괄 · 2026-12-22): 작업마다 순서 · 가장 최근 예정 시각 · 마지막 성공 · 밀렸는지.
  python3 -B ops_check/catchup_status.py          # 표로 보기
  python3 -B ops_check/catchup_status.py --json   # 건강 검진 등이 읽기 쉬운 모양
잠자기 뒤에 '깨어났는데 아직 못 한 것'을 한눈에 보려는 도구예요. 실행 · 수정은 하지 않아요."""
import datetime as dt, glob, json, plistlib, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import catchup as C


def jobs():
    out = {}
    for p in glob.glob(str(Path.home() / "Library/LaunchAgents/com.ghs.*.plist")):
        try:
            args = plistlib.load(open(p, "rb")).get("ProgramArguments", [])
        except Exception:
            continue
        if not any(str(x).endswith("catchup.py") for x in args):
            continue
        g = lambda k: args[args.index(k) + 1] if k in args and args.index(k) + 1 < len(args) else None
        name, slots = g("--name"), g("--slots")
        if name and slots:
            out[name] = (slots, g("--weekday"))
    return out


def main():
    now = dt.datetime.now()
    rows = []
    for name, (slots, wd) in jobs().items():
        sl = [tuple(int(x) for x in s.split(":")) for s in slots.split(",")]
        slot = C.latest_slot(now, sl, int(wd) if wd is not None else None)
        sf = C.STATE / f"{name}.json"
        try:
            st = json.loads(sf.read_text())
            last = dt.datetime.fromisoformat(st["last_ok"])
            tries = sum((st.get("tries") or {}).values())
        except Exception:
            last, tries = None, 0
        late = bool(slot and last and last < slot and (now - slot).total_seconds() > 1200)
        rows.append({"name": name, "order": C.job_order(name), "slot": slot.isoformat(timespec="minutes") if slot else None,
                     "last_ok": last.isoformat(timespec="minutes") if last else None, "tries": tries, "overdue": late})
    rows.sort(key=lambda r: (r["order"], r["name"]))
    if "--json" in sys.argv:
        print(json.dumps(rows, ensure_ascii=False)); return
    print(f"{'순서':>4}  {'작업':<26}{'가장 최근 예정':<18}{'마지막 성공':<18}상태")
    for r in rows:
        s = "⚠️ 밀림(곧 따라잡기)" if r["overdue"] else "정상"
        if r["tries"]:
            s += f" · 실패 {r['tries']}번"
        print(f"{r['order']:>4}  {r['name']:<26}{(r['slot'] or '-'):<18}{(r['last_ok'] or '-'):<18}{s}")


if __name__ == "__main__":
    main()
