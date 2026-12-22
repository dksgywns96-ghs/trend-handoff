"""자동 작업 현황을 비밀번호로 잠가 Cloudflare Pages(무료 · ghs-status)에 올려요 (총괄 · 12/18 사용자 승인).
- 내용은 gzip → AES-256-GCM(열쇠 = PBKDF2-SHA256 600,000회 · 계정 추적 보기 사본과 같은 방식) · 올라가는 것은 암호문 + 잠금 화면뿐
- 비밀번호는 루트 .env 의 SITE_PASSWORD(사용자가 직접 넣은 것) · Cloudflare 열쇠는 wrangler 환경변수로만 · 값은 출력 · 로그에 안 남김
- 화면에 .env 값이 섞여 있으면 올리지 않아요
- 내용이 바뀌었을 때 올리고, 그대로면 60분에 한 번만 · ops_check/status_publish.on 을 지우면 멈춤"""
import hashlib
import json
import os
import re
import subprocess
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SWITCH = HERE / "status_publish.on"
PAGE = ROOT / "자동작업_현황.html"
WORK = Path.home() / "Library/Application Support/ghs-status"
SITE = WORK / "site"
STATE = WORK / "state.json"
PROJECT = "ghs-status"
NODE = "/opt/homebrew/bin/node"
WRANGLER = ROOT / "account_tracker/snapshot_tools/node_modules/wrangler/bin/wrangler.js"  # 이미 깔린 것을 쓰기만

ENC_JS = """
const c=require('crypto'),z=require('zlib');let b=[];
process.stdin.on('data',d=>b.push(d)).on('end',()=>{const [pw,html]=JSON.parse(Buffer.concat(b));
const salt=c.randomBytes(16),iv=c.randomBytes(12),iter=600000,key=c.pbkdf2Sync(pw,salt,iter,32,'sha256');
const ci=c.createCipheriv('aes-256-gcm',key,iv),ct=Buffer.concat([ci.update(z.gzipSync(html)),ci.final(),ci.getAuthTag()]);
process.stdout.write(JSON.stringify({s:salt.toString('base64'),i:iv.toString('base64'),n:iter,d:ct.toString('base64')}));});
"""

LOCK = """<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex, nofollow"><title>자동 작업 현황</title>
<style>:root{--bg:#f7f7f5;--card:#fff;--ink:#1d1d1f;--line:#d4d4ce;--accent:#2563eb;--on:#fff;--err:#b42318}
@media (prefers-color-scheme:dark){:root{--bg:#141416;--card:#1c1c1f;--ink:#f2f2f3;--line:#3a3a40;--accent:#6ea0ff;--on:#0b0b0c;--err:#ff8a80}}
body{margin:0;min-height:100vh;display:grid;place-items:center;background:var(--bg);color:var(--ink);font:15px -apple-system,"Apple SD Gothic Neo",sans-serif}
form{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:24px;width:min(320px,86vw);display:grid;gap:10px}
h1{font-size:18px;margin:0}input,button{font:inherit;height:40px;border-radius:10px;border:1px solid var(--line);padding:0 12px;background:var(--card);color:var(--ink)}
button{background:var(--accent);color:var(--on);border-color:var(--accent);font-weight:600}p{margin:0;color:var(--err);font-size:13px}</style></head>
<body><form id="f"><h1>자동 작업 현황</h1><input id="p" type="password" placeholder="비밀번호" autocomplete="current-password" autofocus><button>열기</button><p id="m"></p></form>
<script>
const E=__DATA__,b=(x)=>Uint8Array.from(atob(x),c=>c.charCodeAt(0));
async function open_(pw){
  const k0=await crypto.subtle.importKey("raw",new TextEncoder().encode(pw),"PBKDF2",false,["deriveKey"]);
  const k=await crypto.subtle.deriveKey({name:"PBKDF2",hash:"SHA-256",salt:b(E.s),iterations:E.n},k0,{name:"AES-GCM",length:256},false,["decrypt"]);
  const z=await crypto.subtle.decrypt({name:"AES-GCM",iv:b(E.i)},k,b(E.d));
  const html=await new Response(new Blob([z]).stream().pipeThrough(new DecompressionStream("gzip"))).text();
  sessionStorage.setItem("ghs-status",pw);document.open();document.write(html);document.close();
}
const m=document.getElementById("m");
document.getElementById("f").onsubmit=(e)=>{e.preventDefault();m.textContent="여는 중…";open_(document.getElementById("p").value).catch(()=>{m.textContent="비밀번호가 달라요."})};
/* 대시보드 도구 카드에서 #sn= 으로 넘겨 준 공통 비밀번호(다른 사이트 메뉴와 같은 모양 · 비밀번호만 받음) → 바로 열고 주소에서 지움 */
const hm=location.hash.match(/^#sn=([^&]*)$/);let hp=null;
if(hm){try{const d=JSON.parse(decodeURIComponent(hm[1]));if(d&&typeof d.trendPw==="string"&&d.trendPw.length>0&&d.trendPw.length<=200)hp=d.trendPw}catch(_){}}
if(location.hash)history.replaceState(null,"",location.pathname+location.search);
const s=hp||sessionStorage.getItem("ghs-status");if(s)open_(s).catch(()=>{sessionStorage.removeItem("ghs-status");if(hp)m.textContent="비밀번호가 달라요."});
</script></body></html>"""


