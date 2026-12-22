// 접수함 잠금 풀기(12/20 · 접수함_자료형식.md) — 표준 입력 {"items":[{id,salt,iv,data}]} → 표준 출력 [{id, ok, obj}]
// 비밀번호는 환경 변수 INBOX_PW 로만 받아요(명령줄 · 로그에 남지 않게). 오류 원문은 내보내지 않아요.
import { webcrypto as C } from "node:crypto";

const pw = process.env.INBOX_PW || "";
const b64 = (s) => Buffer.from(String(s || ""), "base64");
let raw = "";
for await (const ch of process.stdin) raw += ch;
let items = [];
try { items = (JSON.parse(raw).items || []).slice(0, 50); } catch { items = []; }
const out = [];
for (const it of items) {
  const id = typeof it?.id === "string" ? it.id.slice(0, 100) : null;
  if (!id) continue;
  try {
    const salt = b64(it.salt), iv = b64(it.iv), data = b64(it.data);
    if (salt.length !== 16 || iv.length !== 12 || data.length < 17 || data.length > 4096 || !pw) throw 0;
    const base = await C.subtle.importKey("raw", new TextEncoder().encode(pw), "PBKDF2", false, ["deriveKey"]);
    const key = await C.subtle.deriveKey({ name: "PBKDF2", hash: "SHA-256", salt, iterations: 200000 }, base,
      { name: "AES-GCM", length: 256 }, false, ["decrypt"]);
    const plain = await C.subtle.decrypt({ name: "AES-GCM", iv }, key, data);
    const obj = JSON.parse(new TextDecoder().decode(plain));
    if (!obj || typeof obj !== "object" || Array.isArray(obj)) throw 0;
    out.push({ id, ok: true, obj });
  } catch {
    out.push({ id, ok: false, obj: null });
  }
}
process.stdout.write(JSON.stringify(out));
