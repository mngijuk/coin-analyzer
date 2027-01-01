# coin-analyzer

코인 차트 패턴 분석기 (휴대폰용).

- 휴대폰 브라우저가 거래소 공개 시세(바이낸스 → 바이낸스 시세 전용 주소 → OKX → Bybit)를 직접 받아 분석합니다. API 키나 개인정보는 쓰지 않습니다.
- 사이트: https://mngijuk.github.io/coin-analyzer/
- 승률은 과거 백테스트 기반 추정치이며 수익을 보장하지 않습니다.
- 뉴스·캘린더: GitHub Actions(`.github/workflows/news.yml`)가 15분마다 공개 RSS와 거래소 공지의 제목·링크를 모아 `news-data` 브랜치의 `latest.json`에 올리고, 사이트가 그 파일을 읽습니다.
  직접 확인해 넣는 일정은 `news/events.json`(한국시간)에 추가합니다. 연결이 안 될 때는 `news/latest.json` 저장본을 보여줍니다.
