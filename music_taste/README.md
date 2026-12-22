# 🎵 음악 팀 · 음악 취향 추천 엔진 (`music_taste/`)

- 무엇: 우리 취향 곡(씨앗)으로 '비슷한 곡'을 추천하고, 지금 유행과 겹치면 '유행 × 취향'으로 표시해요. 음악 탭(대시보드 `music/`)의 ② 우리 취향 추천 · ③ 유행 × 취향 자료예요.
- 비용 0: 맥 `claude -p`(구독) + iTunes Search API(무료 · 키 없음 · 3.2초 간격). Apify · YouTube API 안 씀.
- 실행: `python3 -B music_taste/recommend.py`(하루 3묶음) · `--all`(전부) · `--no-ask`(다시 계산만).
- 매일: launchd `com.ghs.music-taste` 11:20 · `ops_check/catchup.py` 로 감쌈(맥이 꺼져 놓치면 켜질 때 한 번) · `caffeinate -i`.
- 결과: `out/recs.json`(맥 안 · 팀 자료라 평문으로 밖에 안 올림 → 계정 추적이 암호화 사본 `data/music.enc`).
- 형식 · 👍/👎 받는 법: `자료형식_music.md`.
- 파일: `seeds_extra.json`(TikTok 즐겨찾기 음원) · `feedback.json`(반응 · 없으면 없음) · `cache/`(모음 · iTunes 결과 · 유행 판단) · `logs/`.
- git 밖이에요(루트 `.gitignore` 허용 목록에 없음).
