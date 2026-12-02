# ReadPalette-BE

FastAPI 백엔드 · Python 3.11, Poetry, SQLAlchemy, MySQL, aiomysql, httpx, pytest, Docker Compose.

도서 API 인증키는 서버 환경변수로 관리하며 외부 데이터의 저장 및 표시 조건은 공식 문서와 실제 응답을 먼저 확인합니다.

## 서비스 개요
사용자의 독서 기록과 평가를 기반으로 독서 취향을 분석하고 맞춤 도서를 추천하는 웹 서비스입니다.

## 핵심 기능
- YES24 Open API 기반 도서 탐색
- 내 서재 및 독서 기록 관리 (읽을 예정 / 읽는 중 / 완독)
- 월별·연간 완독 통계 및 장르·태그 분석
- 개인 맞춤 도서 추천

## 협업 방식
- `main`: 안정 버전, `develop`: 개발 통합
- Issue 단위 작업 브랜치 → develop 대상 PR
- 비밀키 및 개인정보는 커밋하지 않습니다.
- 2인 팀, 7일 MVP 개발 기준

## 관련 저장소
- [ReadPalette-FE](https://github.com/mxxxdxxx/ReadPalette-FE)
