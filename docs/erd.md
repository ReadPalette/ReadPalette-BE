# ReadPalette ERD (MVP)

- 작성일: 2026-12-03
- 상태: 설계안 v0.1 (FE 합의 후 확정)
- DB: MySQL 8.4 / InnoDB / utf8mb4
- 관련 Issue: #4

## 1. 설계 원칙

사용자 생성 기록과 YES24 상품 정보를 분리한다. YES24 이용약관 제6조는 허용 범위 밖의 데이터 저장·가공·배포 등을 금지한다. ISBN13·상품번호의 장기 보관과 일시 캐싱의 구체적 허용 범위는 공개 FAQ 및 약관에서 명시적으로 확인되지 않았다. 따라서 books의 식별자 저장과 외부 메타데이터의 임시 캐시는 승인 여부를 확인해야 하는 조건부 설계안이며, 허용 확인 전 실제 지속 저장 및 캐시 운영은 보류한다. 사용자 생성 기록은 외부 데이터와 분리한다. 도서 정보가 표시되는 화면에서 YES24 출처 및 상품 링크를 제공한다. 외부 데이터를 대량 축적하거나 원본 또는 파생 분석 데이터셋으로 저장하지 않는다.

MVP는 5개 테이블을 사용한다. 독서 메모, 목표, 세션, 재독 이력은 후속 기능이다. 통계와 추천은 요청 시 계산한다.

## 2. ERD

```mermaid
erDiagram
    USERS ||--o{ LIBRARY_ITEMS : owns
    BOOKS ||--o{ LIBRARY_ITEMS : references
    USERS ||--o{ TAGS : owns
    LIBRARY_ITEMS ||--o{ LIBRARY_ITEM_TAGS : has
    TAGS ||--o{ LIBRARY_ITEM_TAGS : labels
    USERS {
        BIGINT id PK
        VARCHAR email UK
        VARCHAR password_hash
        VARCHAR nickname
        DATETIME created_at
        DATETIME updated_at
    }
    BOOKS {
        BIGINT id PK
        BIGINT yes24_item_id UK
        VARCHAR isbn13
        DATETIME created_at
    }
    LIBRARY_ITEMS {
        BIGINT id PK
        BIGINT user_id FK
        BIGINT book_id FK
        ENUM status
        INT current_page
        DECIMAL rating
        TEXT review
        DATETIME started_at
        DATETIME finished_at
        DATETIME created_at
        DATETIME updated_at
    }
    TAGS {
        BIGINT id PK
        BIGINT user_id FK
        VARCHAR name
        DATETIME created_at
    }
    LIBRARY_ITEM_TAGS {
        BIGINT library_item_id PK,FK
        BIGINT tag_id PK,FK
        BIGINT user_id FK
    }
```

`library_item_tags.user_id`는 소유권을 DB에서도 검증하기 위해 추가한다. 아래 복합 FK를 사용한다.

## 3. 테이블 명세

### users

| 컬럼 | 타입 | NULL | 제약/기본값 | 설명 |
|---|---|---|---|---|
| id | BIGINT UNSIGNED | N | PK, AUTO_INCREMENT | 사용자 ID |
| email | VARCHAR(255) | N | UNIQUE | 로그인 이메일 (trim, 소문자) |
| password_hash | VARCHAR(255) | N | | 비밀번호 해시 |
| nickname | VARCHAR(50) | N | | 표시 이름 |
| created_at | DATETIME(6) | N | UTC 현재 시각 | 생성 일시 |
| updated_at | DATETIME(6) | N | UTC 현재 시각 | 수정 일시 |

비밀번호는 Argon2id로 해시하며 응답 및 로그에 노출하지 않는다. 이메일은 MVP에서 로그인 식별자로 사용하고 이메일 인증/재설정은 범위 밖이다.

### books

| 컬럼 | 타입 | NULL | 제약/기본값 | 설명 |
|---|---|---|---|---|
| id | BIGINT UNSIGNED | N | PK, AUTO_INCREMENT | 내부 도서 ID |
| yes24_item_id | BIGINT UNSIGNED | N | UNIQUE, > 0 | YES24 상품 번호 |
| isbn13 | VARCHAR(13) | Y | 유효한 ISBN13 또는 NULL | 보조 도서 식별값 |
| created_at | DATETIME(6) | N | UTC 현재 시각 | 생성 일시 |

상품 번호가 유일 식별자다. ISBN13은 세트/판본/전자책 구분을 위해 UNIQUE로 제한하지 않는다. 사용자가 등록한 도서만 식별자를 보관하며, 마지막 서재 참조 삭제 후 미참조 행은 정리할 수 있다.

### library_items

