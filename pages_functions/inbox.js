// 접수함(12/20 · /_inbox) — 맥에 연결이 안 될 때 브라우저에서 잠근 주소를 받아 두는 곳. 약속: 접수함_자료형식.md
// Cloudflare Pages Function + 이미 연결된 D1(USAGE_DB)의 표 inbox. 내용은 암호문만 저장해요(여기서는 풀 수 없음).
// merge_sites.py 가 배포 때 functions/_inbox.js 로 복사하면서 토큰 해시를 넣어요(git 에는 넣지 않음). 값이 없으면 503.
const TOKEN_SHA256 = "__INBOX_TOKEN_SHA256__";
const MAX_BODY = 4096, MAX_WAIT = 200, PAGE = 50, KEEP_MS = 14 * 864e5, BAD_MAX = 10, BAD_MS = 15 * 6e4;
const B64 = /^[A-Za-z0-9+/]+={0,2}$/, ID = /^[0-9a-f-]{36}$/;

const reply = (status, obj) => new Response(JSON.stringify(obj), { status, headers: { "content-type": "application/json", "cache-control": "no-store", "x-content-type-options": "nosniff" } });
const sha = async (s) => [...new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s)))].map((x) => x.toString(16).padStart(2, "0")).join("");
const same = (a, b) => { let d = a.length ^ b.length; for (let i = 0; i < a.length; i++) d |= a.charCodeAt(i) ^ b.charCodeAt(i % b.length); return d === 0; };

export async function onRequest({ request, env }) {
  try {
    const m = request.method;
    if (m !== "POST" && m !== "GET" && m !== "DELETE") return reply(405, { ok: false });
    if (!env.USAGE_DB || !/^[0-9a-f]{64}$/.test(TOKEN_SHA256)) return reply(503, { ok: false, error: "off" });
    if (m === "POST") {                                      // 넣기는 같은 사이트 화면에서만
      const o = request.headers.get("origin");
      if (!o || new URL(o).host !== new URL(request.url).host) return reply(403, { ok: false });
    }
    const db = env.USAGE_DB, now = Date.now();
    await db.batch([
      db.prepare("CREATE TABLE IF NOT EXISTS inbox(id TEXT PRIMARY KEY, at INTEGER, v INTEGER, salt TEXT, iv TEXT, data TEXT)"),
      db.prepare("CREATE TABLE IF NOT EXISTS inbox_bad(who TEXT, at INTEGER)"),
    ]);
    // 토큰을 15분에 10번 틀린 곳은 15분 막음(주소 IP 는 저장하지 않고 해시만)
    const who = await sha(TOKEN_SHA256 + "|" + (request.headers.get("cf-connecting-ip") || ""));
    const bad = await db.prepare("SELECT COUNT(*) AS n FROM inbox_bad WHERE who=? AND at>?").bind(who, now - BAD_MS).first();
    if (bad && bad.n >= BAD_MAX) return reply(429, { ok: false, error: "blocked" });
    const tok = (request.headers.get("authorization") || "").match(/^Bearer ([A-Za-z0-9_-]{20,100})$/);
    if (!tok || !same(await sha(tok[1]), TOKEN_SHA256)) {
      await db.batch([
        db.prepare("DELETE FROM inbox_bad WHERE at<=?").bind(now - BAD_MS),
        db.prepare("INSERT INTO inbox_bad(who,at) VALUES(?,?)").bind(who, now),
      ]);
      return reply(401, { ok: false });
    }
    await db.prepare("DELETE FROM inbox WHERE at<?").bind(now - KEEP_MS).run();

    if (m === "GET") {
      const r = await db.prepare("SELECT id,at,v,salt,iv,data FROM inbox ORDER BY at, id LIMIT ?").bind(PAGE).all();
      return reply(200, { items: r.results });
    }
    if (m === "DELETE") {
      const id = new URL(request.url).searchParams.get("id") || "";
      if (!ID.test(id)) return reply(400, { ok: false });
      await db.prepare("DELETE FROM inbox WHERE id=?").bind(id).run();
      return reply(200, { ok: true });
    }
    if (Number(request.headers.get("content-length") || 0) > MAX_BODY) return reply(413, { ok: false });
    const txt = await request.text();
    if (txt.length > MAX_BODY) return reply(413, { ok: false });
    let b;
    try { b = JSON.parse(txt); } catch (_) { return reply(400, { ok: false }); }
    const ok = (s, min, max) => typeof s === "string" && s.length >= min && s.length <= max && B64.test(s);
    if (!b || b.v !== 1 || !ok(b.salt, 22, 24) || !ok(b.iv, 16, 16) || !ok(b.data, 24, MAX_BODY)) return reply(400, { ok: false });
    const id = crypto.randomUUID();
    const put = await db.prepare("INSERT INTO inbox(id,at,v,salt,iv,data) SELECT ?,?,1,?,?,? WHERE (SELECT COUNT(*) FROM inbox)<?").bind(id, now, b.salt, b.iv, b.data, MAX_WAIT).run();
    if (!put.meta || !put.meta.changes) return reply(429, { ok: false, error: "full" });
    return reply(201, { ok: true, id });
  } catch (_) {
    return reply(500, { ok: false });                        // 오류 내용은 밖으로 내지 않아요
  }
}
