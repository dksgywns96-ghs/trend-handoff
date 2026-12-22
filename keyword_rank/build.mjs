// 사용: SITE_PASSWORD=... node build.mjs [출력폴더=site]
//       SITE_PASSWORD=... node build.mjs --check <data.json>  (비밀번호가 맞는지만 확인)
// 수집 기록을 AES-256-GCM(PBKDF2-SHA256 600,000회)으로 암호화해 정적 사이트를 만든다.
import { readFileSync, writeFileSync, mkdirSync, copyFileSync, existsSync } from 'node:fs';
import { pbkdf2Sync, randomBytes, createCipheriv, createDecipheriv } from 'node:crypto';
import { gzipSync } from 'node:zlib';
import { join, dirname } from 'node:path';
import { homedir } from 'node:os';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const out = process.argv[2] || join(here, 'site');
const pw = (process.env.SITE_PASSWORD || '').normalize('NFC');
if (process.argv[2] === '--check') {
  const f = JSON.parse(readFileSync(process.argv[3], 'utf8'));
  const b = (s) => Buffer.from(s, 'base64'), data = b(f.data);
  const d = createDecipheriv('aes-256-gcm', pbkdf2Sync(pw, b(f.salt), f.iter, 32, 'sha256'), b(f.iv));
  d.setAuthTag(data.subarray(-16));
  try { d.update(data.subarray(0, -16)); d.final(); } catch { process.exit(2); }
  process.exit(0);
}
if (pw.length < 10) {
  console.error('SITE_PASSWORD 는 10자 이상이어야 해요. (공개 링크라 짧은 비밀번호는 대입 공격에 뚫려요)');
  process.exit(1);
}
const json = (...p) => JSON.parse(readFileSync(join(here, ...p), 'utf8'));
// 통합 저장소 클론(맥 설명 작업)이 있으면 그쪽의 최신 AI 설명 · 유행 IP 분석을 쓴다
const repo = process.env.EXPLAIN_REPO || join(homedir(), 'trend-explain-repo');
const opt = (f, alt) => { try { return existsSync(f) ? JSON.parse(readFileSync(f, 'utf8')) : alt; } catch { return alt; } };
const plain = gzipSync(JSON.stringify({
  ...opt(join(repo, 'data', 'keyword_rank', 'history.json'), null) ?? json('history', 'history.json'), dict: json('ip_dict.json'), filters: json('filters.json'),
  explain: opt(join(repo, 'data', 'explain.json'), opt(join(here, 'history', 'explain.json'), {})),
  ipx: opt(join(repo, 'data', 'ip_explain.json'), {}).items || {},
  field: opt(join(here, 'history', 'field.json'), {}),  // '우리 분야'(팀 구독 채널 기준 · Mac 에서 계산)
}));
const iter = 600000, salt = randomBytes(16), iv = randomBytes(12);
const cipher = createCipheriv('aes-256-gcm', pbkdf2Sync(pw, salt, iter, 32, 'sha256'), iv);
const data = Buffer.concat([cipher.update(plain), cipher.final(), cipher.getAuthTag()]);
mkdirSync(out, { recursive: true });
writeFileSync(join(out, 'data.json'), JSON.stringify({
  gz: 1, iter, salt: salt.toString('base64'), iv: iv.toString('base64'), data: data.toString('base64'),
}));
copyFileSync(join(here, 'index.html'), join(out, 'index.html'));
for (const f of ['favicon.ico','favicon-32.png','icon-192.png','apple-touch-icon-180.png']) copyFileSync(join(here, 'icons', f), join(out, f));
writeFileSync(join(out, 'robots.txt'), 'User-agent: *\nDisallow: /\n');
writeFileSync(join(out, '.nojekyll'), '');
console.log('암호화된 사이트를 만들었어요:', out);