| 컬럼 | 타입 | NULL | 제약/기본값 | 설명 |
|---|---|---|---|---|
| id | BIGINT UNSIGNED | N | PK, AUTO_INCREMENT | 서재 기록 ID |
| user_id | BIGINT UNSIGNED | N | FK users.id | 소유자 |
| book_id | BIGINT UNSIGNED | N | FK books.id | 내부 도서 ID |
| status | ENUM('WANT_TO_READ','READING','COMPLETED') | N | WANT_TO_READ | 독서 상태 |
| current_page | INT UNSIGNED | N | 0 | 사용자가 읽은 페이지 |
| rating | DECIMAL(2,1) | Y | 0.5~5.0, 0.5 간격 | 사용자 별점 |
| review | TEXT | Y | 최대 2000자 (API 검증) | 사용자 감상평 |
| started_at | DATETIME(6) | Y | NULL | 독서 시작 시각 |
| finished_at | DATETIME(6) | Y | NULL | 완독 시각 |
| created_at | DATETIME(6) | N | UTC 현재 시각 | 등록 일시 |
| updated_at | DATETIME(6) | N | UTC 현재 시각 | 수정 일시 |

제약 및 인덱스:
- UNIQUE(user_id, book_id): 사용자별 중복 등록 방지.
- UNIQUE(id, user_id): 연결 테이블의 복합 FK 대상.
- INDEX(user_id, status, updated_at, id): 서재 필터 및 정렬.
- INDEX(user_id, status, finished_at): 완독 통계.
- CHECK(rating IS NULL OR (rating BETWEEN 0.5 AND 5.0 AND MOD(rating * 10, 5) = 0)).
- CHECK((status = 'WANT_TO_READ' AND current_page = 0 AND started_at IS NULL AND finished_at IS NULL) OR (status = 'READING' AND started_at IS NOT NULL AND finished_at IS NULL) OR (status = 'COMPLETED' AND started_at IS NOT NULL AND finished_at IS NOT NULL AND finished_at >= started_at)).
- FK user_id ON DELETE CASCADE, book_id ON DELETE RESTRICT.

### tags

| 컬럼 | 타입 | NULL | 제약/기본값 | 설명 |
|---|---|---|---|---|
| id | BIGINT UNSIGNED | N | PK, AUTO_INCREMENT | 태그 ID |
| user_id | BIGINT UNSIGNED | N | FK users.id | 소유자 |
| name | VARCHAR(50) | N | trim, 1~50자 | 태그명 |
| created_at | DATETIME(6) | N | UTC 현재 시각 | 생성 일시 |

- UNIQUE(user_id, name): 동일 사용자 내 이름 중복 금지 (utf8mb4_unicode_ci 비교 기준).
- UNIQUE(id, user_id): 연결 테이블 복합 FK 대상.
- FK user_id ON DELETE CASCADE.

### library_item_tags

| 컬럼 | 타입 | NULL | 제약 | 설명 |
|---|---|---|---|---|
| library_item_id | BIGINT UNSIGNED | N | PK 일부, FK | 서재 기록 |
| tag_id | BIGINT UNSIGNED | N | PK 일부, FK | 태그 |
| user_id | BIGINT UNSIGNED | N | 복합 FK 일부 | 공통 소유자 |

- PRIMARY KEY(library_item_id, tag_id).
- FK(library_item_id, user_id) REFERENCES library_items(id, user_id) ON DELETE CASCADE.
- FK(tag_id, user_id) REFERENCES tags(id, user_id) ON DELETE CASCADE.
- 별도 users FK는 중복이므로 불필요하다 (양쪽 복합 FK로 소유자 일치 보장).
- INDEX(tag_id, user_id), INDEX(library_item_id, user_id).
- 태그 연결은 소유권 검증 후 단일 트랜잭션으로 교체한다.

## 4. 상태 및 진행률 규칙

| 상태 | current_page | started_at | finished_at |
|---|---|---|---|
| WANT_TO_READ | 0 | NULL | NULL |
| READING | 0 이상 | 필수 | NULL |
| COMPLETED | 전체 페이지 수가 알려져 있으면 그 값 | 필수 | 필수 |

