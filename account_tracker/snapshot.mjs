// 계정 추적 '언제나 열리는 보기 사본' 만들기 (2026-12-08 · 총괄 · 사용자 지시 · 비용 0)
// - 재료: web/index.html(보기 사본 모드 window.SNAPSHOT=true) + web/report.json + ../weekly_brief/*.md
// - 자료는 gzip → AES-256-GCM, 키 = PBKDF2-SHA256 600000회(대시보드 build.py · 월별 encrypt_site.mjs 와 같은 방식 · 빌드마다 무작위 salt)
//   파일 = "v1." + base64(salt 16) + "." + base64(iv 12 + 암호문 + 태그 16) — salt 를 파일 안에 둬서 lock.json 과 따로 읽혀도 풀림. 평문 팀 자료는 사본 폴더에 남기지 않음.
// - 대시보드(ghscontents · 옛 df3)가 이 암호화 자료를 읽을 수 있게 _worker.js 가 그 두 출처에만 CORS 를 붙여요(lock.json · data/* 만).
// - 비밀번호: 키체인(trend-keyword-rank · server.py 와 같은 곳)에서 바로 읽음 · 어디에도 출력하지 않음
// - 끝에 점검: 사본 파일에 비밀번호 · .env 값 · 팀 채널 이름 같은 평문이 없는지 찾아보고, 있으면 실패(배포하지 않음)
// 쓰는 법: node snapshot.mjs   → snapshot_site/ (배포는 snapshot_deploy.sh)
import { execFileSync } from "node:child_process";
import { createCipheriv, createDecipheriv, createHash, pbkdf2Sync, randomBytes } from "node:crypto";
import { copyFileSync, existsSync, mkdirSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync, renameSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { gunzipSync, gzipSync } from "node:zlib";

const HERE = dirname(fileURLToPath(import.meta.url));
const OUT = join(HERE, "snapshot_site");
const TMP = join(HERE, "snapshot_site.tmp");
const BRIEF_DIR = join(HERE, "..", "weekly_brief");
const ITER = 600000;
const MAX_FILE = 24 * 1024 * 1024;  // Cloudflare Pages 파일 하나 25MB 상한 아래로

function password() {
  let v = "";
  try {
    v = execFileSync("/usr/bin/security", ["find-generic-password", "-a", "keyword-rank", "-s", "trend-keyword-rank", "-w"],
      { encoding: "utf8", stdio: ["ignore", "pipe", "ignore"], timeout: 15000 }).replace(/[\r\n]+$/, "");
  } catch { v = ""; }
  if (/^[0-9a-fA-F]{16,}$/.test(v) && v.length % 2 === 0) {
    try { const d = Buffer.from(v, "hex").toString("utf8"); if (!d.includes("�")) v = d; } catch {}
  }
  if (!v) throw new Error("키체인에서 공통 비밀번호를 읽지 못했어요(사본을 만들지 않아요)");
  return v;
}

// 바뀐 파일만 올리기(12/15 · 총괄 · 몰림 줄이기): 같은 salt 를 이어 쓰고, 내용(JSON)이 지난번과 같으면 지난 암호문을 그대로 둬요
// → wrangler 가 해시가 같은 파일은 올리지 않아요. 기록(파일 이름 → 내용 해시)은 맥의 logs/ 에만(올리지 않음).
const STATE = join(HERE, "logs", "snapshot_enc_state.json");
const REUSE = new Map();   // 내용 해시 → 지난 암호문
const SEALED = new Map();  // 이번 암호문 → 내용 해시
function sha(str) { return createHash("sha256").update(str, "utf8").digest("hex"); }
function opens(key, txt) {  // 지난 사본 파일이 이 열쇠로 풀리는지(비밀번호가 바뀌었으면 이어 쓰지 않음)
  try {
    const raw = Buffer.from(String(txt).split(".")[2], "base64");
    const d = createDecipheriv("aes-256-gcm", key, raw.subarray(0, 12));
    d.setAuthTag(raw.subarray(raw.length - 16));
    gunzipSync(Buffer.concat([d.update(raw.subarray(12, raw.length - 16)), d.final()]));
    return true;
  } catch { return false; }
}
function prevSalt() {
  try {
    const st = JSON.parse(readFileSync(STATE, "utf8"));
    const lk = JSON.parse(readFileSync(join(OUT, "lock.json"), "utf8"));
    if (st && lk && st.salt && st.salt === lk.salt && st.files && typeof st.files === "object") return st;
  } catch {}
  return null;
}
function loadReuse(st, key) {
  if (!st || !existsSync(join(OUT, "data", "learn.enc")) || !opens(key, readFileSync(join(OUT, "data", "learn.enc"), "utf8"))) return 0;
  for (const [name, h] of Object.entries(st.files)) {
    const f = join(OUT, "data", name);
    if (/^[A-Za-z0-9_.-]+\.enc$/.test(name) && typeof h === "string" && existsSync(f)) REUSE.set(h, readFileSync(f, "utf8"));
  }
  return REUSE.size;
}

function seal(key, salt, obj) {
  const js = JSON.stringify(obj), h = sha(salt.toString("base64") + "\n" + js);
  if (REUSE.has(h)) { const old = REUSE.get(h); SEALED.set(old, h); return old; }
  const out = sealNew(key, salt, js);
  SEALED.set(out, h);
  return out;
}

function sealNew(key, salt, js) {
  const gz = gzipSync(Buffer.from(js, "utf8"), { level: 9 });
  const iv = randomBytes(12);
  const c = createCipheriv("aes-256-gcm", key, iv);
  const ct = Buffer.concat([c.update(gz), c.final()]);
  return "v1." + salt.toString("base64") + "." + Buffer.concat([iv, ct, c.getAuthTag()]).toString("base64");
}

function thumbData(rel) {  // 브리프 카드 썸네일(weekly_brief/thumbs/) → 작게(긴 변 360 · JPEG) 줄여 data: 주소 · 암호화 사본 안에만
  const m = String(rel || "").match(/^thumbs\/([0-9A-Za-z_-]{4,64})\.(jpg|jpeg|png|webp)$/);
  if (!m) return null;
  const src = join(BRIEF_DIR, "thumbs", `${m[1]}.${m[2]}`);
  if (!existsSync(src) || statSync(src).size > 3 * 1024 * 1024) return null;
  const out = join(TMP, `thumb_${m[1]}.jpg`);
  try {
    execFileSync("/usr/bin/sips", ["-Z", "360", "-s", "format", "jpeg", "-s", "formatOptions", "70", src, "--out", out], { stdio: "ignore", timeout: 30000 });
    const b = readFileSync(out);
    rmSync(out, { force: true });
    return b.length <= 300 * 1024 ? "data:image/jpeg;base64," + b.toString("base64") : null;
  } catch { return null; }
}

// 표지 그림(12/8 · 총괄 '그림 없음 해결'): TikTok · Instagram 썸네일 주소는 서명이 만료(403)돼요. 맥에 받아 둔 그림
// (data/thumbs/tt|ig/<id>.jpg · thumbs.py)을 더 작게(긴 변 160 · JPEG) 줄여 data: 로 — 암호화 자료 안에만 · 대시보드 탭 ③ 에 보이는 몫만.
const MEDIA_DIR = join(HERE, "data", "thumbs");
const mediaCache = new Map();
function mediaThumb(rel) {
  const m = String(rel || "").match(/^(tt|ig|bl|dy|cn)\/([0-9A-Za-z_-]{1,40})\.jpg$/);
  if (!m) return null;
  if (mediaCache.has(rel)) return mediaCache.get(rel);
  let out = null;
  const src = join(MEDIA_DIR, m[1], `${m[2]}.jpg`);
  if (existsSync(src) && statSync(src).size <= 3 * 1024 * 1024) {
    const tmp = join(TMP, `media_${m[1]}_${m[2]}.jpg`);
    try {
      execFileSync("/usr/bin/sips", ["-Z", "160", "-s", "format", "jpeg", "-s", "formatOptions", "60", src, "--out", tmp], { stdio: "ignore", timeout: 30000 });
      const b = readFileSync(tmp);
      if (b.length <= 40 * 1024) out = "data:image/jpeg;base64," + b.toString("base64");
    } catch { out = null; }
    rmSync(tmp, { force: true });
  }
  mediaCache.set(rel, out);
  return out;
}
const newest = (vs) => (vs || []).slice().sort((a, b) => String(b.published || "").localeCompare(String(a.published || "")));
// 학습 채널 카드용(12/8 · report_china 와 같은 칸 이름): 최근 3개 {url, title, thumb, published "YYYY-MM-DD", views, likes} + new_7d
const cleanU = (u) => { u = String(u || ""); return /youtube\.com\/watch\?/.test(u) ? u.replace(/[&#].*$/, "") : u.split(/[?#]/)[0]; };
const day10 = (t) => (typeof t === "string" && /^\d{4}-\d{2}-\d{2}/.test(t) ? t.slice(0, 10) : null);
// ★ 취향(taste · stars) · 🎯 닮음(like_us 0~3 · like_us_lv · like_us_why 겹친 태그 최대 3 · # 없이 · 우리 팀 영상은 null) — 점수와 태그만(12/8)
const scoreF = (v) => ({ taste: v.taste ?? null, stars: v.stars ?? null, like_us: v.like_us ?? null, like_us_lv: v.like_us_lv ?? null,
  like_us_why: Array.isArray(v.like_us_why) ? v.like_us_why.slice(0, 3).map((x) => String(x).replace(/^#/, "")) : [] });
const slimV = (c, v) => ({ url: cleanU(v.url), title: v.title || "", title_fallback: v.title_fallback || undefined, ko_title: v.ko_title || undefined, thumb: v.thumb || null, published: day10(v.published),
  views: c.platform === "douyin" ? null : (v.views ?? null), likes: c.platform === "douyin" ? (v.likes ?? v.views ?? null) : (v.likes ?? null), ...scoreF(v) });
const new7 = (c) => { const t0 = Date.now() - 7 * 864e5; return (c.videos || []).filter((v) => v.published && Date.parse(v.published) >= t0).length; };
function embedThumbs(report) {  // 이번 달 TOP(늘어난 수 · 취향 순 위 20씩) + 우리 팀(30까지) + 학습 채널 → thumb 를 작은 그림으로
  let n = 0;
  const put = (x) => { if (x && x.thumb_local) { const d = mediaThumb(x.thumb_local); if (d) { x.thumb = d; n++; } } };
  for (const p of ["tiktok", "instagram"]) {
    for (const items of Object.values(((report.monthly || {}).data || {})[p] || {})) {
      if (!Array.isArray(items)) continue;
      const pick = new Set([
        ...items.slice().sort((a, b) => (b.gain || 0) - (a.gain || 0)).slice(0, 20),
        ...items.slice().sort((a, b) => (b.taste ?? -1) - (a.taste ?? -1)).slice(0, 20),
        ...items.filter((x) => x.own).slice(0, 30),
      ]);
      pick.forEach(put);
    }
  }
  for (const p of ["tiktok", "instagram"]) ((report.recs || {})[p] || []).forEach(put);
  for (const p of ["tiktok", "instagram"]) for (const rows of Object.values(((report.recs_periods || {})[p]) || {})) if (Array.isArray(rows)) rows.forEach(put);  // ③ 기간별(12/16)
  for (const rows of Object.values(((report.recs_periods || {}).china) || {})) if (Array.isArray(rows)) rows.forEach(put);
  for (const L of [report.recs_periods_views || {}, report.recs_periods_vph || {}])  // 누적 · 시간당 목록(12/16 · 표지는 today · week · month · all 만)
    for (const p of ["tiktok", "instagram", "china"]) for (const k of ["today", "week", "month", "all"]) ((L[p] || {})[k] || []).forEach(put);
  for (const c of report.channels || []) if (c.personal) (c.reels || []).slice(0, 12).forEach(put);  // IG 개인 계정 릴스 표지(12/8)  // 이번 달 추천(12/8 · 30개씩)
  ((report.recs || {}).china || []).forEach(put);
  for (const c of report.channels || []) if (c.learned && c.platform === "tiktok") put(c);
  // 학습 채널(TikTok · Instagram)의 최근 영상 3개 그림도(12/8 · ③ '학습시킨 채널' 카드 · 서명 주소가 만료돼서)
  for (const c of report.channels || []) if (c.learned && (c.platform === "tiktok" || c.platform === "instagram")) newest(c.videos).slice(0, 3).forEach(put);
  // 빌리 · 도우인(12/8 · 표지 주소가 만료되거나 다른 곳에서 막혀요): 채널 그림 + 채널마다 숫자 위 12개 영상만
  for (const c of report.channels || []) if (c.platform === "bilibili" || c.platform === "douyin") {
    put(c);
    (c.videos || []).slice().sort((a, b) => (b.views || 0) - (a.views || 0)).slice(0, 12).forEach(put);
  }
  return n;
}

function briefs() {
  const files = {}, dates = new Set(), thumbs = {};
  if (!existsSync(BRIEF_DIR)) return { files, dates: [], thumbs };
  for (const f of readdirSync(BRIEF_DIR)) {
    const m = f.match(/^(latest|[0-9]{4}-[0-9]{2}-[0-9]{2})\.(md|json)$/);
    if (!m) continue;
    const p = join(BRIEF_DIR, f), st = statSync(p);
    if (!st.isFile() || st.size > 512 * 1024) continue;
    const e = files[m[1]] || (files[m[1]] = { text: null, cards: null });
    if (m[2] === "md") Object.assign(e, { file: f, text: readFileSync(p, "utf8"), updated: new Date(st.mtimeMs + 9 * 3600e3).toISOString().slice(0, 16) });
    else {
      try {
        const d = JSON.parse(readFileSync(p, "utf8"));
        if (d && d.version === 2 && Array.isArray(d.sections)) {
          delete d.auto_learn;  // 12/21: '자동 학습' 한 줄은 맥 탭에서만(보기 사본에는 안 실음 · 총괄)
          e.cards = d;
          for (const sec of d.sections) for (const pl of sec.platforms || []) for (const it of pl.items || [])
            if (it && it.thumb_local && !(it.thumb_local in thumbs)) thumbs[it.thumb_local] = thumbData(it.thumb_local);
        }
      } catch { /* 깨진 json 은 건너뜀 */ }
    }
    if (m[1] !== "latest") dates.add(m[1]);
  }
  return { files, dates: [...dates].sort().reverse().slice(0, 60), thumbs };
}

function envValues() {  // 루트 .env 값(키 · 토큰) — 사본에 섞이지 않았는지 찾아보려고만 씀
  const p = join(HERE, "..", ".env");
  if (!existsSync(p)) return [];
  return readFileSync(p, "utf8").split("\n").map((l) => l.split("=").slice(1).join("=").trim().replace(/^["']|["']$/g, "")).filter((v) => v.length >= 8);
}

function check(dir, pw, report) {
  const needles = [pw, ...envValues()];
  const team = [];
  for (const c of report.channels || []) {  // 채널 · 계정 이름과 영상 제목 몇 개(평문이 남았는지 보는 표본)
    if (c.handle && c.handle.length >= 5) team.push(c.handle);
    for (const v of (c.videos || []).slice(0, 2)) if ((v.title || "").length >= 12) team.push(v.title.slice(0, 24));
    if (team.length > 400) break;
  }
  try {  // 🎵 음악 추천의 씨앗 곡 이름(because · 팀 자료)도 평문 표본에(12/8)
    const m = JSON.parse(readFileSync(join(HERE, "..", "music_taste", "out", "recs.json"), "utf8"));
    for (const it of (m.items || []).slice(0, 60)) for (const b of (it.because || [])) if ((b.title || "").length >= 10) team.push(b.title);
  } catch { /* 없으면 건너뜀 */ }
  try {  // 🏆 전체 기간의 우리 팀 영상 제목도 평문 표본에(12/8)
    const a = JSON.parse(readFileSync(join(HERE, "data", "alltime_export.json"), "utf8"));
    for (const v of Object.values(a.platforms || {})) for (const x of (v.items || []).filter((x) => x.own).slice(0, 20)) if ((x.title || "").length >= 12) team.push(x.title.slice(0, 24));
  } catch { /* 없으면 건너뜀 */ }
  const bad = [];
  for (const f of readdirSync(dir, { recursive: true })) {
    const p = join(dir, String(f));
    if (!statSync(p).isFile()) continue;
    const s = readFileSync(p, "utf8");
    if (statSync(p).size > MAX_FILE) bad.push(`${f}: 25MB 넘음`);
    if (needles.some((n) => n && s.includes(n))) bad.push(`${f}: 비밀값이 들어 있음`);
    const hit = team.find((t) => s.includes(t));  // 모든 파일(index.html · 404.html 포함)
    if (hit) bad.push(`${f}: 평문 팀 자료가 들어 있음`);
  }
  if (!existsSync(join(dir, "data", "report.enc"))) bad.push("data/report.enc 없음");
  return bad;
}

const pw = password();
const report = JSON.parse(readFileSync(join(HERE, "web", "report.json"), "utf8"));
const st0 = prevSalt();
let salt = st0 ? Buffer.from(st0.salt, "base64") : randomBytes(16);
let key = pbkdf2Sync(Buffer.from(pw, "utf8"), salt, ITER, 32, "sha256");
if (st0 && !loadReuse(st0, key)) {  // 지난 사본이 이 비밀번호로 안 풀림 → 새 salt · 전부 새로
  salt = randomBytes(16);
  key = pbkdf2Sync(Buffer.from(pw, "utf8"), salt, ITER, 32, "sha256");
}
rmSync(TMP, { recursive: true, force: true });
mkdirSync(join(TMP, "data"), { recursive: true });
const html = readFileSync(join(HERE, "web", "index.html"), "utf8")
  .replace("</head>", '<script>window.SNAPSHOT=true</script>\n<meta name="robots" content="noindex, nofollow">\n</head>');
if (!html.includes("window.SNAPSHOT=true")) throw new Error("index.html 에 </head> 가 없어요");
writeFileSync(join(TMP, "index.html"), html);
writeFileSync(join(TMP, "lock.json"), JSON.stringify({ encrypted: true, salt: salt.toString("base64"), iter: ITER, built: new Date().toISOString() }));
const nThumb = embedThumbs(report);
const rep = seal(key, salt, report);
writeFileSync(join(TMP, "data", "report.enc"), rep);
writeFileSync(join(TMP, "data", "brief.enc"), seal(key, salt, briefs()));
// 비슷한 채널 추천 후보(12/8 · suggest.py · 대시보드 🏠 '찾아온 후보' · 작은 파일 하나 + 플랫폼별 부분)
const SG = report.suggest || {};
const sgItems = (Array.isArray(SG.items) ? SG.items : []).map((x) => ({ ...x, evidence: (x.evidence || []).map((e) => ({ ...e, video_url: e.video_url ? cleanU(e.video_url) : null })) }));
const sgPart = (p) => ({ at: SG.at || null, rule: SG.rule || null, n: (SG.by_platform || {})[p] ?? 0, items: sgItems.filter((x) => x.platform === p) });
writeFileSync(join(TMP, "data", "suggest.enc"), seal(key, salt, { at: SG.at || null, rule: SG.rule || null, items: sgItems, n_total: SG.n_total ?? 0,
  by_platform: SG.by_platform || {}, total_by_platform: SG.total_by_platform || {}, sources: SG.sources || {}, wait_resolve: SG.wait_resolve ?? 0, excluded: SG.excluded || {} }));
const slimP = (o) => Object.fromEntries(Object.entries(o || {}).filter(([, rows]) => Array.isArray(rows))
  .map(([k, rows]) => [k, rows.map(({ thumb_local, channel_id, taste_hit, ...v }) => ({ ...v, url: cleanU(v.url) }))]));
// 플랫폼별 가벼운 자료(2026-12-08 · 총괄 · 대시보드 플랫폼 탭 ③ 이 하나만 읽게 · report.enc 는 그대로)
for (const p of ["youtube", "tiktok", "instagram"]) {
  const M = report.monthly || {}, W = report.wide || {};
  writeFileSync(join(TMP, "data", `report_${p}.enc`), seal(key, salt, {
    platform: p, generated_at: report.generated_at || null, rebuilt_at: report.rebuilt_at || null,
    channels: (report.channels || []).filter((c) => (c.platform || "youtube") === p)
      .map((c) => c.learned ? { ...c, recent: c.personal && !(c.videos || []).length  // IG 개인 계정: 부계정으로 읽은 릴스 화면 순서 앞 3개(올린 날짜 없음)
        ? (c.reels || []).slice(0, 3).map((r) => ({ url: cleanU(r.url), title: "", thumb: r.thumb || null, published: null, views: r.views ?? null, likes: null,
            found: r.found || null, found_days: r.found_days ?? null, cmp: r.cmp || null, gain_day: r.gain_day ?? null, mult: r.mult ?? null, small: r.small ? 1 : null, pinned: r.pinned ? 1 : null, stale: r.stale ? 1 : null }))  // 발견일 · 하루 증가 · 평소의 N배(12/8)
        : newest(c.videos).slice(0, 3).map((v) => slimV(c, v)), new_7d: new7(c) } : c),  // 학습 채널 카드(12/8)
    monthly: { months: M.months || [], first: (M.first || {})[p] || null, keep: M.keep, rule: M.rule, data: { [p]: (M.data || {})[p] || {} } },
    wide: { rule: W.rule, months: W.months || [], data: { [p]: (W.data || {})[p] || {} }, status: { [p]: (W.status || {})[p] || null } },
    team_pos: report.team_pos && report.team_pos[p] ? { ...report.team_pos[p], rule: report.team_pos.rule, built: report.team_pos.built } : null,
    buzz: report.buzz || null,
    learned: report.learned || [],
    recs: (Array.isArray((report.recs || {})[p]) ? report.recs[p] : []).map(({ thumb_local, channel_id, taste_hit, ...v }) => ({ ...v, url: cleanU(v.url) })),  // ③ 이번 달 추천 영상(12/8 · 1위부터 · 칸 = monthly 줄 + why · platform · src · rank)
    recs_rule: (report.recs || {}).rule || null,
    recs_periods: Object.fromEntries(Object.entries(((report.recs_periods || {})[p]) || {}).filter(([, rows]) => Array.isArray(rows))
      .map(([k, rows]) => [k, rows.map(({ thumb_local, channel_id, taste_hit, ...v }) => ({ ...v, url: cleanU(v.url) }))])),  // ③ 기간별(12/16 · 키 = today · week · month · all · YYYY-MM · 줄 = recs 와 같음)
    recs_periods_keys: (report.recs_periods || {}).keys || null, recs_periods_rule: (report.recs_periods || {}).rule || null,
    recs_periods_views: slimP((report.recs_periods_views || {})[p]), recs_periods_vph: slimP((report.recs_periods_vph || {})[p]),  // 후보 전체 누적 · 시간당 순 30(12/16)
    suggest: sgPart(p),  // 비슷한 채널 추천 후보 중 이 플랫폼(12/8 · ③ '닮은 후보 N')
    learn_gain: report.learn_gain || null,  // 🏠 '+N' 요약(2026-12-08)  // 최근 학습한 채널(모든 플랫폼 · 최근 10 · 2026-12-08)
  }));
}
// 빌리 · 도우인 탭 ③(12/8 · 대시보드와 맞춘 형식 · report_china.enc 하나 · 작게)
{
  const isCn = (x) => x && (x.platform === "bilibili" || x.platform === "douyin");
  const day = (t) => (typeof t === "string" && /^\d{4}-\d{2}-\d{2}/.test(t) ? t.slice(0, 10) : null);
  const clean = (u) => String(u || "").split(/[?#]/)[0];
  const vids = (c) => (c.videos || []).slice().sort((a, b) => String(b.published || "").localeCompare(String(a.published || ""))).slice(0, 30)
    .map((v) => ({ url: clean(v.url), title: v.title || "", ko_title: v.ko_title || undefined, thumb: v.thumb || null, published: day(v.published),
      views: c.platform === "douyin" ? null : (v.views ?? null), likes: c.platform === "douyin" ? (v.likes ?? v.views ?? null) : (v.likes ?? null), ...scoreF(v) }));
  const channels = (report.channels || []).filter(isCn).map((c) => ({ id: c.id, platform: c.platform, title: c.title || null, handle: c.handle || null,
    url: clean(c.url), thumb: c.thumb || null, stats: { subs: (c.stats || {}).subs ?? null }, learned: !!c.learned, learned_at: c.learned_at || null,
    own: !!c.own, videos: vids(c), recent: vids(c).slice(0, 3), new_7d: new7(c) }));
  const feed = channels.flatMap((c) => c.videos.map((v) => ({ platform: c.platform, ...v, channel: c.title })))
    .sort((a, b) => (b.views ?? b.likes ?? 0) - (a.views ?? a.likes ?? 0)).slice(0, 100);
  writeFileSync(join(TMP, "data", "report_china.enc"), seal(key, salt, { platform: "china", generated_at: report.generated_at || null,
    rebuilt_at: report.rebuilt_at || null, channels, feed, learned: (report.learned || []).filter(isCn), learn_gain: report.learn_gain || null,
    recs: ((report.recs || {}).china || []).map((v) => ({ rank: v.rank, platform: v.platform, url: clean(v.url), title: v.title || "", ko_title: v.ko_title || undefined,
      thumb: v.thumb || null, channel: v.channel || null, published: day(v.published), views: v.views ?? null, likes: v.likes ?? null, gain: v.gain ?? null,
      metric: v.metric || null, own: false, why: v.why || "", ...scoreF(v) })), recs_rule: (report.recs || {}).rule || null,
    recs_periods: Object.fromEntries(Object.entries(((report.recs_periods || {}).china) || {}).map(([k, rows]) => [k, rows.map((v) => ({ rank: v.rank, platform: v.platform,
      url: clean(v.url), title: v.title || "", ko_title: v.ko_title || undefined, thumb: v.thumb || null, published: v.published || null, views: v.views ?? null,
      likes: v.likes ?? null, metric: v.metric || null, score: v.score ?? null, total: v.total ?? null, per_hour: v.per_hour ?? null, own: false, why: v.why || "", ...scoreF(v) }))])),
    recs_periods_views: slimP((report.recs_periods_views || {}).china), recs_periods_vph: slimP((report.recs_periods_vph || {}).china) }));  // 12/16  // ③ 기간별(12/16 · 자료가 되는 키만)
}
// ★ 가벼운 취향(12/8 · 총괄 · 대시보드 ①② · ◆ 가 브라우저에서 ★ 계산 · 형식은 대시보드 README 와 같음)
// 태그 → 가중치(위 300 · 개인 저장 몫 뺌) · IP 이름 · 짧은 영상 가산 · ★ 기준만 — 계정 이름 · 우리 팀 자료 · 개인 좋아요 계정 목록은 넣지 않아요
try {
  const P = JSON.parse(readFileSync(join(HERE, "taste_profile.json"), "utf8"));
  const tags = P.lite_tags || {}, num = (x) => (typeof x === "number" && isFinite(x) ? x : null);
  const clip = (o, n) => Object.fromEntries(Object.entries(o || {}).filter(([k, w]) => typeof k === "string" && k.length <= 60 && num(w) && w > 0).slice(0, n));
  const ips = Object.entries(P.ip_text || {}).filter(([k, v]) => typeof k === "string" && typeof v === "string")
    .map(([k, v]) => ({ name: v, keys: k === v ? [] : [k], w: num(tags[v]) ?? 0.5 }));
  const china = clip(P.china_tags, 60);
  writeFileSync(join(TMP, "data", "taste_lite.enc"), seal(key, salt, { version: 1, made_at: P.built || null, tags: clip(tags, 300),
    by_platform: Object.keys(china).length ? { china: { tags: china } } : undefined, ips,
    length: { short_w: 0.25, lo: num((P.duration || {}).lo), hi: num((P.duration || {}).hi), med: num((P.duration || {}).med) }, cut: [0.8, 1.5, 2.2],
    rule: "계정 추적 ★ 와 같은 재료(좋아요 · 저장 해시태그 · 우리 분야 씨앗 · 👍 · 학습 채널) · log 가중치(가장 큰 것 1) · 개인 저장 · 계정 이름은 뺌" }));
} catch (e) { console.log("taste_lite 건너뜀:", String(e.message || e).slice(0, 80)); }
// 🏠 학습 칸용 아주 작은 파일(12/8 · report_instagram.enc 가 표지 그림으로 커져서 · learned · learn_gain 만)
writeFileSync(join(TMP, "data", "learn.enc"), seal(key, salt, { generated_at: report.generated_at || null, rebuilt_at: report.rebuilt_at || null,
  learned: report.learned || [], learn_gain: report.learn_gain || null,
  // 🏠 자동 학습 한 줄(12/21 · 숫자만 · 대시보드 '자동 학습 N곳 · 이번 주 새로 · 통과 · 탈락')
  auto_learn: report.auto_learn ? { learning: report.auto_learn.learning ?? null, trial: report.auto_learn.trial ?? null,
    week: report.auto_learn.week ? { added: report.auto_learn.week.added ?? null, pass: report.auto_learn.week.pass ?? null, out: report.auto_learn.week.out ?? null,
      search_cands: report.auto_learn.week.search_cands ?? null, search_in: report.auto_learn.week.search_in ?? null, search_pass: report.auto_learn.week.search_pass ?? null } : null,
    share: report.auto_learn.share ?? null } : null,
  // 🏠 최근 넣은 참고 영상(12/15 · 대시보드 부탁 · 우리 팀 영상 빼고 20개 · 메모는 사용자가 쓴 글이라 이 암호화 안에만)
  refs: (report.refs || []).filter((r) => !r.own && /^https:\/\/(www\.)?(youtube\.com|youtu\.be|tiktok\.com|instagram\.com)\//.test(r.url || "")).slice(0, 20).map((r) => ({  // 12/16 Instagram 릴스 더함
    platform: r.platform, id: r.id, url: r.url, channel: r.channel || null, title: r.title || null, added_at: r.added_at || null,
    status: r.status || null, memo: r.memo || null, note: r.note || null, uploader: r.uploader || null, media: r.media || null, song: r.song || null,
    wait_why: r.wait_why || null, via: r.via || null,  // 12/20 'inbox' = 접수함으로 들어온 것(작은 태그 · 대시보드)  // 12/17: 기다리는 까닭(몫 · 막힘 · IG 다시 시도) · 화면 표시는 대시보드 guide.html
    ai: r.ai ? [r.ai.genre, r.ai.story, r.ai.reaction && "💬 " + r.ai.reaction].filter(Boolean).join(" · ").slice(0, 160) || null : null,
    // 12/21 설명란 통일(키워드 video_explain.json 과 같은 칸 이름 · 없는 칸은 null → 화면이 줄을 숨김)
    explain: (r.ai && (r.ai.summary || r.ai.basis)) || r.research ? { summary: r.ai?.summary || null, what: r.ai?.what || null, hook_3s: r.ai?.hook_3s || null,
      why: r.ai?.why || null, top_comments: Array.isArray(r.ai?.top_comments) ? r.ai.top_comments.slice(0, 3) : [], context: r.ai?.context || null,
      genre: r.ai?.genre || null, basis: r.ai?.basis || null,
      // 12/21 레퍼런스 메모 엮기 · '조사 바람' 결과(자료형식: 계정추적_보기사본_자료형식.md) · 출처 주소는 http(s) 만
      memo: r.memo || null, memo_used: !!r.ai?.memo_used,
      research: r.research && (r.research.status === "found" || r.research.status === "not_found") ? {
        summary: r.research.summary || null, status: r.research.status, at: r.research.at || null,
        sources: (r.research.sources || []).filter((x) => x && /^https?:\/\/[^\s"'<>\\]+$/.test(x.url || "")).slice(0, 3).map((x) => ({ title: String(x.title || x.url).slice(0, 120), url: x.url })) } : null } : null })),
  taste_channels: report.taste_channels ? { ...report.taste_channels, items: (report.taste_channels.items || []).map((x) =>
    Object.fromEntries(Object.entries({ ...x, url: cleanU(x.url) }).filter(([, v]) => v !== null && v !== undefined && v !== false && !(Array.isArray(v) && !v.length)))) } : null }));  // 취향 학습에 쓰는 채널 전부(기준 · 학습 · 👍 · 시험 · 우리 팀 · 추적 · 정렬 재료 · 12/8)
// 🎵 음악 취향 추천(12/8 · 음악 팀 부탁 · music_taste/out/recs.json · because 에 씨앗 곡 = 팀 자료 → 암호화로만 · 형식 music_taste/자료형식_music.md)
// 파일이 없거나 깨졌으면 지난 사본의 music.enc 를 그대로 둬요(파일마다 salt 가 들어 있어 그대로 풀려요).
{
  const src = join(HERE, "..", "music_taste", "out", "recs.json"), dst = join(TMP, "data", "music.enc");
  let done = false;
  try {
    if (existsSync(src) && statSync(src).size <= 8 * 1024 * 1024) {
      const m = JSON.parse(readFileSync(src, "utf8"));
      if (m && typeof m === "object" && Array.isArray(m.items)) { writeFileSync(dst, seal(key, salt, m)); done = true; }
    }
  } catch { done = false; }
  if (!done && existsSync(join(OUT, "data", "music.enc"))) copyFileSync(join(OUT, "data", "music.enc"), dst);
}
// 🏆 TOP '전체 기간(2024~)'(12/8 · 총괄 · alltime.py → data/alltime_export.json · 우리 팀 영상 포함 → 암호화로만)
// TikTok · Instagram 의 thumb_local 은 작은 data: 그림으로(서명 주소 만료 대비 · YouTube 는 i.ytimg 그대로). 없거나 깨졌으면 지난 사본 그대로.
{
  const src = join(HERE, "data", "alltime_export.json"), dst = join(TMP, "data", "alltime.enc");
  let done = false;
  try {
    if (existsSync(src) && statSync(src).size <= 20 * 1024 * 1024) {
      const a = JSON.parse(readFileSync(src, "utf8"));
      if (a && typeof a === "object" && a.platforms && typeof a.platforms === "object") {
        const tfiles = {};
        for (const [p, v] of Object.entries(a.platforms)) {
          let nThumb = 0;  // 그림은 플랫폼마다 위 400줄만(줄은 metric 순으로 와요)
          const th = {};
          for (const x of (v && Array.isArray(v.items) ? v.items : [])) {
            if (p !== "youtube") {  // 12/8 대시보드 부탁: TikTok · IG 그림은 따로 파일로(줄의 thumb 는 null · id 는 그대로)
              const d = x.thumb_local && nThumb < 400 ? mediaThumb(x.thumb_local) : null;
              if (d && x.id) { th[String(x.id)] = d; nThumb++; }
              x.thumb = null;
            }
            x.url = cleanU(x.url);
          }
          if (p !== "youtube") tfiles[p] = th;
        }
        writeFileSync(dst, seal(key, salt, a)); done = true;
        for (const [p, th] of Object.entries(tfiles)) {
          if (!/^(tiktok|instagram)$/.test(p)) continue;
          writeFileSync(join(TMP, "data", `alltime_thumbs_${p}.enc`), seal(key, salt, { at: a.at || null, thumbs: th }));
        }
      }
    }
  } catch { done = false; }
  if (!done) for (const f of ["alltime.enc", "alltime_thumbs_tiktok.enc", "alltime_thumbs_instagram.enc"]) {
    if (existsSync(join(OUT, "data", f))) copyFileSync(join(OUT, "data", f), join(TMP, "data", f));
  }
}
// ⏱ 시간당 조회수 v2 묶음(12/8 · vph.py → data/vph_export.json · 영상 id 별 published · vph · vph_avg · age_x · vph_at · views · 키워드 vph.py 가 읽음)
// 우리 팀 영상 id 가 섞여 있어 암호화로만. 없거나 깨졌으면 지난 사본 그대로.
{
  const src = join(HERE, "data", "vph_export.json"), dst = join(TMP, "data", "vph.enc");
  let done = false;
  try {
    if (existsSync(src) && statSync(src).size <= 20 * 1024 * 1024) {
      const v = JSON.parse(readFileSync(src, "utf8"));
      if (v && typeof v === "object" && v.youtube && typeof v.youtube === "object") { writeFileSync(dst, seal(key, salt, v)); done = true; }
    }
  } catch { done = false; }
  if (!done && existsSync(join(OUT, "data", "vph.enc"))) copyFileSync(join(OUT, "data", "vph.enc"), dst);
}
writeFileSync(join(TMP, "_headers"), "/*\n  Cache-Control: no-store\n  X-Content-Type-Options: nosniff\n  Referrer-Policy: no-referrer\n  X-Robots-Tag: noindex, nofollow\n");
// _worker.js(Pages 고급 모드): 모든 응답에 위 머리글을 직접 붙이고(_headers 가 안 붙는 경우 대비),
// lock.json · data/* 에만, 그리고 대시보드 두 출처에서 온 요청에만 CORS 를 허락해요. 다른 경로 · 출처는 그대로.
writeFileSync(join(TMP, "_worker.js"), `const ALLOW = new Set(["https://ghscontents.pages.dev", "https://trend-dashboard-df3.pages.dev"]);
const BASE = { "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "X-Robots-Tag": "noindex, nofollow" };
export default {
  async fetch(req, env) {
    const url = new URL(req.url), o = req.headers.get("Origin") || "";
    const shared = url.pathname === "/lock.json" || url.pathname.startsWith("/data/");
    const cors = shared && ALLOW.has(o);
    if (req.method === "OPTIONS") {
      return new Response(null, { status: cors ? 204 : 403, headers: cors ? { ...BASE, "Access-Control-Allow-Origin": o, "Access-Control-Allow-Methods": "GET, HEAD", "Access-Control-Max-Age": "600", "Vary": "Origin" } : BASE });
    }
    if (req.method !== "GET" && req.method !== "HEAD") return new Response("", { status: 405, headers: BASE });
    const res = await env.ASSETS.fetch(req);
    const out = new Response(res.body, res);
    for (const [k, v] of Object.entries(BASE)) out.headers.set(k, v);
    if (shared) out.headers.append("Vary", "Origin");
    if (cors) out.headers.set("Access-Control-Allow-Origin", o);
    else out.headers.delete("Access-Control-Allow-Origin");  // Pages 기본값(*) 지움 — 대시보드 두 출처만
    return out;
  },
};
`);
for (const f of ["favicon.ico", "favicon-32.png", "icon-192.png", "apple-touch-icon-180.png"]) {  // 탭 아이콘(12/15 · 평문 그림 · 팀 자료 아님)
  if (existsSync(join(HERE, "web", f))) copyFileSync(join(HERE, "web", f), join(TMP, f));
}
writeFileSync(join(TMP, "robots.txt"), "User-agent: *\nDisallow: /\n");
writeFileSync(join(TMP, "404.html"), '<!doctype html><meta charset="utf-8"><meta name="robots" content="noindex"><title>없는 주소</title><p>없는 주소예요. <a href="/">계정 추적 보기 사본</a></p>');
const bad = check(TMP, pw, report);
if (bad.length) {
  rmSync(TMP, { recursive: true, force: true });
  console.error("사본 점검 실패(만들지 않음): " + bad.join(" · "));
  process.exit(2);
}
const files = {};
let reused = 0, fresh = 0;
for (const name of readdirSync(join(TMP, "data"))) {
  if (!name.endsWith(".enc")) continue;
  const h = SEALED.get(readFileSync(join(TMP, "data", name), "utf8"));
  if (!h) continue;  // 지난 사본에서 그대로 복사한 것(음악 · 전체 기간 대비책)
  files[name] = h;
  if (REUSE.has(h)) reused++; else fresh++;
}
rmSync(OUT, { recursive: true, force: true });
renameSync(TMP, OUT);
try { mkdirSync(join(HERE, "logs"), { recursive: true }); writeFileSync(STATE, JSON.stringify({ salt: salt.toString("base64"), files })); } catch {}
console.log(`보기 사본 생성: report ${Math.round(rep.length / 1024)}KB(암호화) · 표지 그림 ${nThumb}개 · 암호 파일 새로 ${fresh} · 그대로 ${reused} · 점검 통과`);
