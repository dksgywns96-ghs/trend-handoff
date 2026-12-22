# 플랫폼 정체성 층 — 대시보드 적용 안내 (붙이기용)

> 쓴 곳: 디자인 세션 · 2026-12-08 · 총괄 승인(`design_공통기준.md` '플랫폼 정체성 층' 절)
> 받는 곳: **트렌드 대시보드 세션**(적용은 총괄 신호 뒤) · 디자인 세션은 대시보드 코드를 **읽기만** 했어요.
> 원본: `design_플랫폼정체성.css`(색 · 크기 변수) · `design_플랫폼정체성.md`(까닭) · `design_mockup/index.html`(시안)
> 기준으로 읽은 코드: 커밋 `3465628` + 대시보드 세션이 작업 중인 변경(`static/guide.html` 의 alive.gif · 맥 확인 부분 · 2026-12-08 오전). 붙일 때 줄 번호 대신 **아래에 적은 글자(앵커)** 로 찾아 주세요.

---

## 0. 한눈에
| | |
|---|---|
| 고칠 파일 | **`static/guide.html` 하나**(필수) · `build.py` 는 고치지 않아도 돼요 |
| 바뀌는 페이지 | `<비공개 경로>/youtube/` · `tiktok/` · `instagram/` 3개 + `china/`(9장 · 2026-12-08 추가) |
| 안 바뀌는 페이지 | `home/` · `tools/` · 대시보드 첫 화면 · `v2/` · `monthly/` · `keyword/` · `comments/` · 루트 잠금 화면 |
| 비용 · 자료 | 0 · 자료 · 수집 · 암호화 그대로 |
| 되돌리기 | 4장 `document.body.dataset.plat = PAGE` 한 줄만 지우면 모두 지금 파랑으로 돌아가요 |

## 1. 지금 구조 (읽은 결과)
- `build.py` 의 `write_guides()` 가 페이지 5개를 만들어요: **대시보드 `static/index.html` 의 머리**(`<div class="wrap">` 앞까지 = 공통 CSS · 공통 메뉴 CSS · 대시보드 전용 CSS · `<body>` · 공통 메뉴 `<nav>` · 공통 잠금) + **`static/guide.html`**(자기 `<style>` + 본문 + 스크립트). `const PAGE = "__PAGE__"` 를 페이지 이름으로 바꿔요.
- 화면은 `show()` 가 그려요: `.ph` 안 `#gTitle`(지금은 `<span class="pdot yt"></span>YouTube`) · `#gMeta`(마지막 · 다음 수집) → `redraw()` 가 `#gBody` 에 ①②③.
- 칸 안 목록은 `mini()` 의 `.board.mini`(썸네일 `.thumb` 64×36) · 바로가기 `.more a` · 카드 `.gcard` · TikTok 나라 칩 `.chip(.on)` · Instagram 안내 `.note`.
- 잠금 화면은 `body.locked` + `#trendlock`(주 버튼 `.btn.primary`) · 잠금이 풀린 뒤에 `show()` 가 불려요.

## 2. `data-plat` 넣는 곳 — `show()` 첫머리 (JS 한 줄)
- `build.py` 에서 `<body>` 에 넣지 않고, **잠금이 풀린 뒤 `show()` 에서** 넣어요.
  - 까닭: 잠금 화면은 공통 기준 10번대로 공통 파랑 그대로 둬야 해서요(`<body>` 에 처음부터 달면 잠금의 '열기' 버튼이 검정 · 분홍으로 바뀜).
  - `home` · `tools` 는 달지 않아요(공통 파랑).
- 코드는 4장의 `show()` 바꾼 모양에 들어 있어요.

