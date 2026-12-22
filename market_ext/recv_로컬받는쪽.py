# 맥 안 임시 받는 쪽: 127.0.0.1 에서만 열림. 페이지가 주소 # 뒤에 실은 글을 받아 파일로 저장.
# 쓰기: python3 recv_로컬받는쪽.py <저장폴더> 8797   (끝나면 멈춤)
import http.server, json, os, re, sys, urllib.parse
OUT = sys.argv[1]; PORT = int(sys.argv[2]); os.makedirs(OUT, exist_ok=True)
PAGE = b"""<!doctype html><meta charset=utf-8><title>recv</title><pre id=o>...</pre><script>
const h=new URLSearchParams(location.hash.slice(1));
fetch('/save?name='+encodeURIComponent(h.get('name')||'x'),{method:'POST',body:h.get('d')||''})
.then(r=>r.text()).then(t=>{document.getElementById('o').textContent=t;document.title='saved '+t;});
</script>"""
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8"); self.end_headers(); self.wfile.write(PAGE)
    def do_POST(self):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        name = re.sub(r"[^A-Za-z0-9_.-]", "_", q.get("name", ["x"])[0])[:80]
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        try: json.loads(body); ok = "ok"
        except Exception: ok = "notjson"
        open(os.path.join(OUT, name + ".json"), "wb").write(body)
        self.send_response(200); self.end_headers(); self.wfile.write(f"{ok} {name} {len(body)}".encode())
http.server.HTTPServer(("127.0.0.1", PORT), H).serve_forever()
