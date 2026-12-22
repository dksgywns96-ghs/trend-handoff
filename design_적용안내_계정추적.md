# 플랫폼 정체성 층 — 계정 추적 적용 안내 (붙이기용)

> 쓴 곳: 디자인 세션 · 2026-12-08 · 총괄 승인(`design_공통기준.md` '플랫폼 정체성 층' 절)
> 받는 곳: **계정 추적 세션**(총괄이 나중에 넘김) · 디자인 세션은 `account_tracker/web/index.html` 을 **읽기만** 했어요.
> 원본: 루트 `design_플랫폼정체성.css`(변수) · `design_플랫폼정체성.md`(까닭) · `design_mockup/index.html`(시안) · 대시보드용 `design_적용안내.md`
> 줄 번호 대신 **찾을 글자(앵커)** 로 적었어요.

---

## 0. 한눈에
| | |
|---|---|
| 고칠 파일 | **`account_tracker/web/index.html` 하나**(CSS 붙이기 1곳 · [B] 4줄 + 스크립트 4줄) · `server.py` 0줄 → **보안 점검 대상 아님**(서버 코드 안 바뀜) |
| 어디에 보이나 | 내 맥 서버(8790 · 밖 :8443) + 보기 사본(`snapshot.mjs` 가 같은 index.html 을 쓰니 다음 사본부터 자동) |
| 규칙 | **플랫폼을 하나 고른 보기에서만** 그 플랫폼 색: '이번 달 TOP'(늘 하나를 고름) · '영감 피드'(모든 플랫폼이 아닐 때). 그 밖(채널별 · 훅 분석 · 주간 브리프 · 자동 추천 · 영감 피드 '모든 플랫폼')은 **공통 파랑** |
| 범위 | `<body>` 가 아니라 **보기 칸 `#view` 에만** 달아요 → 위쪽 주소 넣기 상자('추가' 주 버튼) · 보기 탭 · 잠금 화면 · 공통 메뉴는 늘 파랑 그대로 |
| 되돌리기 | `setPlat` 안의 한 줄을 `return;` 으로 막으면 모두 지금 파랑 |

## 1. 지금 구조 (읽은 결과)
- `<style>` 하나(공통 스타일 → 계정 추적 전용 → 공통 메뉴 · 잠금) → `<body>` → 메뉴 · 잠금 → `.wrap` 안: 머리말 `.ph` · 알림 `#notes` · 주소 넣기 `#addbox`(주 버튼 '추가') · 보기 탭 `#tabs`(채널별 · 영감 피드 · 이번 달 TOP · 훅 분석 · 주간 브리프 · 자동 추천) · **보기 칸 `#view`** · `#foot`.
- 보기를 그리는 곳: `render()` 가 `VIEW` 에 따라 `renderTop()` · `renderFeed()` 등을 불러요. 칩을 누르면 `renderTop()` · `renderFeed()` 를 **바로** 다시 불러요(그래서 두 함수 첫머리에도 넣어야 해요).
- 플랫폼 고르기: 이번 달 TOP = `TOP_PLAT`(youtube · instagram · tiktok · '모두' 없음) · 영감 피드 = `FEED_PLAT`(all · youtube · tiktok · instagram).
- 강조색(`--accent`)을 쓰는 곳 중 이번 달 TOP · 영감 피드에 나오는 것: 고른 칩 · `.vlinks [data-open]`(댓글 · 받기 · **이미 밑줄** → YouTube 검정이어도 글자와 구분됨). `.mult` · `.why` · `.row.sel` · `.hit` 는 채널별 · 자동 추천 등 **파랑으로 남는 보기**에만 있어요.

## 2. 바꿀 곳

### ① CSS — 첫 번째 `</style>` 바로 앞에 두 덩어리
앵커: `#trendlock .msg{min-height:1.5em;color:var(--err)}` 줄 다음, `</style>` 앞.
- **[A] 정체성 변수**: 루트 `design_플랫폼정체성.css` 내용을 **처음부터 끝까지 그대로** 붙여요(맨 위에 `/* ---- 플랫폼 정체성 층 (원본: 루트 design_플랫폼정체성.css · 고칠 때 원본 먼저) ---- */`).
- **[B] 계정 추적 쓰는 규칙** (그대로 복사):
```css
/* ---- 플랫폼 정체성 층 · 계정 추적 쓰는 규칙 (design_적용안내_계정추적.md · 2026-12-08) ---- */
/* 플랫폼을 고른 보기: 위에 3px 플랫폼 띠(YouTube 진행 막대 · TikTok 청록/분홍 · Instagram 노을 그라데이션) */
#view[data-plat]{border-top:3px solid transparent;border-image:var(--p-band-edge) 1;padding-top:12px}
/* 썸네일: YouTube 가로 영상 모서리 12px · Instagram 게시물(세로 아님)은 3:4(96×128 · 휴대폰 54×72) · 세로(.v · 쇼츠 · TikTok · 릴스)는 그대로 */
#view[data-plat="youtube"] .thumb.lg:not(.v){border-radius:var(--p-thumb-radius)}
#view[data-plat="instagram"] .thumb.lg:not(.v){width:96px;height:128px;border-radius:var(--p-thumb-radius)}
@media (max-width:640px){#view[data-plat="instagram"] .thumb.lg:not(.v){width:54px;height:72px}}
```