## 3. CSS 묶음 — 어느 파일에 · 어떤 순서로
완성된 페이지 안 순서(위가 먼저):
1. `static/index.html` 머리 `<style>`: 공통 스타일 → 공통 메뉴 → 대시보드 전용 (**그대로 · 안 고침**)
2. `static/guide.html` 의 `<style>` **맨 앞**에 아래 두 덩어리를 이 순서로 넣어요.
   - **[A] 정체성 변수**: 루트 `design_플랫폼정체성.css` 내용을 **처음부터 끝까지 그대로** 붙여요.
     - 까닭: 루트 파일은 git 밖이라 Actions 빌드가 읽을 수 없어요(공통 스타일을 붙여 넣는 것과 같은 방식).
     - 맨 위에 `/* ---- 플랫폼 정체성 층 (원본: design_플랫폼정체성.css · 고칠 때 원본 먼저) ---- */` 한 줄을 달아 주세요.
   - **[B] 정체성 쓰는 규칙**: 아래 블록을 그대로 붙여요.
3. 그 아래 지금 있는 `guide.html` 규칙(`.gsec` …)은 **그대로** 둬요. [B] 는 `[data-plat]` 이 붙어 더 강해서 순서와 상관없이 이겨요.

**[B] 블록 (그대로 복사)**
```css
/* ---- 플랫폼 정체성 층 · 쓰는 규칙 (design_적용안내.md · 2026-12-08) ---- */
/* 공통 메뉴 켜진 탭: 플랫폼 색(메뉴 원본에 들어가기 전까지 여기서만) */
[data-plat] .sitenav a.on{background:var(--p-tab-on-bg);color:var(--p-tab-on-ink);border-color:var(--p-tab-on-bg)}
[data-plat="instagram"] .sitenav a.on{background:linear-gradient(var(--p-tab-on-bg),var(--p-tab-on-bg)) padding-box,var(--p-tab-on-edge) border-box;border:2px solid transparent;padding:6px 13px}
/* 머리 띠(.ph 대신 · 플랫폼 페이지만) */
.pband{position:relative;display:flex;gap:14px;align-items:center;padding:16px 18px 18px;margin:20px 0 16px;border-radius:var(--radius-lg);background:var(--p-band-bg,var(--card));color:var(--p-band-ink,var(--ink));border:1px solid var(--line);overflow:hidden}
.pband::after{content:"";position:absolute;left:0;right:0;bottom:0;height:3px;background:var(--p-band-edge,var(--accent))}
.picon{flex:0 0 auto;width:44px;height:44px;display:grid;place-items:center;border-radius:var(--p-icon-radius,10px);background:var(--p-icon-bg,var(--accent));color:var(--p-icon-ink,var(--on-accent));font-size:20px;box-shadow:var(--p-icon-shadow,none)}
.pband .pt{flex:1 1 200px;min-width:0}
.pband h1{font-size:22px;font-weight:600;margin:0;letter-spacing:-.01em}
.pband .meta{font-size:13px;color:var(--p-band-sub,var(--muted));margin-top:2px}
.pband .concept{margin-left:auto;font-size:13px;color:var(--p-band-sub,var(--sub));text-align:right;max-width:440px}
@media (max-width:640px){.pband{flex-wrap:wrap}.pband h1{font-size:19px}.pband .concept{margin-left:0;text-align:left;flex-basis:100%}}
/* 짧은 순위표 썸네일: YouTube 16:9(64×36) · TikTok · Instagram 3:4(36×48 · 세로 표지가 찌그러지지 않게) */
[data-plat] .board.mini .row.img{grid-template-columns:28px var(--p-mini-w) minmax(0,1fr) auto}
[data-plat] .board.mini .thumb{width:var(--p-mini-w);height:var(--p-mini-h);border-radius:calc(var(--p-thumb-radius) / 2)}
/* YouTube 는 강조색이 검정이라 밑줄 없는 링크가 글자처럼 보임 → 바로가기만 밑줄 */
[data-plat="youtube"] .more a{text-decoration:underline;text-underline-offset:2px}
```

