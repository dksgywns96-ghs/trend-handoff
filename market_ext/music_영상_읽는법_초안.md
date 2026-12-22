# (초안 · 예약 전) 음원별 '이 소리를 쓴 영상' 읽는 법 — 비서 · 내장 브라우저 · 비용 0

> 만든 곳: 키워드 랭킹 · 자료 만들기 세션 · 2026-12-08 밤 (총괄 지시 2단계 · **예약은 사용자 허락 뒤 총괄이 붙여요**)
> 목적: 🎵 인기 음원 줄마다 `vids`(같은 곡을 쓴 영상 위 3)를 채우는데, 우리 자료로 못 채운 곡만 사람 화면에서 읽어요.

## 무엇을 읽나
- 대상 목록: `data/market/music_charts.json` 에서 **나라 US · KR 위 10 중 `vids` 가 비어 있는 곡**(한 회차 최대 10곡 · 주 1번).
- TikTok: 그 곡의 TikTok 음원 페이지(`https://www.tiktok.com/music/…` · 우리 줄에 주소가 있으면 그것 · 없으면 TikTok 검색 화면에서 곡 이름으로 '소리' 탭 첫 결과) → 화면에 보이는 인기 영상 위 3 의 주소 · 계정 · 보이는 조회수.
- YouTube Shorts: 곡의 YouTube 영상 화면 아래 '이 소리로 만든 Shorts'(Remix) 줄이 보이면 위 3 의 주소 · 제목 · 보이는 조회수. API 는 쓰지 않아요.
- Instagram: 오디오 페이지(`instagram.com/reels/audio/…` · metricool 줄에 주소 있음) → 위 3 릴스 주소 · 계정(IG 부계정 · 보기만).

## 지킬 것
- 보기만(좋아요 · 팔로우 · 저장 · 재생 X) · 쪽 사이 10초 · 로그인 벽 · 캡차면 멈추고 그 곡은 `blocked`.
- 페이지를 열 때마다 `ops_check/browser_mute.js` 실행 · 끝나면 탭 닫기.
- 우리 팀 계정 영상은 `own: true` 표시.

## 파일
`market_ext/music_vids_YYYY-MM-DD.json` → 맥 올리기 작업이 받아 `music_charts.json` 의 그 곡 `vids` 에 더해요(키워드 세션이 받는 길을 붙임 · 이 초안이 승인되면).
```json
{"source": "music_vids", "read_at": "2026-12-15T09:40+09:00",
 "songs": [{"title": "곡", "artist": "가수", "song_key": "music_charts 줄의 song_key 그대로",
            "vids": [{"platform": "tiktok", "url": "https://www.tiktok.com/@계정/video/…", "account": "계정", "views_text": "1.2M", "cover": "보이면 그림 주소"}],
            "blocked": null}]}
```
