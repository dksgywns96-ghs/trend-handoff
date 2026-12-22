# 플랫폼 정체성 층 — 월별 인기 영상 적용 안내 (붙이기용)

> 쓴 곳: 디자인 세션 · 2026-12-08 · 총괄 승인(`design_공통기준.md` '플랫폼 정체성 층' 절)
> 받는 곳: **월별 인기 영상 세션** · 디자인 세션은 `youtube_monthly/index.html` 을 **읽기만** 했어요.
> 원본: 루트 `design_플랫폼정체성.css`(변수) · `design_플랫폼정체성.md`(까닭) · `design_mockup/index.html`(시안) · 대시보드용 `design_적용안내.md`
> 줄 번호 대신 **찾을 글자(앵커)** 로 적었어요.

---

## 0. 한눈에
| | |
|---|---|
| 고칠 파일 | **`youtube_monthly/index.html` 하나**(CSS 붙이기 1곳 + HTML 2줄 · **스크립트 0줄**) |
| 어디에 보이나 | 내 맥 앱(8765) · 공개판(github.io) · 묶은 주소 `…/monthly/` 모두(`build_site.py` 가 index.html 을 그대로 복사하니까) |
| 콘셉트 | ▶ YouTube 탭의 한 부분이라 **YouTube 층**만: 흑백 · 빨강은 머리 띠의 진행 막대 · ▶ 칸에만 |
| 안 바뀌는 것 | 잠금 화면(파랑 '열기') · 공통 메뉴 · 순위표 열 · 숫자 · ▲▼ · NEW · 우리 팀(노랑) · 기능 · 자료 · 사용량 |
| 되돌리기 | 2장 ②의 `data-plat="youtube"` 만 지우면 지금 파랑으로 돌아가요 |

## 1. 지금 구조 (읽은 결과)
- `<style>` 하나(맨 앞 공통 스타일 → 공통 메뉴 → 월별 전용 규칙) → `<body>` → 공통 메뉴 `<nav>` → 공통 잠금 스크립트(`trendLock` · 잠금 상자는 메뉴 바로 뒤에 생김) → `<div class="wrap"><div id="main">` 안에 머리말 `.ph` · 거르기 줄 · 칩 · 목록 · 영상 팝업(`#modal`).
- 강조색(`--accent`)을 쓰는 곳: 고른 칩 · 주 버튼(팝업의 'YouTube에서 보기') · 링크(`.board .sub a` = 💬 댓글 분석 등) · 다른 나라 순위 배지 `.badge.xr` · 안내 `#setup summary` · 고른 줄 · 초점 테두리.

## 2. 바꿀 곳 3군데

### ① CSS — 첫 번째 `</style>` 바로 앞에 두 덩어리
앵커: `@media (max-width:640px){.board .head,.board .row{grid-template-columns:24px auto minmax(0,1fr) 60px}` 줄 다음, `</style>` 앞.
- **[A] 정체성 변수**: 루트 `design_플랫폼정체성.css` 내용을 **처음부터 끝까지 그대로** 붙여요(맨 위에 `/* ---- 플랫폼 정체성 층 (원본: 루트 design_플랫폼정체성.css · 고칠 때 원본 먼저) ---- */`). 월별은 `youtube` 부분만 쓰지만, 원본과 똑같이 두어야 나중에 다시 붙이기 쉬워요.
- **[B] 월별 쓰는 규칙** (그대로 복사):
```css
/* ---- 플랫폼 정체성 층 · 월별 쓰는 규칙 (design_적용안내_월별.md · 2026-12-08) ---- */
/* 머리 띠: 빨간 ▶ 칸 + 제목 · 갱신 시각 + 오른쪽 사용량 + 아래 3px 진행 막대 */
.pband{position:relative;display:flex;gap:14px;align-items:center;padding:16px 18px 18px;margin:20px 0 12px;border-radius:var(--radius-lg);background:var(--p-band-bg,var(--card));color:var(--p-band-ink,var(--ink));border:1px solid var(--line);overflow:hidden}
.pband::after{content:"";position:absolute;left:0;right:0;bottom:0;height:3px;background:var(--p-band-edge,var(--accent))}
.picon{flex:0 0 auto;width:44px;height:44px;display:grid;place-items:center;border-radius:var(--p-icon-radius,10px);background:var(--p-icon-bg,var(--accent));color:var(--p-icon-ink,var(--on-accent));font-size:20px}
.pband .pt{flex:1 1 220px;min-width:0}
.pband h1{font-size:22px;font-weight:600;margin:0;letter-spacing:-.01em}
.pband .meta{font-size:13px;color:var(--p-band-sub,var(--muted));margin-top:2px}
.pband .side{margin-left:auto;font-size:12px;color:var(--p-band-sub,var(--muted));text-align:right}
.pband .side:empty{display:none}
@media (max-width:640px){.pband{flex-wrap:wrap}.pband h1{font-size:19px}.pband .side{margin-left:0;text-align:left;flex-basis:100%}}
/* 가로 영상 썸네일 모서리 12px(YouTube 처럼) · 쇼츠는 공통 8px 그대로 */
[data-plat="youtube"] .thumb.lg:not(.v){border-radius:var(--p-thumb-radius)}
/* 강조색이 검정이라 밑줄 없는 링크가 글자처럼 보임 → 밑줄 */
[data-plat="youtube"] .board .sub a{text-decoration:underline;text-underline-offset:2px}
/* 다른 나라 순위 배지: 연회색이면 회색 배지(Shorts · 롱폼)와 구분이 안 돼서 검은 알약(YouTube 썸네일 배지 느낌) */
[data-plat="youtube"] .badge.xr{background:var(--ink);color:var(--bg)}
```