## 4. `guide.html` 스크립트 — 바꿀 곳 2군데
**(1) `PAGES` 바로 위에 추가** (앵커: `const PAGES = {`)
```js
// 플랫폼 정체성 층(design_적용안내.md): 머리 띠에 들어갈 아이콘 · 한 줄 소개. 공식 로고 아님(우리 기호).
const BAND = {
  youtube:   { icon: "▶", name: "YouTube",   concept: "이번 달 Top 100 · 지금 뜨는 영상 · 쇼츠 · 음원 · 키워드" },
  tiktok:    { icon: "♪", name: "TikTok",    concept: "해시태그와 음원이 주인공 · 순서는 TikTok 이 정해요" },
  instagram: { icon: "◎", name: "Instagram", concept: "릴스 · 해시태그 · 인기 주제 · 자료 쌓이는 중" },
};
```
**(2) `show()` 앞부분 바꾸기** (앵커: `function show() {` ~ `$("gMeta").textContent = …;`)
```js
function show() {
  const P = PAGES[PAGE], B = BAND[PAGE];
  if (B) {  // 플랫폼 페이지만: 잠금이 풀린 뒤에 정체성 층을 켜요(잠금 화면은 공통 파랑 그대로)
    document.body.dataset.plat = PAGE;
    document.querySelector("#app .ph").outerHTML =
      `<div class="pband"><div class="picon" aria-hidden="true">${B.icon}</div>`
      + `<div class="pt"><h1 id="gTitle"></h1><div class="meta" id="gMeta"></div></div>`
      + `<div class="concept">${esc(B.concept)}</div></div>`;
  }
  document.title = P.title.replace(/<[^>]+>/g, "") + " · 트렌드 사이트";
  $("gTitle").innerHTML = B ? esc(B.name) : P.title;   // 플랫폼은 점(.pdot) 대신 아이콘 칸
  $("gMeta").textContent = P.stat ? STAT[P.stat]() : "";
  // … 아래(app 보이기 · redraw · loadMore)는 그대로
```
- `.ph` 는 HTML 에 그대로 두고 스크립트가 바꿔요 → `home` · `tools` 는 지금 모양 그대로.
- `PAGES.*.title` · 홈 카드의 `.pdot` 는 고치지 않아요(탭 제목 · 홈 카드에 계속 쓰임).

## 5. 바뀌는 요소 목록
| 요소 | 지금 | 바뀐 뒤 (YouTube / TikTok / Instagram) | 어떻게 |
|---|---|---|---|
| 머리말 | `.ph` + 플랫폼 점 | `.pband`: 빨간 ▶ 칸 + 진행 막대 띠 / **검은 띠** + ♪ + 청록·분홍 선 / 그라데이션 ◎ 칸 + 그라데이션 선 | 4장 |
| 메뉴 켜진 탭 | 먹색 | 검정 / 검정(어두운 모드 흰색) / 먹색 + 그라데이션 테두리 | [B] |
| 고른 칩 `.chip.on` | 연파랑 | 연회색 + 검정 / 연분홍 + 분홍 / 연자홍 + 자홍 | 자동(변수) |
| 링크 · `.more a` · 제목 hover · 💬 댓글 분석 | 파랑 | 검정(밑줄) / 분홍 / 자홍 | 자동 + [B] 밑줄 |
| 주 버튼 `.btn.primary` | 파랑 | 검정 / 분홍 / 자홍 — **지금 플랫폼 페이지엔 없음**. 잠금 '열기'는 파랑 그대로 | 자동 |
| 짧은 순위표 썸네일 | 64×36 | 64×36(16:9) / 36×48(3:4) / 36×48(3:4) · 모서리 6 / 4 / 2px | [B] |
| 배지 | — | **그대로**: 우리 팀 `.badge.new` · 우리 분야 · 출처 · Shorts `.badge.gray` · (N) · (▲▼) `.rc` · Instagram `.note` | 없음 |
| 차트 | 플랫폼 페이지엔 없음 | 나중에 추세선을 붙이면 선 `var(--p-chart)` · 면 `var(--p-chart-area)`(먹색 / 청록 / 보라 · 빨강 계열 X) | 그때 |
| 바탕 · 글꼴 · 카드 · 순위 숫자 · 오름/내림 | 공통 | 그대로 | — |

