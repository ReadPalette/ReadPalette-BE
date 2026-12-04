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

## 로컬 개발 환경 설정

Python 3.11과 Poetry를 설치한 후 실행합니다.

```bash
git clone https://github.com/mxxxdxxx/ReadPalette-BE.git
cd ReadPalette-BE
git switch develop
poetry config virtualenvs.in-project true --local
poetry env use python3.11
poetry install
```

### 서버 실행

```bash
poetry run uvicorn app.main:app --reload
```

- Swagger UI: http://localhost:8000/docs
- ReDoc: http://localhost:8000/redoc
- Health Check: http://localhost:8000/health

### 테스트 실행

```bash
poetry run python -m pytest -v
```

### MySQL 8.4 통합 테스트

업무 API 32개의 경로, 성공 상태 코드, JWT 및 주요 응답 필드는 일반 pytest의 OpenAPI 계약 테스트에서 확인한다. 화면별 활성화 상태는 [API 명세 §9](docs/api-spec.md#9-fe-통합-체크)를 참고한다.

실제 MySQL 통합 테스트는 연결 환경변수를 지정했을 때 실행된다. 루프백의 빈 `quality_test` 스키마와 MySQL 8.4만 사용하며 접속 실패, 버전 불일치, 기존 테이블 감지 시 테스트가 실패한다. 전체 마이그레이션과 메모 리비전 다운그레이드·재업그레이드는 이 스키마에서만 실행된다.

```bash
(
  set -e
  docker run --rm -d --name readpalette-quality-test \
    --tmpfs /var/lib/mysql -p 127.0.0.1:53306:3306 \
    -e MYSQL_ROOT_PASSWORD=synthetic-test-only -e MYSQL_DATABASE=quality_test mysql:8.4
  trap 'docker stop readpalette-quality-test >/dev/null' EXIT
  for attempt in $(seq 1 30); do
    if docker exec readpalette-quality-test mysqladmin ping -h 127.0.0.1 --silent; then
      break
    fi
    sleep 1
  done
  READPALETTE_MYSQL_TEST_PORT=53306 READPALETTE_MYSQL_TEST_PASSWORD=synthetic-test-only \
    poetry run python -m pytest -q
)
```

종료 시 이 명령이 생성한 컨테이너만 정지한다. 합성 데이터와 마이그레이션 결과는 컨테이너의 임시 메모리 파일시스템에 저장되며 정지 시 함께 사라진다. 기존 Docker Compose 서비스와 볼륨에는 연결하지 않는다. 실제 YES24 호출 없이 Mock을 사용한다.

## 디렉터리 구조

```text
app/
├── core/       # 환경 설정 및 보안
├── routers/    # API 라우터
├── schemas/    # 요청 및 응답 스키마
├── models/     # DB 모델
├── cruds/      # DB 조작
├── services/   # 비즈니스 로직
└── main.py     # FastAPI 진입점
tests/          # 테스트 코드
```