- 최초 등록은 WANT_TO_READ 또는 READING 또는 COMPLETED 가능. 읽는 중/완독 등록 시 서버 현재 시각을 기본값으로 적용한다. 날짜를 직접 수정하는 기능은 MVP에서 제공하지 않는다.
- READING으로 이동 시 기존 started_at 유지 또는 최초 시각 설정. COMPLETED에서 READING으로 변경하면 finished_at 제거.
- COMPLETED로 변경 시 started_at이 없으면 현재 시각 설정, finished_at은 현재 시각 설정 (이미 COMPLETED면 유지). 알려진 전체 페이지 수로 current_page를 맞춘다. 페이지 수가 없으면 기존 값을 유지한다.
- WANT_TO_READ로 이동하면 current_page=0, started_at=NULL, finished_at=NULL. 별점/감상평/태그는 유지한다.
- 진행률 수정은 READING 상태에서만 허용하고, 페이지가 전체 페이지에 도달해도 자동 완독하지 않는다.
- 전체 페이지 수가 양수이면 current_page 범위를 검증한다. 메타데이터가 정상 조회되었지만 pages가 없으면 0 이상만 허용. 외부 조회 자체가 실패하면 페이지 변경 및 완독 처리 요청을 503으로 실패시켜 재시도하도록 한다. 일반 서재 조회는 사용자 기록만으로도 가능하다.
- 진행률은 COMPLETED이면 100, 그 외 전체 페이지 수가 양수이면 min(100, current_page / total_pages * 100)을 소수점 첫째 자리까지 반올림. 전체 페이지 수 불명이면 null.
- 시작/완독 시각은 UTC 저장, API는 ISO 8601 UTC(Z) 반환. MySQL 연결 시간대 UTC를 보장한다.

## 5. 통계·취향·추천

- 월별 및 연간 집계는 Asia/Seoul 현지 날짜를 UTC 반개구간 [시작, 다음 기간 시작)으로 변환한다. 현재 COMPLETED이고 finished_at이 범위 내인 행만 COUNT한다.
- 재독/완독 이벤트 이력을 별도 저장하지 않으므로 상태 변경, 삭제 시 과거 통계도 변경될 수 있다.
- 대분류는 goodsSortNm의 첫 하이픈 뒤 첫 분류명을 사용하고, 없으면 UNKNOWN으로 집계한다. 외부 메타데이터를 영구 저장하지 않는다.
- 취향 분석 대상은 현재 COMPLETED 서재 기록. 카테고리 분모는 완독 수, 태그 분모는 태그 연결 수(다중 태그 가능). 카테고리 조회 실패도 UNKNOWN에 포함하고 partial=true로 표시한다.
- 추천은 완독 도서의 상위 카테고리와 사용자 태그를 이용해 YES24 검색/베스트셀러를 소량 실시간 호출한다. categoryId와 goodsSortNm은 직접 매핑되지 않으므로 매핑 가능하다고 가정하지 않는다. 카테고리명은 검색어로 사용할 수 있지만 결과 일치 보장 없음. 결과 중 기존 서재 itemId를 제외하고 중복 제거한다. 초기 사용자는 국내도서 베스트셀러로 대체한다. API 데이터셋/임베딩 축적 금지.

## 6. 외부 연동·캐시

- 서버 환경변수 YES24_API_KEY만 사용. 브라우저에 노출하지 않는다.
- 허용 범위 확인 후 적용할 MVP 프로세스 내 TTL 캐시 설계안: 기본 600초, 최대 512개 키, 제한 동시 호출, 만료 즉시 조회 대상 제외/정리. DB·디스크·백업에 외부 메타데이터 미저장. 가격/판매정보는 MVP에서 반환하지 않음.
- 검색/상세/카테고리/베스트셀러 캐시 키는 정규화된 요청 파라미터별로 구분. 만료된 캐시를 영구 대체 데이터로 사용하지 않는다.
- 외부 호출은 현재 공식 기본 한도(일 5,000회, 초당 버스트 제한의 수치는 계정 정책 확인)를 넘지 않도록 서비스 전체 제한을 적용하는 방향으로 구현. MVP 단일 프로세스 전제, 실제 계정 한도 확인; FAQ 기준 일일 한도는 계정 단위이며 KST 자정 초기화. 429는 무한 재시도하지 않는다.
- 서재 조회에서 외부 실패 시 book=null, metadata_status=UNAVAILABLE, COMPLETED 이외 progress_percent=null. 사용자 데이터는 반환한다.

## 7. 참고 자료 및 미확정 사항

- https://developers.yes24.com/support/faq (호출 제한, 인증, 데이터 이용 관련 FAQ)
- https://developers.yes24.com/support/terms (제6조; 식별자 장기 보관·캐싱 범위는 별도 문의 필요)
- https://developers.yes24.com/docs (인증, 요청 제한)
- 실제 외부 API 호출 결과: 2026-12-03 검색·상세·카테고리 HTTP 200.
- 본 문서는 제안된 설계 계약이다. YES24 데이터 이용 범위 확인, FE 담당자 합의, MySQL 실제 제약조건 구현/검증, 베스트셀러 연동 및 오류/호출 제한 테스트는 후속 작업이다.