- 선택(총괄 확인 필요 · 이번엔 안 함): '우리 팀' 배지를 플랫폼 색 `.badge.team{background:var(--accent-bg);color:var(--accent)}` 으로. 지금은 공통 노랑 그대로.

## 6. 확인 목록 (대시보드 세션 · 배포 전)
로컬: `ACCESS_PATH=local-test-path-0000000000 python3 build.py && python3 -m http.server 8001 --bind 127.0.0.1 --directory site` → `http://localhost:8001/local-test-path-0000000000/youtube/` (tiktok/ · instagram/ · home/ · tools/)
- [ ] **밝게 · 어둡게**: 내장 브라우저 `resize_window` 의 colorScheme light/dark 로 세 페이지 모두. TikTok 띠는 두 모드 모두 검정 · 글자 흰색.
- [ ] **375px**: 띠가 두 줄(아이콘+제목 / 소개)로 접히고 가로 넘침 없음(`document.documentElement.scrollWidth === innerWidth`).
- [ ] **글자 대비 AA**(4.5:1 · 원본 md 2장 표 값): 칩 · 링크 · 띠 글자. 아래를 콘솔에 붙이면 숫자로 나와요.
  ```js
  (()=>{const L=c=>{const v=c.match(/[\d.]+/g).slice(0,3).map(n=>n/255).map(x=>x<=.03928?x/12.92:((x+.055)/1.055)**2.4);return .2126*v[0]+.7152*v[1]+.0722*v[2]};
  const bg=e=>{for(;e;e=e.parentElement){const b=getComputedStyle(e).backgroundColor;if(!/rgba\(0, 0, 0, 0\)|transparent/.test(b))return b}return"rgb(255,255,255)"};
  return [".pband h1",".pband .meta",".chip.on",".more a",".sitenav a.on",".board.mini a.t"].map(s=>{const e=document.querySelector(s);if(!e)return[s,"없음"];const a=L(getComputedStyle(e).color),b=L(bg(e));return[s,((Math.max(a,b)+.05)/(Math.min(a,b)+.05)).toFixed(2)]})})()
  ```
  모두 4.5 이상이어야 해요. 두 가지는 숫자가 틀리게 나와서 눈으로 봐요: Instagram 메뉴 탭(바탕이 그라데이션 겹이라 1.00 으로 나옴 · 실제는 먹색 위 흰 글자) · TikTok 띠의 `.meta`(반투명 흰색이라 21 로 나옴 · 실제 약 10).
- [ ] 잠금 화면: '열기' 버튼이 **파랑**인지(정체성 층이 잠금 전에 켜지지 않는지).
- [ ] `home/` · `tools/`: 지금과 똑같은지(파랑 · `.ph`).
- [ ] TikTok 나라 칩 누르기 · 💬 댓글 분석 · 👤 맥 확인 카드가 그대로 도는지(`redraw()` 뒤에도 띠 · 색 유지).
- [ ] TikTok · Instagram 표지 썸네일이 찌그러지지 않는지(`.thumb` 는 공통 `object-fit:cover`).
- [ ] 콘솔 오류 0 · 대시보드 첫 화면 · `v2/` 는 안 바뀌었는지.
- [ ] 로고 · 상표 그림 없음(▶ ♪ ◎ 기호만).