### ② HTML — `#main` 에 `data-plat` (앵커: `<div id="main">`)
```html
<div id="main" data-plat="youtube">
```
- `<body>` 가 아니라 `#main` 에 다는 까닭: 잠금 상자(`#trendlock`)는 `#main` 밖(메뉴 바로 뒤)에 생겨서 **잠금 '열기' 버튼이 파랑 그대로**예요. 영상 팝업(`#modal`)은 `#main` 안이라 'YouTube에서 보기' 버튼이 검정이 돼요.
- 스크립트로 넣지 않아도 돼서 깜빡임이 없어요(내 맥 앱 · 공개판 같음).
- 공통 메뉴는 `#main` 밖이라 그대로예요(▶ YouTube 탭의 먹색과 YouTube 검정은 거의 같아서 따로 안 바꿔도 돼요).

### ③ HTML — 머리말 바꾸기 (앵커: `<div class="ph"><div><h1>월별 인기 영상</h1>`)
지금:
```html
<div class="ph"><div><h1>월별 인기 영상</h1><div class="meta" id="hmeta"></div></div><div class="side" id="quota"></div></div>
```
바꾼 뒤(`id` 는 그대로라 `showHead()` · `showQuota()` 는 안 고쳐도 돼요):
```html
<div class="pband"><div class="picon" aria-hidden="true">▶</div><div class="pt"><h1>월별 인기 영상</h1><div class="meta" id="hmeta"></div></div><div class="side" id="quota"></div></div>
```
- 공통 기준 '갱신 시각 필수'는 `#hmeta` 그대로라 지켜져요. ▶ 는 우리 기호예요(공식 로고 아님).

## 3. 바뀌는 요소 목록
| 요소 | 지금 | 바뀐 뒤 | 어떻게 |
|---|---|---|---|
| 머리말 | `.ph` | `.pband`: 빨간 ▶ 칸 · 아래 진행 막대(빨강 38% · 회색) · 오른쪽 사용량(내 맥 앱만) | ③ + [B] |
| 고른 칩(길이 · Shorts 등) | 연파랑 | 연회색 바탕 + 검정 글자(어두운 모드: 진회색 + 흰 글자) | 자동(변수) |
| 팝업 'YouTube에서 보기' | 파랑 | **검정 버튼 · 흰 글자**(어두운 모드: 흰 버튼 · 검정 글자) | 자동 |
| 💬 댓글 분석 등 줄 안 링크 | 파랑 | 검정 + 밑줄 | 자동 + [B] |
| 다른 나라 순위 배지 `.badge.xr` | 연파랑 | 검은 알약(어두운 모드: 흰 알약) | [B] |
| 가로 썸네일 | 모서리 8px | 12px(쇼츠 72×128 은 8px 그대로) | [B] |
| `#setup` 안내 · 초점 테두리 · 고른 줄 | 파랑 | 검정 · 연회색 | 자동 |
| 잠금 화면 · 공통 메뉴 · 3단계 '주소 이사' 안내 상자 | — | **그대로**(`#main` 밖) | — |
| 순위 숫자 · 조회수 · ▲▼ · 우리 팀(노랑) · Shorts/롱폼(회색) · '소진'(빨강) | — | 그대로 | — |
| 차트 | 없음 | — | — |

