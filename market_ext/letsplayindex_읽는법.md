# Let's Play Index 읽는 법 (총괄 · 2026-12-14 · 사용자 승인 · 비용 0)

- **막혔을 때:** 403 · 빈 화면 · 캡차 · 로그인 벽이면 [막혔을_때.md](막혔을_때.md) 의 대응표를 따라요.

- 무엇: letsplayindex.com — YouTube 게임 영상 채널 데이터베이스. 게임별 '최근 7일 안에 올라온 영상'의 조회수 · 영상 개수를 순위로 보여 줘요(자기 DB 에 들어 있는 채널 기준 표본 · YouTube 전체가 아님).
- 용도: 우리 '이주의 IP' 카드의 '수집한 인기 영상 중 N건'을 외부 숫자와 견주는 참고 칸(IP 카드 아래 회색 한 줄) + 이번 주 YouTube 게임 IP 순위 참고.
- 언제: 월요일 긴 회차 끝에 한 번(주 1회). 놓치면 다음 월요일 · 화요일까지 다시 시도 가능.
- 읽을 곳 **한 쪽만:** `https://www.letsplayindex.com/games/latest-activity-by-views` (utm 꼬리표 없이). 보이는 목록을 위에서부터 최대 30게임(스크롤 OK).
- 열지 않는 곳: `/video/` (robots 금지) · 로그인 · 검색 · 채널 상세. robots 의 Crawl-delay 5초를 지켜 다른 쪽을 연달아 열지 않기.
- 로그인 · 캡차 · 확인 창이 나오면 멈춤(우회 X) · 소리는 `ops_check/browser_mute.js` · 끝나면 내가 연 탭 닫기.
- 저장: `market_ext/letsplayindex_날짜.json`
  `{"date":"YYYY-MM-DD","source":"letsplayindex","url":"https://www.letsplayindex.com/games/latest-activity-by-views","games":[{"name":"Minecraft","views_7d":20687242,"videos_7d":603,"url":"…"}]}`
  숫자는 화면 그대로 정수로(쉼표 · 단위 풀어서). 게임 이름은 화면 그대로(영어).
- 받는 쪽: 키워드 세션이 `data/market/` 로 올림 → 브리프 IP 카드 `ext_videos_7d` · `ext_views_7d` · `coverage`.
- 한계(꼭 같이 말하기): 게임만 · YouTube 만 · 자기 DB 표본 · '7일 안에 올라온 영상의 누적 조회수'라 '이번 주에 본 횟수'가 아님.

- **게임 상세 읽기(12/14 총괄 일감 · 사용자 요청 · IP 요약용):** 위 목록 게임 중 우리 IP 사전(`keyword_rank/ip_dict.json`)에 있는 것(12/14: 9곳 · GTA VI · V 는 같은 IP)의 상세 쪽 `/games/<이름>-<번호>` 만 한 쪽씩, **쪽 사이 12초 이상**(robots: `/games/` 허용 · `/video/` 만 금지 · Crawl-delay 5초). 저장 `market_ext/letsplayindex_games_날짜.json`: 7일 · 30일 조회수 · 영상 · 채널 수와 이전 기간 대비 %, 상위 채널 5, 최신 영상 5(YouTube 주소로), 가장 많이 본 · 좋아요 영상(없으면 null), 전체 누적. '최신 영상' 줄은 대부분 라이브 · 조회수 0 · 날짜가 섞여 요약에는 쓰지 않아요. 영상 상세(`/video/`)는 열지 않아요.

## 게임 상세 쪽 읽기(추가 · 총괄 · 2026-12-14 사용자 요청 'IP 클릭 시 요약' · 비용 0)
- 언제: 월요일 긴 회차에서 위 목록 읽기 바로 뒤(새 읽기 시각 없음). 12/14 첫 회는 수동으로 했어요.
- 어디: 위 30게임 중 우리 IP 사전에 있는 게임의 상세 쪽(`/games/이름-번호`)만, **최대 15곳 · 쪽 사이 12초 이상**(robots: `/games/` 허용 · `/video/` 금지 · Crawl-delay 5초).
- 저장: `market_ext/letsplayindex_games_날짜.json`(7 · 30일 조회 · 영상 · 채널 + 이전 기간 대비 % · 상위 채널 5 · 가장 많이 본 영상 · 전체 누적). '최신 영상' 줄은 라이브 · 조회수 0 이 많아 요약에 쓰지 않아요.
- 캡차 · 로그인 · 확인 창이 나오면 멈춤 · 소리 끔 · 끝나면 탭 닫기. 받는 쪽: 키워드 세션 `ip_summary.json`(IP 창 요약).
- 한계: 게임 · YouTube 만 · LPI 자기 DB 표본.
