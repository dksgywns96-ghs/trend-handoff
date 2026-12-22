---
name: ig-tiktok-reliability-recheck
description: 12/7 기준과 같은 방법으로 Instagram · TikTok 자료의 정확도 · 신뢰도를 YouTube 와 다시 비교해 보고
---

폴더 `~/Downloads/트렌드 분석` 에서 일해요. 먼저 루트 `CLAUDE.md`(공통 규칙)와 `작업현황판.md` 를 읽어요. 답과 보고는 쉬운 한국어로 써요(사용자는 기획팀 · 개발자 아님).

## 할 일
2026-12-07 밤에 잰 기준과 **같은 방법**으로 Instagram · TikTok 자료의 정확도 · 신뢰도를 YouTube 와 다시 비교해서 보고해요. 이번에는 일주일치(12/7~12/14) 기록이 있으니 '꾸준히 받아지는지'를 날짜별로 봐요.

## 지킬 것
- **읽기만 해요.** 어떤 파일도 고치지 않아요(작업현황판 한 줄 · 보고 파일 쓰기만 예외). 서버 재시작 · 수집 실행 · git push 하지 않아요.
- 할당량이 드는 API(YouTube · Apify · Meta)를 부르지 않아요. DB 는 `sqlite3` 의 `file:...?mode=ro` 로만 열어요.
- 키 · 토큰 · 비밀번호 · 대시보드 비밀 경로(`ACCESS_PATH`) 값은 어디에도 쓰지 않아요.

## 잴 것 (12/7 기준값과 나란히)
1. 계정 추적 `account_tracker/data/tracker.db`
   - YouTube: `channels`(status) · `video_daily`(views · likes · comments 가 null 아닌 비율) · 날짜 수. 12/7: 309곳 모두 ok · 조회수 100% · 댓글 거의 100% · 좋아요 97.9%(숨김 303개).
   - Instagram: `ig_accounts`(status · fail_days · 계정 수) · `ig_media_daily`(views 는 VIDEO 만 있음 · likes · comments 채움) · `logs/instagram.log` 성공/실패 줄 수. 12/7: 시험 4곳 모두 성공 · 게시물 100개 · 좋아요/댓글 100% · 조회수 71%(사진 · 여러 장은 원래 없음). 저장 목록 91곳 추가 대기였음 → 들어왔는지 확인.
   - TikTok: `tt_accounts`(status · fail_days · last_ok) · `tt_video_daily`(views · likes · comments · shares · saves 채움) · `logs/tiktok.log` 날짜별 성공/실패 · `logs/tiktok_alert.txt` 있는지. 12/7: 168곳 중 8곳만 첫 수집 끝 · 받은 것 124개는 다섯 항목 모두 100% · 비공식(yt-dlp)이라 꾸준함 미확인.
   - 날짜별로 '그날 성공한 계정 수 / 추적 계정 수'를 플랫폼마다 표로 만들어요(이게 신뢰도 핵심 지표).
2. 대시보드 `data/trends.db`(`runs` · `items`): 플랫폼별 runs 상태 수(success · partial · failed). 12/7: YouTube 25/25 · TikTok 6번 중 4 성공 · 1 일부 · 1 실패(약 67%). 12/9 부터 TikTok 5개국 첫 수집 → 나라별로 다 채워졌는지.
3. 키워드 랭킹 `data/keyword_rank/history.json`(snapshots 의 lists 개수 · 빈 결과 있는지): 12/7 까지 instagram:GLOBAL 은 6번 받음 · 11/10 빈 결과 이력. `ig_predictions.json` 의 "여러 플랫폼" 겹침 개수도 세요.

## 보고
- 루트에 `Instagram_TikTok_신뢰도_재측정_2026-12-14.md` 를 써요. 맨 위에 한 줄 결론, 그다음 12/7 대비 표(정확도 = 숫자가 채워졌나 · 신뢰도 = 날마다 꾸준히 받아졌나), 마지막에 '아직 모르는 것 · 다음에 볼 것'. 추정과 실측을 구분하고 부풀리지 않아요.
- `작업현황판.md` 의 '끝난 일' 맨 위에 한 줄을 더해요: `- 12/14 예약 작업 · Instagram · TikTok 신뢰도 재측정 → 루트 보고 파일`.
- 총괄 세션(이름 "트렌드 분석 총괄", ListAgents 로 찾기)이 있으면 SendMessage 로 `📬 끝 · 예약 작업(재측정) · [한 줄 결론] · 루트 Instagram_TikTok_신뢰도_재측정_2026-12-14.md` 를 보내요. 없으면 보고 파일만 남겨요.