def env():
    vals = {}
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        k, sep, v = line.partition("=")
        if sep and not k.startswith("#"):
            vals[k.strip()] = v if k.strip() == "SITE_PASSWORD" else v.strip().strip("\"'")
    return vals


def publish(force=False):
    """돌려주는 값: 한 줄 결과(비밀값 없음)"""
    if not SWITCH.exists():
        return "꺼져 있음"
    page = PAGE.read_text(encoding="utf-8")
    digest = hashlib.sha256(re.sub(r"\d\d/\d\d\([월화수목금토일]\) \d\d:\d\d 기준|지금 \d\d:\d\d", "", page).encode()).hexdigest()
    try:
        st = json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        st = {}
    if not force and st.get("digest") == digest and time.time() - st.get("at", 0) < 3600:
        return "바뀐 것 없음"
    v = env()
    pw = v.get("SITE_PASSWORD")
    tok, acc = v.get("CLOUDFLARE_API_TOKEN"), v.get("CLOUDFLARE_ACCOUNT_ID")
    if not (pw and tok and acc):
        return "열쇠 · 비밀번호 없음 → 올리지 않음"
    if any(len(x) >= 8 and x in page for x in v.values()):
        return "화면에 비밀값이 섞여 있음 → 올리지 않음"
    base = {"PATH": "/opt/homebrew/bin:/usr/bin:/bin", "HOME": str(Path.home()), "LANG": "en_US.UTF-8"}
    r = subprocess.run([NODE, "-e", ENC_JS], input=json.dumps([pw, page]), env=base, capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        return "잠그기 실패 → 올리지 않음"
    SITE.mkdir(parents=True, exist_ok=True)
    (SITE / "index.html").write_text(LOCK.replace("__DATA__", r.stdout), encoding="utf-8")
    (SITE / "robots.txt").write_text("User-agent: *\nDisallow: /\n", encoding="utf-8")
    (SITE / "_headers").write_text("/*\n  Cache-Control: no-store\n  X-Content-Type-Options: nosniff\n  Referrer-Policy: no-referrer\n"
                                   "  X-Frame-Options: DENY\n  X-Robots-Tag: noindex, nofollow\n", encoding="utf-8")
    denv = dict(base, CLOUDFLARE_API_TOKEN=tok, CLOUDFLARE_ACCOUNT_ID=acc, WRANGLER_SEND_METRICS="false", CI="1")
    d = subprocess.run([NODE, str(WRANGLER), "pages", "deploy", str(SITE), "--project-name", PROJECT, "--branch", "main", "--commit-dirty=true"],
                       cwd=WORK, env=denv, capture_output=True, text=True, timeout=600)
    if d.returncode != 0:
        out = (d.stdout or "") + (d.stderr or "")
        for s in (tok, acc, pw):
            out = out.replace(s, "[가림]")
        return "올리기 실패: " + " ".join(l.strip() for l in out.strip().splitlines()[-3:])[:250]
    STATE.write_text(json.dumps({"digest": digest, "at": time.time()}), encoding="utf-8")
    return "올림"


if __name__ == "__main__":
    print(publish(force=True))
