# ReadPalette ERD (MVP)

- 작성일: 2026-12-03
- 상태: 설계안 v0.2 검토용 (기존 v0.1 계약 유지, §8에 구현 상태와 확장안 기록)
- DB: MySQL 8.4 / InnoDB / utf8mb4
- 관련 Issue: #4

## 1. 설계 원칙

사용자 생성 기록과 YES24 상품 정보를 분리한다. ISBN13·상품번호의 장기 보관과 일시 캐싱 허용 범위는 공식 확인이 필요한 미확정 사항이다. 따라서 books의 식별자 저장과 외부 메타데이터의 임시 캐시는 승인 여부를 확인해야 하는 조건부 설계안이며, 허용 확인 전 실제 지속 저장 및 캐시 운영은 보류한다. 사용자 생성 기록은 외부 데이터와 분리한다. 도서 정보가 표시되는 화면에서 YES24 출처 및 상품 링크를 제공한다. 외부 데이터를 대량 축적하거나 원본 또는 파생 분석 데이터셋으로 저장하지 않는다.

v0.1 기본 설계는 5개 테이블을 사용한다. FE v3 대응 확장 테이블 3개와 구현 상태는 §8에 정의한다. 재독 이벤트 이력은 별도 범위이며 통계와 추천은 요청 시 계산한다.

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
        ENUM reading_format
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
| reading_format | ENUM(PAPER,EBOOK,AUDIOBOOK) | Y | NULL | 사용자가 선택한 독서 형태 (#42) |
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

- 최초 등록은 WANT_TO_READ 또는 READING 또는 COMPLETED 가능. 읽는 중/완독 등록 시 서버 현재 시각을 기본값으로 적용한다.
- READING으로 이동 시 기존 started_at 유지 또는 최초 시각 설정. COMPLETED에서 READING으로 변경하면 finished_at 제거.
- COMPLETED로 변경 시 started_at이 없으면 현재 시각 설정, finished_at은 현재 시각 설정 (이미 COMPLETED면 유지). 알려진 전체 페이지 수로 current_page를 맞춘다. 페이지 수가 없으면 기존 값을 유지한다.
- WANT_TO_READ로 이동하면 current_page=0, started_at=NULL, finished_at=NULL. 별점/감상평/태그는 유지한다.
- 진행률 수정은 READING 상태에서만 허용하고, 페이지가 전체 페이지에 도달해도 자동 완독하지 않는다.
- 전체 페이지 수가 양수이면 current_page 범위를 검증한다. 메타데이터가 정상 조회되었지만 pages가 없으면 0 이상만 허용. 외부 조회 자체가 실패하면 페이지 변경 및 완독 처리 요청을 503으로 실패시켜 재시도하도록 한다. 일반 서재 조회는 사용자 기록만으로도 가능하다.
- 진행률은 COMPLETED이면 100, 그 외 전체 페이지 수가 양수이면 min(100, current_page / total_pages * 100)을 소수점 첫째 자리까지 반올림. 전체 페이지 수 불명이면 null.
- 시작/완독 시각은 UTC 저장, API는 ISO 8601 UTC(Z) 반환. MySQL 연결 시간대 UTC를 보장한다.

- 수동 독서 기간 수정(#54)은 기존 시작·완독 시각 컬럼을 재사용한다. READING은 시작일, COMPLETED는 두 날짜를 허용한다. 대상 행 잠금 후 생략한 시각까지 포함한 최종 순서와 미래 여부를 검증한다.
- 변경한 날짜는 KST 자정의 UTC 시각을 저장한다. 새 완독일과 보존된 시작일이 같은 KST 날짜에서 자정이 시작보다 이르면 시작과 같은 시각을 저장한다. 날짜가 같거나 생략한 필드는 기존 시각을 유지한다.
- 날짜 변경은 완독 기간과 연간 목표의 기존 집계에 반영된다. 독서 상태, 페이지, 평가, 태그, 메모, 독서 세션과 활동은 보존된다.

## 5. 통계·취향·추천

- 월별 및 연간 집계는 Asia/Seoul 현지 날짜를 UTC 반개구간 [시작, 다음 기간 시작)으로 변환한다. 현재 COMPLETED이고 finished_at이 범위 내인 행만 COUNT한다.
- 재독/완독 이벤트 이력을 별도 저장하지 않으므로 상태 변경, 삭제 시 과거 통계도 변경될 수 있다.
- 대분류는 goodsSortNm에서 국내도서·eBook 접두사 뒤의 확인 가능한 첫 분류다. 접두사와 분류명은 대소문자 차이를 정규화하며, 명확한 경로가 없으면 UNKNOWN으로 집계한다. 외부 메타데이터는 영구 저장하거나 요청 간 캐싱하지 않는다.
- 취향 분석(#17)은 본인의 현재 COMPLETED 서재 기록을 집계한다. 카테고리 분모는 완독 수이며, 태그 분모는 복합 키로 소유자가 일치하는 태그 연결 수다. 태그 집계는 그룹별 연결 수, 별점 수 및 별점 합계를 조회한다. 읽기 트랜잭션 종료 후 외부 상세를 조회하며, 누락·실패한 분류는 UNKNOWN에 포함하고 partial=true로 표시한다.
- 추천(#18)은 본인의 서재 상품 ID를 상태와 관계없이 제외한다. #17 취향 결과와 서재 ID를 같은 읽기 트랜잭션에서 가져온 뒤 트랜잭션을 종료하고 외부 조회를 수행한다. 평가가 충분하면 상위 카테고리·태그 이름으로 종이책과 전자책을 조회하고 부족한 후보는 국내도서 베스트셀러로 채운다. 추천 데이터를 위한 신규 테이블은 추가하지 않는다.

## 6. 외부 연동·캐시

- 서버 환경변수 YES24_API_KEY만 사용. 브라우저에 노출하지 않는다.
- 허용 범위 확인 후 적용할 MVP 프로세스 내 TTL 캐시 설계안: 기본 600초, 최대 512개 키, 제한 동시 호출, 만료 즉시 조회 대상 제외/정리. DB·디스크·백업에 외부 메타데이터 미저장. 가격/판매정보는 MVP에서 반환하지 않음.
- 검색/상세/카테고리/베스트셀러 캐시 키는 정규화된 요청 파라미터별로 구분. 만료된 캐시를 영구 대체 데이터로 사용하지 않는다.
- 외부 호출 제한 수치, 초기화 시각, 계정별 허용 범위는 공식 확인 필요. 확인 후 서비스 전체 제한을 적용하며 429는 무한 재시도하지 않는다.
- 서재 조회에서 외부 실패 시 book=null, metadata_status=UNAVAILABLE, COMPLETED 이외 progress_percent=null. 사용자 데이터는 반환한다.

## 7. 참고 자료 및 미확정 사항

- https://developers.yes24.com/support/faq (호출 제한, 인증, 데이터 이용 관련 FAQ)
- https://developers.yes24.com/support/terms (제6조; 식별자 장기 보관·캐싱 범위는 별도 문의 필요)
- https://developers.yes24.com/docs (인증, 요청 제한)
- 실제 외부 API 호출 결과: 2026-12-03 검색·상세·카테고리 HTTP 200.
- 본 문서는 제안된 설계 계약이다. YES24 데이터 이용 범위 확인, FE 담당자 합의, MySQL 실제 제약조건 구현/검증, 베스트셀러 연동 및 오류/호출 제한 테스트는 후속 작업이다.


## 8. v0.2 FE v3 대응 확장안 (합의 대기)

참고: [FE PR #20](https://github.com/mxxxdxxx/ReadPalette-FE/pull/20), [v3 시안](https://github.com/mxxxdxxx/ReadPalette-FE/tree/b6c1aaf9db70ef9f45f3d0427b6f16bd68a69e04/prototype). 시안은 독립 목업이며 DB/API 구현 근거가 아니다. 아래 확장안은 기존 5개 테이블 및 제약을 변경하지 않고 3개를 추가하는 제안이다. 승인 후 #22~25에서 Alembic을 각각 적용한다. users/books/library_items는 현재 develop에 구현되어 있으며 tags/library_item_tags는 기존 #15 설계다. 실제 외부 식별자 지속 저장은 #3/#4 확인 전 추가 운영하지 않는다.

```mermaid
erDiagram
    USERS ||--o{ LIBRARY_ITEMS : owns
    BOOKS ||--o{ LIBRARY_ITEMS : references
    USERS ||--o{ TAGS : owns
    LIBRARY_ITEMS ||--o{ LIBRARY_ITEM_TAGS : has
    TAGS ||--o{ LIBRARY_ITEM_TAGS : labels
    USERS ||--o{ READING_GOALS : sets
    LIBRARY_ITEMS ||--o{ READING_SESSIONS : logs
    LIBRARY_ITEMS ||--o{ READING_NOTES : has
    READING_GOALS {
        BIGINT user_id PK,FK
        SMALLINT year PK
        SMALLINT target_count
        DATETIME created_at
        DATETIME updated_at
    }
    READING_SESSIONS {
        BIGINT id PK
        BIGINT library_item_id FK
        BIGINT user_id FK
        CHAR request_id
        DATE reading_date
        INT pages_read
        INT current_page_after
        DATETIME created_at
    }
    READING_NOTES {
        BIGINT id PK
        BIGINT library_item_id FK
        BIGINT user_id FK
        TEXT text
        INT page
        DATETIME created_at
        DATETIME updated_at
    }
```

### reading_goals (#23 구현)

| 컬럼 | 타입 | NULL | 제약/설명 |
|---|---|---|---|
| user_id | BIGINT UNSIGNED | N | PK 일부, FK users.id ON DELETE CASCADE |
| year | SMALLINT UNSIGNED | N | PK 일부, KST 연도, CHECK 1900~9998 |
| target_count | SMALLINT UNSIGNED | N | CHECK 1~365 |
| created_at | DATETIME(6) | N | UTC |
| updated_at | DATETIME(6) | N | UTC |

- PK(user_id, year)로 사용자·연도별 목표를 하나씩 저장한다. PUT은 해당 키로 한 번의 upsert를 수행한다. created_at은 최초 생성 시각이며 updated_at은 저장 요청 시 갱신된다. 미설정 시 저장된 행이 없으며 API에서 목표값은 null이다.
- 완독 수는 기존 KST 연간 완독 집계 결과를 사용한다. 달성률은 completed_count / target_count × 100을 소수점 첫째 자리까지 반올림한다. 100을 넘을 수 있으며 목표 미설정 시에는 null이다. 마이그레이션 리비전은 `b7e54c8b1a29`다.

### reading_sessions (#24)

| 컬럼 | 타입 | NULL | 제약/설명 |
|---|---|---|---|
| id | BIGINT UNSIGNED | N | PK, AUTO_INCREMENT |
| library_item_id | BIGINT UNSIGNED | N | 복합 FK 일부 |
| user_id | BIGINT UNSIGNED | N | 복합 FK 일부 |
| request_id | CHAR(36) ASCII | N | 정규화 UUID, 재시도 중복 방지 |
| reading_date | DATE | N | 서버가 생성 시 결정한 KST 날짜 |
| pages_read | INT UNSIGNED | N | CHECK 1~2000 |
| current_page_after | INT UNSIGNED | N | 적용 직후 누적 페이지 스냅샷 |
| created_at | DATETIME(6) | N | UTC |

- FK(library_item_id,user_id) REFERENCES library_items(id,user_id) ON DELETE CASCADE. UNIQUE(user_id,request_id), INDEX(user_id,reading_date), INDEX(library_item_id,user_id).
- 1개 요청 = 1개 실제 독서 활동 이벤트. 절대 페이지 PATCH(#13)와 구분한다. 절대 페이지 정정/수동 완독/상태 초기화는 새 세션을 생성하지 않는다. 세션은 누적 페이지 차이로 재구성하지 않는다.
- READING 상태 전용. WANT_TO_READ는 먼저 상태를 변경한다. COMPLETED 재독도 먼저 READING으로 전환하고 필요 시 절대 페이지를 정정한다. 일일 기록은 과거 상태 변경 이후에도 유지한다.
- 서버는 소유권, UUID 및 기존 요청을 확인하고, 도서 메타데이터를 조회한 뒤 트랜잭션에서 서재 행을 잠그고 상태·현재 페이지·중복 여부를 재검증한다. 현재 페이지 + pages_read가 INT UNSIGNED 상한 또는 알려진 total_pages를 넘으면 거부(422). 외부 조회 실패 시 503, 성공했으나 전체 페이지 수 불명이면 DB 상한까지 허용.
- 누적 페이지 업데이트 및 세션 INSERT를 한 트랜잭션에서 처리한다. 동일 사용자/UUID/서재/증가량 재요청은 최초 세션을 반환(200)하고 다시 증가시키지 않음. 같은 UUID의 다른 payload는 409. UNIQUE 충돌 경로는 rollback 후 최초 행을 재확인한다.
- 기존 정책에 맞추어 세션 기록도 100% 도달 시 자동 완독하지 않는 안을 권장한다. FE는 별도 완독 버튼을 제공. 시안의 자동 완독 및 초과 페이지 자동 절삭과 달라 합의 필요.
- 세션 수정/삭제·과거 날짜 입력·독서 시간은 후순위. 서재 삭제는 연결 세션도 삭제하므로 활동 통계가 바뀔 수 있음(삭제 확인 UI에 명시). 상태 변경은 세션을 삭제하지 않음.

### reading_notes (#22 구현)

| 컬럼 | 타입 | NULL | 제약/설명 |
|---|---|---|---|
| id | BIGINT UNSIGNED | N | PK, AUTO_INCREMENT |
| library_item_id | BIGINT UNSIGNED | N | 복합 FK 일부 |
| user_id | BIGINT UNSIGNED | N | 복합 FK 일부 |
| text | TEXT | N | trim 후 1~1000자 (API 검증) |
| page | INT UNSIGNED | Y | CHECK NULL 또는 1 이상, 알려진 전체 페이지 이하(API 검증) |
| created_at | DATETIME(6) | N | UTC |
| updated_at | DATETIME(6) | N | UTC |

- FK(library_item_id,user_id) REFERENCES library_items(id,user_id) ON DELETE CASCADE. INDEX(library_item_id,user_id,created_at,id).
- 사용자 직접 입력 문장과 메모를 저장한다. 목록은 인덱스로 서재·소유자를 제한하고 created_at DESC, id DESC로 읽는다. 서재가 삭제되면 복합 FK를 통해 메모도 삭제된다.
- 페이지 검증에 외부 상세가 필요하면 읽기 트랜잭션과 잠금을 해제한 후 조회한다. 이후 서재와 메모를 다시 확인하고 잠근 상태에서 최신 값을 기준으로 요청에 포함된 필드만 수정한다. 변경이 있을 때만 updated_at이 갱신된다.
- Alembic 리비전은 `e31b6a492cf0`이며 이전 리비전은 `b7e54c8b1a29`다.

### 독서 활동 집계 (#25 구현)

- `reading_sessions`의 `ix_reading_sessions_user_date (user_id, reading_date)`를 활용한다. 인증된 사용자와 KST 오늘 이하의 날짜로 범위를 제한하고, DB에서 `reading_date`별로 `SUM(pages_read)`를 계산한다. 결과는 기록이 있는 날짜당 한 행이다.
- 날짜별 합계로 전체 페이지 수와 KST 오늘을 포함한 최근 14일을 계산한다. 기록 없는 날짜는 0으로 채운다. 오늘 또는 어제에 끝나는 연속 날짜 수를 현재 연속일로 반환하고, 전체 기록 날짜에서 최장 연속일을 계산한다.
- 서재 상태와 관계없이 남아 있는 세션을 집계한다. 절대 페이지 수정, 상태 변경, 수동 완독은 세션을 생성하지 않는다. 서재 삭제 시 연결 세션이 CASCADE 삭제되어 통계가 달라질 수 있다.

### 집계 및 알고리즘 개정 제안 (#16~18)

- 서재 현황은 메타데이터 없이 현재 상태별 권수 및 사용자 별점 평균을 집계한다. 연간/월간 완독 목록은 finished_at KST 필터로 조회; 외부 실패에도 내부 완독 수 유지.
- 취향 분석의 평균과 점수는 별점이 있는 완독 기록을 사용한다. 평균은 소수점 둘째 자리, 점수와 비율은 소수점 첫째 자리까지 ROUND_HALF_UP을 적용한다. 점수는 반올림 전 평균으로 산출한다. 미평가 그룹의 평균과 점수는 null이며 평가가 3권 미만이어도 계산 가능한 점수는 반환한다.
- 추천 후보는 YES24 상품 ID로 중복 제거한다. 실제 후보 대분류가 평가된 카테고리와 일치할 때만 해당 점수를 사용한다. 동점 및 미평가 후보는 공급 순서를 유지한다. 태그는 검색어로 사용하며 카테고리 ID를 추정하지 않는다. 상세 조회 및 후보 조회의 외부 데이터는 영구 저장하거나 요청 간 캐싱하지 않는다.
- #3 데이터 이용 범위 확인 전 신규 실데이터 지속 저장 및 캐시 운영을 보류하며 합성 데이터/Mock으로 구현 및 테스트한다.

### 구현 순서 및 합의

- #12 완료/Push 및 PR → #13 절대 페이지 → #24 세션 → #14/#15 평가·태그 → #22 메모 → #23 목표 → #16 완독 통계 → #25 활동 → #17/#18 취향·추천 → #19~21 테스트·연동·배포.
- #22~25는 시안 호환 MVP 편입 추천 후보로 기존 분류 유지(팀 승인 전 일정 확정 아님).
- 결정 필요: 세션 자동 완독, 독서 목표 기본값, 메모/목표/활동의 범위, 신상품·장르 필터, 실제 YES24 이용 권한.
