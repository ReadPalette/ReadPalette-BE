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

## 개발 환경

- Python 3.11
- FastAPI
- Poetry
- SQLAlchemy
- MySQL
- aiomysql
- httpx
- Docker Compose
- pytest

## 로컬 개발 환경 설정

### 1. Repository Clone

```bash
git clone https://github.com/mxxxdxxx/ReadPalette-BE.git
cd ReadPalette-BE
```

### 2. 가상환경 설정

```bash
poetry config virtualenvs.in-project true --local
poetry env use python3.11
poetry install
```

### 3. FastAPI 서버 실행

```bash
poetry run uvicorn app.main:app --reload
```

### 4. API 문서

- Swagger UI: http://localhost:8000/docs
- ReDoc: http://localhost:8000/redoc
- Health Check: http://localhost:8000/health


### 5. 테스트 실행

```bash
poetry run python -m pytest -v
```

## 디렉터리 구조

```text
app/
├── core/       # 환경변수 및 보안 설정
├── routers/    # API 라우터
├── schemas/    # 요청 및 응답 스키마
├── models/     # 데이터베이스 모델
├── cruds/      # 데이터베이스 조작
├── services/   # 비즈니스 로직
└── main.py     # FastAPI 진입점

tests/          # 테스트 코드
```

