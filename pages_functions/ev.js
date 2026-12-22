// 사용 측정(12/14) — 어느 탭 · 칸 · 카드가 눌리는지 '이름과 횟수'만 센다. Cloudflare Pages Function(/_ev) + 무료 D1 표 events(day,key,n).
// 저장하는 것: 날짜(한국 시각) · 허용된 이름 · 횟수. 저장하지 않는 것: IP · 헤더 · 사용자 · 비밀 경로 · 검색어 · 영상 주소.
// merge_sites.py 가 배포 때 functions/_ev.js 로 복사해요. D1 연결 이름 = USAGE_DB(없으면 조용히 204 로 끝).
const KEY_RE = /^(tab|col|card|view|sort|genre):[a-z0-9_:-]{1,40}$/;
const MAX_KEYS = 20, MAX_BODY = 1024, DAY_TOTAL_CAP = 20000, DAY_KEYS_CAP = 400;
const ok = () => new Response(null, { status: 204, headers: { "cache-control": "no-store" } });

export async function onRequestPost({ request, env }) {
  try {
    if (!env.USAGE_DB) return ok();
    const o = request.headers.get("origin");
    if (o && new URL(o).host !== new URL(request.url).host) return ok();      // 다른 사이트에서 오는 요청은 무시
    if (Number(request.headers.get("content-length") || 0) > MAX_BODY) return ok();
    const txt = (await request.text()).slice(0, MAX_BODY);
    const keys = [...new Set(txt.split(",").map((s) => s.trim()).filter((s) => KEY_RE.test(s)))].slice(0, MAX_KEYS);
    if (!keys.length) return ok();
    const day = new Date(Date.now() + 9 * 3600e3).toISOString().slice(0, 10);   // 한국 날짜
    const db = env.USAGE_DB;
    const cur = await db.prepare("SELECT COALESCE(SUM(n),0) AS t, COUNT(*) AS k FROM events WHERE day=?").bind(day).first();
    if (cur && cur.t >= DAY_TOTAL_CAP) return ok();                              // 하루 상한
    const known = new Set((await db.prepare("SELECT key FROM events WHERE day=?").bind(day).all()).results.map((r) => r.key));
    const room = Math.max(0, DAY_KEYS_CAP - (cur ? cur.k : 0));
    const fresh = keys.filter((k) => !known.has(k)).slice(0, room);
    const use = keys.filter((k) => known.has(k)).concat(fresh);
    if (!use.length) return ok();
    await db.batch(use.map((k) => db.prepare("INSERT INTO events(day,key,n) VALUES(?,?,1) ON CONFLICT(day,key) DO UPDATE SET n=n+1").bind(day, k)));
  } catch (_) { /* 측정이 사이트를 막지 않게 */ }
  return ok();
}
export async function onRequest() { return new Response("Method Not Allowed", { status: 405, headers: { allow: "POST" } }); }