## 4. 확인 목록 (월별 세션 · 배포 전)
- [ ] 내 맥 앱(`실행하기.command` · `http://localhost:8765`)에서 밝게 · 어둡게 모두: 띠 · 칩 · 링크 밑줄 · 팝업 버튼.
- [ ] **375px**: 띠가 두 줄(▶ + 제목 / 사용량)로 접히고 가로 넘침 없음(`document.documentElement.scrollWidth === innerWidth`).
- [ ] **글자 대비 AA 4.5:1**: 콘솔에 붙이면 숫자로 나와요(대시보드 안내서와 같은 코드).
  ```js
  (()=>{const L=c=>{const v=c.match(/[\d.]+/g).slice(0,3).map(n=>n/255).map(x=>x<=.03928?x/12.92:((x+.055)/1.055)**2.4);return .2126*v[0]+.7152*v[1]+.0722*v[2]};
  const bg=e=>{for(;e;e=e.parentElement){const b=getComputedStyle(e).backgroundColor;if(!/rgba\(0, 0, 0, 0\)|transparent/.test(b))return b}return"rgb(255,255,255)"};
  return [".pband h1",".pband .meta",".chip.on",".board .sub a",".badge.xr",".board .title a"].map(s=>{const e=document.querySelector(s);if(!e)return[s,"없음"];const a=L(getComputedStyle(e).color),b=L(bg(e));return[s,((Math.max(a,b)+.05)/(Math.min(a,b)+.05)).toFixed(2)]})})()
  ```
- [ ] **공개판(잠금 있음)**: 잠금 '열기' 버튼이 **파랑**인지 · 비밀번호 뒤 띠가 보이는지.
- [ ] 영상 팝업 열고 닫기(✕ · 바깥 · Esc) · 거르기 · 정렬 · 검색 · 새로고침(내 맥 앱)이 그대로 도는지 · 콘솔 오류 0.
- [ ] 묶은 주소 `…/monthly/`(대시보드 배포 뒤)에서도 같은 모양인지.

## 5. 디자인 세션이 미리 해 본 결과 (2026-12-08)
- 위 [A] · [B] · ②③ 을 **임시 복사본**의 index.html 에 그대로 넣고, 가짜 `api/status` · `api/videos`(샘플 영상 6개 · 쇼츠 섞음 · 다른 나라 배지 없음)로 열어 봤어요(진짜 폴더 · 저장소는 안 건드림 · 복사본은 지움).
- `#main` 에 `data-plat="youtube"` 가 붙고 띠 · 칩 · 링크 밑줄 · 썸네일 모서리가 바뀜 · 팝업 'YouTube에서 보기' = 검정 바탕 흰 글자 · 공통 메뉴는 그대로.
- 대비(밝게): 띠 제목 16.8 · 갱신 시각 6.3 · 고른 칩 15.2 · 줄 안 링크 19.2 · 영상 제목 16.8. `.badge.xr` 는 가짜 자료에 없어서 계산으로만 확인(밝게 먹색 위 흰색 약 16 · 어둡게 흰색 위 검정 약 17).
- 어둡게 · 375px: 띠가 두 줄로 접힘 · 가로 넘침 0.
- 못 본 것: 잠금 화면(복사본은 내 맥 앱 방식이라 잠금이 없음 → 공개판 배포 뒤 '열기'가 파랑인지 꼭 확인) · 실제 썸네일 그림(가짜 자료는 그림 없음).

## 6. 그다음 (이번 적용 밖)
- 공통 메뉴 켜진 탭 색 변수화는 총괄이 메뉴 원본에서(메뉴 갱신 8 뒤).
- 원본 `design_플랫폼정체성.css` 가 바뀌면 [A] 를 통째로 다시 붙여요(디자인 세션이 총괄에 알림).
- 썸네일 위 길이 표시(YouTube 처럼 오른쪽 아래 `4:03`)는 화면 그리는 코드를 바꿔야 해서 이번엔 넣지 않았어요(원하면 다음에 제안).