## 7. 디자인 세션이 미리 해 본 결과 (2026-12-08)
- 위 3장 [A] · [B] 와 4장 코드를 **임시 복사본**의 `guide.html` 에 그대로 넣고 `build.py` 로 만들어 봤어요(진짜 폴더 · 저장소는 안 건드림 · 복사본은 지움).
- youtube/ · tiktok/ · instagram/ 에 `data-plat` 이 켜지고 띠 · 메뉴 탭 · 칩 · 링크 색이 바뀜 · home/ 은 그대로(`.ph` · 먹색 탭) · 밝게 · 어둡게 · 375px 가로 넘침 0.
- 대비(밝게 TikTok): 칩 4.66 · 바로가기 링크 5.06 · 제목 16.8 / (어둡게 Instagram): 링크 7.13 · 제목 15.2.
- 못 본 것: ① 잠금 화면(로컬은 비밀번호 없이 만들어 잠금이 안 뜸 → 배포 뒤 '열기'가 파랑인지 꼭 확인) ② TikTok · Instagram 짧은 목록의 3:4 썸네일(로컬 자료에 그림이 있는 줄이 없었음 → 그림 있는 줄이 생기면 확인) ③ 월별 자료(YouTube ①)는 로컬에서 안 열림(지금도 같음).

## 8. 그다음 (이번 적용 밖)
- **메뉴 원본**(총괄): 메뉴 갱신 8 이 6곳에 다 들어간 뒤 `sitenav_공통메뉴.html` 의 `.sitenav a.on` 을 `background:var(--p-tab-on-bg,var(--ink));color:var(--p-tab-on-ink,var(--bg));border-color:var(--p-tab-on-bg,var(--ink))` 로. 그러면 [B] 의 첫 줄은 지워도 돼요(Instagram 그라데이션 줄은 남김).
- 월별(`monthly/`)이 ▶ YouTube 탭으로 쓰일 때 정체성 층을 입힐지는 총괄이 정해요(지금은 공통 파랑).
- 원본 `design_플랫폼정체성.css` 를 고치면 `guide.html` 의 [A] 를 다시 통째로 붙여요(디자인 세션이 바뀐 점을 총괄에 알림).

## 9. ◆ 빌리·도우인(`china/`) 추가 (2026-12-08 · 총괄 지시 · 메뉴 갱신 9)
> 원본 `design_플랫폼정체성.css` 에 `[data-plat="china"]` 블록(밝게 · 어둡게)을 더했어요. 색 · 까닭은 `design_플랫폼정체성.md` 2장 '◆ 빌리·도우인', 시안은 `design_mockup/#china`.
> 한 줄 요약: **탭 기본색 = 빌리빌리 하늘색 하나**(`#00709f` / 어둡게 `#5ccbf5`) · 도우인은 TikTok 과 색이 같아서 **출처 점 · 띠 오른쪽 반**에만.

**(1) [A] 를 다시 통째로 붙여요.** `guide.html` `<style>` 맨 앞의 [A](정체성 변수)를 지금 원본으로 바꾸면 china 블록이 들어가요. 그러면 [B] 의 메뉴 켜진 탭 · `.pband` · 짧은 순위표 썸네일 규칙이 china 에도 **자동으로** 맞아요(하늘 탭 · 하늘 ◆ 칸 · 64×36).

**(2) [B] 아래에 덧붙일 블록** (그대로 복사)
```css
/* ---- ◆ 빌리·도우인: 출처 점(design_적용안내.md 9장 · 2026-12-08) — 탭 기본색은 하나, 출처는 작은 점 ---- */
.pdot.bl{background:var(--p-src-bl,#e0457d)}
.pdot.dy{background:var(--p-src-dy,#161823);box-shadow:var(--p-src-dy-shadow,-1px -1px 0 #25f4ee,1px 1px 0 #fe2c55)}
@media (prefers-color-scheme:dark){.pdot.dy{background:var(--p-src-dy,#f2f2f3)}}
/* 지금 칩 코드(data-cn="bilibili:all" · "douyin:overall" …) 그대로 점이 붙어요 */
[data-plat="china"] .chip[data-cn]::before{content:"";display:inline-block;width:7px;height:7px;border-radius:50%;margin-right:6px;vertical-align:1px;background:var(--p-src-bl)}
[data-plat="china"] .chip[data-cn^="douyin:"]::before{background:var(--p-src-dy);box-shadow:var(--p-src-dy-shadow)}
```
- `.pdot.bl` · `.pdot.dy` 는 `data-plat` 밖(🏠 홈 카드)에서도 쓰려고 기본값을 같이 적었어요.

