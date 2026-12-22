// TikTok 넓게 모으기 — 내장 브라우저의 tiktok.com 페이지 안에서 Claude 가 실행하는 조각 (2026-12-08 · tt_tags.py 설명 참고)
// - 태그 하나씩: ghsTag("robloxanimation", "", 3) → 결과는 이 탭의 sessionStorage 에만 쌓고, 대화에는 요약(개수 · 멈춤)만 돌려줌
// - 보내기: ghsSend("받기 키") → 폼 POST 로 http://127.0.0.1:8790/api/tt_ingest (TikTok CSP 가 fetch 를 막아서 폼) · 탭이 받기 결과 페이지로 넘어감
// - 요청 사이 4~8초 · 한 번 실행(세션)에 100요청까지 · 403/429 · JSON 아님(확인 화면) · statusCode≠0(로그인 요구 등) · 캡차 상자 → 바로 멈춤(우회 X)
window.ghsTag = async (tag, cid0, pages) => {
  const K = "ghs_tt";
  const S = JSON.parse(sessionStorage.getItem(K) || '{"batches":[],"req":0}');
  const keep = () => sessionStorage.setItem(K, JSON.stringify(S));
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const wait = () => sleep(4000 + Math.random() * 4000);
  const captcha = () => !!document.querySelector('#captcha-verify-container, #captcha_container, .captcha_verify_container, [class*="captcha-verify"]');
  const get = async (u) => {
    if (S.req >= 100) throw new Error("stop:100요청 다 씀");
    if (captcha()) throw new Error("block:확인(캡차) 화면");
    S.req++;
    const r = await fetch(u, { credentials: "include" });
    if (r.status === 403 || r.status === 429) throw new Error("block:HTTP " + r.status);
    if (!(r.headers.get("content-type") || "").includes("json")) throw new Error("block:JSON 아님(확인 화면 · 로그인 요구일 수 있음)");
    const j = await r.json();
    if (j.statusCode && j.statusCode !== 0) throw new Error("block:statusCode " + j.statusCode + " " + String(j.statusMsg || "").slice(0, 40));
    return j;
  };
  try {
    let cid = cid0;
    if (!cid) {
      const d = await get(`/api/challenge/detail/?aid=1988&challengeName=${encodeURIComponent(tag)}`);
      cid = d && d.challengeInfo && d.challengeInfo.challenge && d.challengeInfo.challenge.id;
      if (!cid) { keep(); return { tag, n: 0, note: "태그 없음", req: S.req }; }
      await wait();
    }
    const items = [];
    let cursor = 0;
    for (let p = 0; p < pages; p++) {
      const j = await get(`/api/challenge/item_list/?aid=1988&challengeID=${cid}&count=30&cursor=${cursor}`);
      for (const it of j.itemList || []) {
        const s2 = it.statsV2 || {}, s = it.stats || {};
        items.push({ id: it.id, author: it.author && it.author.uniqueId, desc: String(it.desc || "").slice(0, 300), create: it.createTime,
          views: s2.playCount ?? s.playCount, likes: s2.diggCount ?? s.diggCount, comments: s2.commentCount ?? s.commentCount, shares: s2.shareCount ?? s.shareCount });
      }
      if (!j.hasMore) break;
      cursor = j.cursor;
      await wait();
    }
    S.batches.push({ tag, cid: String(cid), items });
    keep();
    return { tag, n: items.length, req: S.req, waiting: S.batches.length };
  } catch (e) {
    keep();
    return { tag, stop: String(e && e.message || e).slice(0, 120), req: S.req, waiting: S.batches.length };
  }
};
window.ghsSend = (key) => {
  const K = "ghs_tt";
  const S = JSON.parse(sessionStorage.getItem(K) || '{"batches":[],"req":0}');
  if (!S.batches.length) return "보낼 것 없음";
  const payload = JSON.stringify(S.batches);
  sessionStorage.setItem(K, JSON.stringify({ batches: [], req: S.req }));  // 요청 수는 이어서 셈
  const f = document.createElement("form");
  f.method = "POST"; f.action = "http://127.0.0.1:8790/api/tt_ingest"; f.enctype = "application/x-www-form-urlencoded";
  for (const [n, v] of [["key", key], ["payload", payload]]) { const t = document.createElement("textarea"); t.name = n; t.value = v; f.appendChild(t); }
  document.body.appendChild(f);
  f.submit();
  return `보냄 · 태그 ${S.batches.length}개 · ${Math.round(payload.length / 1024)}KB`;
};
"ghs 준비됨";