### ② 스크립트 — 4줄
**(1) `function render() {` 바로 위에 추가**
```js
// 플랫폼 정체성 층(design_적용안내_계정추적.md): 플랫폼을 하나 고른 보기에서만 #view 에 data-plat(나머지는 공통 파랑)
function setPlat(p) { const v = $("view"); if (p) v.dataset.plat = p; else delete v.dataset.plat; }
```
**(2) `render()` 안 첫 줄(`document.querySelectorAll("#tabs .chip")…` 줄) 바로 다음에**
```js
  setPlat("");
```
**(3) `function renderTop() {` 줄 바로 다음에**
```js
  setPlat(TOP_PLAT);
```
**(4) `function renderFeed() {` 줄 바로 다음에**
```js
  setPlat(FEED_PLAT === "all" ? "" : FEED_PLAT);
```
- 순서가 중요해요: `render()` 가 먼저 지우고(`""`), 이번 달 TOP · 영감 피드만 다시 켜요. 칩을 눌러 `renderTop()` · `renderFeed()` 만 다시 불려도 맞게 바뀌어요.
- 잠금(`trendLock`)이 풀린 뒤에 `boot()` → `render()` 가 돌아서 잠금 화면에는 영향이 없어요.

## 3. 바뀌는 요소 목록 (#view 안에서만)
| 요소 | 지금 | YouTube 고름 | TikTok 고름 | Instagram 고름 |
|---|---|---|---|---|
| 보기 칸 위 띠 | 없음 | 3px 빨강·회색 진행 막대 | 3px 청록·분홍 | 3px 노을 그라데이션 |
| 고른 칩(플랫폼 · 달 · 정렬 · 분류) | 연파랑 | 연회색 + 검정 | 연분홍 + 분홍 `#d10f45` | 연자홍 + 자홍 `#b8246f` |
| 댓글 · 받기(`.vlinks` · 원래 밑줄) | 파랑 | 검정 | 분홍 | (Instagram 은 이 링크 없음) |
| 가로 썸네일 | 160×90 · 8px | 160×90 · **12px** | (세로라 그대로) | 게시물 **96×128(3:4)** · 4px |
| 세로 썸네일 `.v`(쇼츠 · TikTok · 릴스) | 72×128 | 그대로 | 그대로 | 그대로 |
| 배지(우리 팀 노랑 · 플랫폼 · 형식 회색 · 새로 뜸) · ▲▼ · 숫자 | — | 그대로 | 그대로 | 그대로 |
| 머리말 · 알림 · 주소 넣기('추가' 주 버튼) · 보기 탭 · 공통 메뉴 · 잠금 | — | **그대로(파랑)** | 그대로 | 그대로 |
| 차트 | 없음 | — | — | — |

- TikTok 분홍은 칩 · 링크 · N배 글자에만 써요. **오름 · 내림은 공통 초록 · 빨강 + ▲▼ 기호 그대로**(공통 기준 '플랫폼 정체성 층').

## 4. 확인 목록 (계정 추적 세션 · 재시작 전)
- [ ] 이번 달 TOP 에서 YouTube · Instagram · TikTok 칩을 차례로 누르면 띠 · 칩 색이 따라 바뀌는지 / 영감 피드 '모든 플랫폼'은 파랑인지 / 채널별 · 훅 · 주간 브리프 · 자동 추천으로 가면 파랑으로 돌아오는지.
- [ ] 밝게 · 어둡게 · **375px**(가로 넘침 0: `document.documentElement.scrollWidth === innerWidth`).
- [ ] **글자 대비 AA 4.5:1**: 콘솔에 붙이면 숫자로 나와요.
  ```js
  (()=>{const L=c=>{const v=c.match(/[\d.]+/g).slice(0,3).map(n=>n/255).map(x=>x<=.03928?x/12.92:((x+.055)/1.055)**2.4);return .2126*v[0]+.7152*v[1]+.0722*v[2]};
  const bg=e=>{for(;e;e=e.parentElement){const b=getComputedStyle(e).backgroundColor;if(!/rgba\(0, 0, 0, 0\)|transparent/.test(b))return b}return"rgb(255,255,255)"};
  return [document.getElementById("view").dataset.plat||"(파랑)",["#view .chip.on","#view .vlinks [data-open]","#view .title","#addbox .btn.primary"].map(s=>{const e=document.querySelector(s);if(!e)return[s,"없음"];const a=L(getComputedStyle(e).color),b=L(bg(e));return[s,((Math.max(a,b)+.05)/(Math.min(a,b)+.05)).toFixed(2)]})]})()
  ```