**(3) 스크립트 — `BAND` 에 한 줄**
```js
  china:     { icon: "◆", name: "빌리·도우인", concept: "중국에서 뜨는 것 · 빌리빌리 · 도우인 순위를 주 2번 읽어요" },
```
- `show()` 는 고칠 것 없어요(`BAND[PAGE]` 가 있으면 `data-plat` 이 켜짐 · 잠금 화면은 파랑 그대로).

**(4) china 페이지를 만들 때 쓰면 좋은 것(대시보드 세션이 새로 그리는 부분)**
- 출처 이름 앞에 점: 칩 묶음 이름 `<span class="sub"><span class="pdot bl"></span>빌리빌리</span>` · `<span class="pdot dy"></span>도우인`. 빌리빌리 · 도우인이 섞인 목록(① 이번 달 TOP 등)은 줄의 작은 글자(채널 · 출처) 앞에 같은 점. **점 옆에는 늘 글자**(색만으로 구분하지 않음).
- 🏠 홈 카드 제목: `'<span class="pdot bl"></span><span class="pdot dy"></span>빌리·도우인'`.
- 썸네일: 빌리빌리 = 16:9(짧은 목록 `.thumb` 64×36 그대로 · 큰 줄은 160×90 · 모서리 6px) · 도우인 = 그림이 있는 큰 줄은 세로 `.thumb.lg.v`(72×128). 짧은 목록에 도우인 세로 그림이 들어오면 64×36 으로 가운데가 잘려 보여요(`object-fit:cover`) — 그때 디자인 세션에 알려 주면 규칙을 더할게요.
- 숫자 이름: 빌리빌리 `재생`(播放) · 도우인 热点榜은 `热度` 그대로 · 이름 없는 숫자는 '재생'이라 쓰지 않음(지금 코드와 같음).
- 차트를 붙이면 선 `var(--p-chart)`(하늘) · 분홍 · 빨강은 차트에 안 씀.
- 중국어 제목은 그대로(번역 없음) · 글꼴은 공통 글꼴이 중국어도 보여 줌(맥 PingFang).

**(5) 확인 목록(6장에 더해서)**
- [ ] `china/` 밝게 · 어둡게 · 375 가로 넘침 0 · 6장 대비 코드에서 4.5 이상(디자인 시안 값: 밝게 칩 4.85 · 켜진 탭 · ◆ 칸 5.5 · 띠 글자 16.8 / 어둡게 칩 7.58 · 켜진 탭 10.6).
- [ ] 띠 아래 3px 가 왼쪽 반 분홍→하늘 · 오른쪽 반 먹색(어둡게는 밝은 회색).
- [ ] 칩 앞 점: 빌리빌리 분홍 · 도우인 먹색 + 청록/빨강 테두리.
- [ ] 다른 세 플랫폼 · home · tools 는 그대로(china 블록은 `[data-plat="china"]` 안에서만).

**(6) 메뉴(총괄 몫 · 제안만)** — 6탭은 375 폭 한 줄에 안 들어가요(625px 필요 · 지금 5탭도 509px 라 이미 넘침 · 휴대폰에서 ◆ · 🛠 페이지는 켜진 탭이 화면 밖). 권하는 안 · 잰 값 · 바꿀 줄은 `design_플랫폼정체성.md` 9장.

**(7) 디자인 세션이 미리 해 본 것(2026-12-08)** — 시안 `design_mockup/#china` 에서 밝게 · 어둡게 · 375(가로 넘침 0) · 대비(위 값 · 출처 점 그림 기준 3:1: 빌리빌리 분홍 고른 칩 위 3.49 · 도우인 17.7 / 어둡게 5.10 · 15.2) · 홈에서 네 띠 나란히 구분됨. 대시보드 `guide.html` 복사본 빌드는 china 페이지 코드가 아직 없어서 안 했어요(그 페이지가 생기면 같은 방법으로 볼 수 있어요).

