// 내장 브라우저 소리 끄기(사용자 지시 2026-12-08 · 사용자가 따로 사운드 작업 중)
// 쓰는 법: navigate · preview_start · 새 탭으로 페이지를 연 직후마다 javascript_tool 로 이 파일 내용을 그대로 실행.
// 끄고 켜기: 루트 '브라우저_소리.json' 의 "mute" 가 false 면 실행하지 않음(사용자가 🔊 소리 켜기.command 로 바꿈).
(() => {
  const hush = (e) => { try { e.muted = true; e.defaultMuted = true; e.volume = 0; } catch (_) {} };
  const all = () => document.querySelectorAll("video,audio").forEach(hush);
  all();
  if (!window.__ghsMute) {
    window.__ghsMute = true;
    const P = HTMLMediaElement.prototype, play = P.play;
    P.play = function () { hush(this); return play.apply(this, arguments); };
    document.addEventListener("play", (e) => hush(e.target), true);
    document.addEventListener("volumechange", (e) => { if (!e.target.muted) hush(e.target); }, true);
    new MutationObserver(all).observe(document.documentElement, { childList: true, subtree: true });
    for (const k of ["AudioContext", "webkitAudioContext"]) {
      const A = window[k];
      if (!A) continue;
      A.prototype.resume = function () { return Promise.resolve(); };
      const W = function (...a) { const c = new A(...a); try { c.suspend(); } catch (_) {} return c; };
      W.prototype = A.prototype;
      window[k] = W;
    }
  }
  return "🔇 muted " + document.querySelectorAll("video,audio").length;
})()
