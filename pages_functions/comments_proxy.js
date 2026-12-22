// 댓글 분석(Render) 대신 불러오기 — Cloudflare Pages Function
// merge_sites.py 가 배포할 때만 저장소 밖 임시 폴더의 functions/<비공개 경로>/comments/[[path]].js 로 복사한다.
// 그래서 비공개 경로 값은 이 파일에도, 저장소 파일 이름에도 없다.
// 목적지는 아래 한 곳으로 고정(요청 값으로 바꿀 수 없음 = 열린 프록시 아님).
const ORIGIN = "https://comment-analyzer-x6c3.onrender.com";
const ORIGIN_HOST = new URL(ORIGIN).host;
const PASS_REQ = ["content-type", "accept", "accept-language", "x-key", "user-agent"];
const DROP_RES = ["set-cookie", "content-security-policy", "strict-transport-security", "report-to", "nel", "alt-svc"];
const MAX_BODY = 1024 * 1024; // 1MB

export async function onRequest({ request, params }) {
  const url = new URL(request.url);
  // /…/comments → /…/comments/ (앱이 상대 경로라 끝 슬래시가 있어야 함 · # 부분은 브라우저가 유지)
  if (/\/comments$/.test(url.pathname)) return Response.redirect(url.origin + url.pathname + "/" + url.search, 301);
  if (!["GET", "HEAD", "POST"].includes(request.method)) return new Response("Method Not Allowed", { status: 405 });
  const len = Number(request.headers.get("content-length") || 0);
  if (len > MAX_BODY) return new Response("Too Large", { status: 413 });

  const rest = (Array.isArray(params.path) ? params.path : params.path ? [params.path] : []).map(encodeURIComponent).join("/");
  const target = new URL(ORIGIN + "/" + rest + url.search);
  if (target.host !== ORIGIN_HOST) return new Response("Bad Request", { status: 400 });

  const headers = new Headers();
  for (const h of PASS_REQ) { const v = request.headers.get(h); if (v) headers.set(h, v); }
  const ip = request.headers.get("cf-connecting-ip");
  if (ip) headers.set("x-forwarded-for", ip);  // 앱이 주소별 제한을 쓰면 사람마다 구분되게

  // POST 본문은 1MB 까지만 읽어서 넘김(Content-Length 없는 chunked 요청도 같은 한도 · 보안 점검 2026-12-07)
  let body;
  if (request.method === "POST" && request.body) {
    const reader = request.body.getReader(), parts = [];
    let size = 0;
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > MAX_BODY) { try { await reader.cancel(); } catch (_) {} return new Response("Too Large", { status: 413 }); }
      parts.push(value);
    }
    body = new Uint8Array(size);
    let at = 0;
    for (const p of parts) { body.set(p, at); at += p.byteLength; }
  }

  let res;
  try {
    res = await fetch(target, { method: request.method, headers, body, redirect: "manual" });
  } catch (_) {
    return new Response("댓글 분석 서버에 연결하지 못했어요. 잠시 뒤 다시 시도해 주세요.", { status: 502, headers: { "content-type": "text/plain; charset=utf-8", "cache-control": "no-store" } });
  }
  const out = new Headers(res.headers);
  for (const h of DROP_RES) out.delete(h);
  const loc = out.get("location");
  if (loc) {  // Render 주소로 튀어 나가지 않게: 같은 서버 안 이동은 상대 경로로, 그 밖은 지움
    try {
      const l = new URL(loc, ORIGIN);
      const base = url.pathname.replace(/(\/comments\/).*$/, "$1");  // …/comments/
      if (l.host === ORIGIN_HOST) out.set("location", base + l.pathname.replace(/^\/+/, "") + l.search);
      else out.delete("location");  // 우리 Render 주소가 아니면 조건 없이 지움(//다른주소 같은 꼴 포함)
    } catch (_) { out.delete("location"); }
  }
  out.set("x-robots-tag", "noindex, nofollow");
  out.set("referrer-policy", "no-referrer");
  out.set("cache-control", "no-store");
  return new Response(res.body, { status: res.status, statusText: res.statusText, headers: out });
}