- [ ] Instagram 게시물 썸네일이 3:4 로 찌그러지지 않는지(공통 `.thumb` 는 `object-fit:cover`) · 표 칸이 밀리지 않는지.
- [ ] 잠금 화면 '열기' · '추가' 버튼이 **파랑**인지.
- [ ] 보기 사본(다음 업로드 뒤)에서도 같은지 · 콘솔 오류 0 · 서버 코드는 안 바뀌었으니 kickstart 는 필요 없음(화면 파일만 새로고침).

## 5. 디자인 세션이 미리 해 본 결과 (2026-12-08)
- 위 [A] · [B] · ② 를 **임시 복사본**의 index.html 에 그대로 넣고, 지금 `web/report.json` 사본으로 열어 봤어요(진짜 폴더 · 서버는 안 건드림 · 복사본은 지움 · 이 맥 안 127.0.0.1 에서만).
- 안내서의 코드 블록을 스크립트로 뽑아 앵커 자리에 넣었어요 → 앵커 4곳 모두 한 번씩만 있어 그대로 붙어요.
- **보기마다 `data-plat`**: 이번 달 TOP = youtube · instagram · tiktok 칩대로 바뀜 / 영감 피드 '모든 플랫폼' = 없음(파랑) · 나머지 셋 = 그 플랫폼 / 채널별 · 훅 · 주간 브리프 · 자동 추천 = 없음(파랑). 칩만 눌러도 맞게 바뀜.
- **글자 대비(AA 4.5 이상 · 모두 통과)**

| 보기 | 고른 칩 | 댓글·받기 링크 | 제목 | 위 '추가'(파랑 그대로) |
|---|---|---|---|---|
| 밝게 · YouTube | 15.22 | 19.17 | 16.83 | 5.17 |
| 밝게 · TikTok | 4.66 | 5.43 | 16.83 | 5.17 |
| 밝게 · Instagram | 5.18 | (없음) | 16.83 | 5.17 |
| 밝게 · 모든 플랫폼(파랑) | 4.56 | 5.17 | 16.83 | 5.17 |
| 어둡게 · YouTube | 10.02 | 15.05 | 15.20 | 7.62 |
| 어둡게 · TikTok | 5.24 | 5.74 | 15.20 | 7.62 |
| 어둡게 · Instagram | 5.89 | (없음) | 15.20 | 7.62 |
| 어둡게 · 모든 플랫폼(파랑) | 5.75 | 6.59 | 15.20 | 7.62 |

- **375px**: 모든 경우 가로 넘침 0(375/375) · 위 3px 띠 보임(TikTok 청록·분홍 확인).
- **썸네일**: 지금 자료는 거의 다 세로(`.v` · 쇼츠 · TikTok · 릴스)라 그대로 72×128. 가로는 이번 달 TOP YouTube 1개뿐 → 160×90 · 모서리 12px 로 바뀜 확인. Instagram 가로 게시물(3:4 규칙)은 지금 자료에 없어 못 봤어요 → 사진 게시물이 생기면 그때 4번 확인 목록대로 봐 주세요.
- **시험 중 처음 안 것(반영함)**: `.sub a` 밑줄 규칙은 두 보기에 맞는 링크가 없어 뺐어요(댓글·받기는 원래 밑줄). `.mult` · `.why` 는 파랑 보기에만 있어 표에서 뺐어요.
- 못 본 것: 잠금 화면(공통 비밀번호를 대신 넣지 않음 · 구조상 `#view` 밖이라 파랑) · 보기 사본(다음 업로드 뒤).
- 정체성 층과 상관없이 본 것(참고 · 고치지 않음): 375 에서 영감 피드 '우리 분야 유행' 표의 '게시물' 머리 글자가 한 글자씩 세로로 꺾여 보여요 → 계정 추적 세션이 따로 볼 일.

## 6. 그다음 (이번 적용 밖)
- 머리말을 `.pband` 로 바꾸는 것은 하지 않았어요(계정 추적은 세 플랫폼을 함께 보는 도구라 공통 머리말이 맞음).
- 원본 `design_플랫폼정체성.css` 가 바뀌면 [A] 를 통째로 다시 붙여요(디자인 세션이 총괄에 알림).
