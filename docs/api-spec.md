# ReadPalette REST API 명세 (MVP)

- 작성일: 2026-12-03
- 버전: v0.2 구현 상태 (FE 연동 현황은 §9 및 §11.8 참고)
- Base URL: `http://localhost:8000/api/v1`
- Swagger: `http://localhost:8000/docs`
- JSON: snake_case, UTF-8
- 관련 문서: [ERD](./erd.md), [YES24 검증](./yes24-api.md)

## 1. 공통 규칙

- 공개: 회원가입, 로그인, 도서 검색/상세/카테고리/베스트셀러. 나머지는 JWT 인증 필수.
- 헤더 `Authorization: Bearer <access_token>`; JSON 요청 `Content-Type: application/json`.
- 응답은 리소스 객체 자체 또는 목록 객체. 별도의 success/data 래퍼는 사용하지 않는다.
- 일시: ISO 8601 UTC(Z), 날짜: YYYY-MM-DD. 월/연 통계 입력은 KST 달력 기준.
- 내부 ID와 YES24 상품 ID는 JSON number로 반환한다(MVP 범위에서 안전 정수). 경로의 `item_id`는 YES24 상품 ID, `id`는 서재 또는 태그 내부 ID.
- 목록 페이지는 1부터 시작, page_size 기본 20, 최대 50. 검색어는 trim 후 1~100자.
- PATCH의 생략 필드는 변경하지 않는다. 명시적 null은 nullable 필드만 허용. 미지원 필드 및 빈 PATCH는 422.
- 사용자 식별은 토큰에서 얻으며 요청 user_id는 받지 않는다. 타 사용자 리소스 접근은 404로 응답한다.
- 응답 예시는 테스트용 가상 값이며 실 API 응답이 아니다.

### 공통 오류

```json
{"error":{"code":"VALIDATION_ERROR","message":"입력값을 확인해 주세요.","details":[{"field":"rating","message":"0.5점 단위로 입력해 주세요."}]}}
```

`details`는 배열이며 상세가 없으면 `[]`. FastAPI RequestValidationError 및 HTTPException도 이 형식으로 변환한다.

| HTTP | code | 상황 |
|---|---|---|
| 400 | BAD_REQUEST | 비즈니스 규칙에 맞지 않는 요청 |
| 401 | INVALID_CREDENTIALS / UNAUTHORIZED | 로그인 실패, 토큰 누락·만료·위조 |
| 404 | NOT_FOUND | 상품/서재/태그 없음 또는 접근 불가 |
| 409 | EMAIL_ALREADY_EXISTS / LIBRARY_ITEM_EXISTS / TAG_ALREADY_EXISTS | 중복 |
| 422 | VALIDATION_ERROR | 요청 형식·범위 오류 |
| 429 | RATE_LIMITED | 자체 API 호출 제한 |
| 502 | UPSTREAM_ERROR | YES24 비정상 응답/형식 오류 |
| 503 | UPSTREAM_UNAVAILABLE | YES24 연결 실패·타임아웃·호출 제한 |
| 500 | INTERNAL_ERROR | 예상하지 못한 서버 오류 |

401 응답은 `WWW-Authenticate: Bearer` 포함. 외부 서버 키/스택 트레이스는 반환하지 않는다. YES24 한도 초과는 서비스 외부 의존성 오류로 503 처리하며 Retry-After를 알 수 있는 경우 전달한다.

### 공통 스키마

`User`
```json
{"id":1,"email":"reader@example.com","nickname":"reader","created_at":"2026-12-03T04:00:00Z","updated_at":"2026-12-03T04:00:00Z"}
```

`BookSummary` (외부 조회 데이터, DB 영구 저장 대상 아님)
```json
{"yes24_item_id":12345,"isbn13":null,"title":"예시 도서","author":"예시 저자","publisher":"예시 출판사","published_date":"2026-01-01","category_name":"국내도서-소설/시/희곡","cover_url":null,"product_url":"https://www.yes24.com/product/goods/12345","source":"YES24"}
```

`BookDetail` = BookSummary + 다음 필드 (각각 nullable)
```json
{"subtitle":null,"total_pages":300,"external_rating":9.0,"description":null,"table_of_contents":null,"ebook_id":null}
```

- title, yes24_item_id, product_url, source는 필수. author/publisher/published_date/category_name/isbn13/cover_url은 null 가능. `publishDate`는 YYYYMMDD를 날짜로 파싱하며 유효하지 않으면 null. external_rating은 외부 평점 원래 스케일이며 사용자 별점과 별개.
- `goodsSortNm`을 category_name으로 그대로 반환하며 categoryId를 유추하지 않는다.
- `Tag`: `{"id":1,"name":"SF","created_at":"2026-12-03T04:00:00Z"}`

`LibraryItem`
```json
{"id":1,"yes24_item_id":12345,"status":"READING","reading_format":null,"current_page":120,"total_pages":300,"progress_percent":40.0,"rating":null,"review":null,"started_at":"2026-12-03T04:00:00Z","finished_at":null,"created_at":"2026-12-03T04:00:00Z","updated_at":"2026-12-03T04:00:00Z","tags":[],"metadata_status":"AVAILABLE","book":{"yes24_item_id":12345,"isbn13":null,"title":"예시 도서","author":"예시 저자","publisher":"예시 출판사","published_date":"2026-01-01","category_name":"국내도서-소설/시/희곡","cover_url":null,"product_url":"https://www.yes24.com/product/goods/12345","source":"YES24"}}
```

- `book`은 BookSummary 또는 null. `metadata_status`: AVAILABLE/UNAVAILABLE. 외부 조회 실패 시 기록은 유지하고 book=null, total_pages=null. COMPLETED는 progress_percent=100, 그 외 전체 페이지 수 미확인 시 null.
- reading_format은 PAPER/EBOOK/AUDIOBOOK 또는 null(미지정). 외부 상품 유형과 독립적이다.
- rating은 JSON number 또는 null. review, started_at, finished_at은 null 가능. tags는 Tag 배열.
- 페이지 목록: `{"items":[],"page":1,"page_size":20,"total_count":0,"total_pages":0}`. total_pages는 페이지 개수(도서 페이지 수와 문맥으로 구분).

## 2. Endpoint 요약

업무 API 35개가 구현됐다. 헬스체크는 이 목록에서 제외한다.

| Method | Path | 인증 | 성공 |
|---|---|---|---|
| POST | /auth/register | X | 201 |
| POST | /auth/login | X | 200 |
| GET | /users/me | O | 200 |
| GET | /books/search | X | 200 |
| GET | /books/categories | X | 200 |
| GET | /books/category-tree | X | 200 |
| GET | /books/category-tree/{node_id}/bestsellers | X | 200 |
| GET | /books/bestsellers | X | 200 |
| GET | /books/{item_id} | X | 200 |
| GET | /library | O | 200 |
| POST | /library | O | 201 |
| GET | /library/{id} | O | 200 |
| PATCH | /library/{id} | O | 200 |
| PATCH | /library/{id}/reading-period | O | 200 |
| DELETE | /library/{id} | O | 204 |
| GET | /library/{id}/notes | O | 200 |
| POST | /library/{id}/notes | O | 201 |
| PATCH | /library/{id}/notes/{note_id} | O | 200 |
| DELETE | /library/{id}/notes/{note_id} | O | 204 |
| PATCH | /library/{id}/progress | O | 200 |
| POST | /library/{id}/sessions | O | 201 / 200(재시도) |
| PATCH | /library/{id}/format | O | 200 |
| PUT | /library/{id}/review | O | 200 |
| GET | /tags | O | 200 |
| POST | /tags | O | 201 |
| DELETE | /tags/{id} | O | 204 |
| PUT | /library/{id}/tags | O | 200 |
| GET | /statistics/monthly | O | 200 |
| GET | /statistics/yearly | O | 200 |
| GET | /statistics/summary | O | 200 |
| GET | /statistics/activity | O | 200 |
| GET | /goals/yearly | O | 200 |
| PUT | /goals/yearly/{year} | O | 200 |
| GET | /statistics/preferences | O | 200 |
| GET | /recommendations | O | 200 |

## 3. 인증 및 사용자 (Issue #6~7)

### POST /auth/register
Request:
```json
{"email":"reader@example.com","password":"example-only-password","nickname":"reader"}
```
- 이메일 형식 및 최대 255자, trim 후 소문자. 비밀번호 8~128자, 닉네임 trim 후 1~50자.
- 201: User. 중복 이메일 409, 입력 오류 422.

### POST /auth/login
Request:
```json
{"email":"reader@example.com","password":"example-only-password"}
```
Response 200:
```json
{"access_token":"<JWT>","token_type":"bearer","expires_in":3600}
```
- JWT HS256, sub는 사용자 ID 문자열, iat/exp 포함. 서버 비밀키 사용. 수명 1시간, MVP refresh token 미구현; 만료 시 재로그인. 비밀번호 검증 Argon2id.
- 실패 401, 형식 오류 422, 로그인 요청 제한 429. FE는 토큰을 메모리 관리하는 방식 권장(새로고침 시 재로그인); 키나 토큰 로그 금지.

### GET /users/me
Request body 없음. 200: User, 401: 인증 오류.

## 4. 도서 (Issue #8~10)

### GET /books/search?q=삼체&page=1&page_size=20
- q 필수, page/page_size 선택. 서버는 YES24 `/goods/itemList`에 BOOK 및 EBOOK 유형을 각각 요청하고 결과를 통합한다.
- 200: 공통 페이지 목록, items=BookSummary[]. 검색 결과 없음은 200 + 빈 배열. 외부 검색어 자동 교정 가능.
- 422: 잘못된 검색어/페이지. 외부 오류는 공통 502/503.

### GET /books/{item_id}
- item_id 양의 정수. YES24 `/goods/itemDetail`에 searchType=ItemId, query=item_id, detail=Y.
- 200: BookDetail (Summary 필드와 Detail 추가 필드를 한 객체에 포함). 결과 없음 404, 형식 오류 422, 외부 오류 502/503.

### GET /books/categories
- 요청 body/query 없음. YES24 `/category/list`의 중첩 목록 data를 정규화한다.
- 200 예시:
```json
{"items":[{"category_id":"001","category_name":"국내도서","category_full_path":"국내도서","category_url":"https://www.yes24.com/product/category/display/001"}]}
```
- category_id 문자열(앞자리 0 유지). MVP는 국내도서 및 그 하위 경로만 반환. 외부 오류 502/503.

### GET /books/bestsellers?category_id=001&page=1&page_size=20
- category_id 기본 `001`, 숫자로 구성된 문자열. 국내도서 카테고리 목록에서 존재 여부 확인. YES24 베스트셀러 API로 연결한다(실제 파라미터·응답은 Issue #10에서 검증).
- 200: 공통 페이지 목록, items=BookSummary[] (순위 순서 유지). 존재하지 않는 category_id 404, 형식 오류 422, 외부 오류 502/503.

## 5. 개인 서재 (Issue #11~14)

### POST /library
Request:
```json
{"yes24_item_id":12345,"status":"WANT_TO_READ","reading_format":"EBOOK"}
```
- reading_format 생략/null은 미지정. PAPER/EBOOK/AUDIOBOOK만 허용. 기존 요청 호환 유지.
- status 생략 시 WANT_TO_READ. YES24 상세 확인 후 식별자 upsert 및 서재 등록을 한 트랜잭션으로 수행. 기본 current_page=0, 완독 등록 시 알려진 전체 페이지 수 적용. started_at/finished_at은 상태 규칙에 따라 서버 자동 처리.
- 201: LibraryItem. 중복 409, 도서 없음 404, 입력 오류 422, 외부 오류 502/503.

### GET /library?status=READING&tag_id=1&page=1&page_size=20&sort=updated_desc
- status/tag_id 선택(둘 다 있으면 AND), sort는 updated_desc(기본), created_desc, finished_desc. NULL finished_at 마지막; 동률 id DESC. 본인 소유 레코드만 반환. 존재하지 않거나 타인 tag_id는 404.
- 200: 공통 페이지 목록, items=LibraryItem[]. 메타데이터 부분 실패 시에도 기록 반환.

### GET /library/{id}
- 200: LibraryItem. 소유하지 않거나 없음 404.

### PATCH /library/{id}
Request:
```json
{"status":"COMPLETED"}
```
- 허용 필드는 status만. 시작/완독 시각 자동 처리. 상세 상태 규칙은 ERD 참고. 동일 상태 변경은 멱등적으로 유지. 외부 조회가 필요한 상태 변경(완독)에서 실패 시 503.
- 200: LibraryItem; 404/422/503. 완독에 필요한 외부 조회 중 DB 잠금을 해제하며 저장 전에 소유권, 상품과 상태를 재확인한다.

### PATCH /library/{id}/reading-period (Issue #54)

JWT로 인증된 본인 서재의 시작일과 완독일을 수정한다. 아래는 두 날짜를 함께 바꾸는 요청이다.

```json
{"started_date":"2025-08-01","finished_date":"2025-08-20"}
```

| 현재 상태 | started_date | finished_date |
|---|---|---|
| WANT_TO_READ | 불가 | 불가 |
| READING | 가능 | 불가 |
| COMPLETED | 가능 | 가능 |

- 필드 하나 이상을, 실제 존재하는 `YYYY-MM-DD` 문자열로 보낸다. 두 필드를 바꾸려면 한 요청에 함께 보낸다. 생략한 필드와 기존 값의 KST 날짜를 다시 보낸 필드는 원래 시각을 유지한다. null, 빈 객체, 추가 필드는 422다.
- 날짜는 서비스 KST(UTC+09:00) 기준이다. 변경한 날짜는 해당 KST 날짜의 00:00을 UTC로 변환해 저장한다. 변경한 완독일이 보존된 시작일과 같은 KST 날짜인데 자정이 시작 시각보다 이르면, 완독 시각은 보존된 시작 시각과 같은 값으로 저장한다. 이는 날짜 입력을 표현하기 위한 정규화다.
- 오늘 이후 날짜, 변경 시 UTC 저장 범위를 벗어나는 날짜(KST 1000-01-02 이전), 생략 필드를 포함해 시작보다 앞선 완독 시각 또는 서버 현재 시각보다 미래인 최종 시각은 422다. 시작일과 완독일이 같은 날짜는 허용한다.
- 200 응답은 기존 LibraryItem이다. `started_at`과 `finished_at`은 기존 UTC ISO 8601 Z 형식을 유지한다. 동일 날짜 재요청은 DB UPDATE를 생략해 updated_at도 유지한다. 상태 위반은 400 BAD_REQUEST, 인증 오류는 401, 없는 서재 또는 타인 서재는 404다. 날짜 검증 오류는 공통 422 VALIDATION_ERROR 형식이다.
- 완독 기간 필터, 월별·연간 완독 집계 및 연간 목표 달성률은 수정된 finished_at을 즉시 사용한다. 일별 독서 세션과 활동 기록은 보존된다.
- FE는 응답 시각에서 KST 날짜를 구해 입력 폼에 표시하고, 변경한 날짜만 날짜 문자열로 보낸다. 저장 후 서재 상세·목록·완독 기간 필터와 통계·목표를 다시 조회한다. 도서 메타데이터 조회 실패에도 수정은 저장되며 기존 부분 실패 응답(`book=null`, `metadata_status=UNAVAILABLE`)을 사용한다.

### PATCH /library/{id}/progress
Request:
```json
{"current_page":120}
```
- READING 상태 전용, 정수 0 이상. 전체 페이지 수가 확인되면 초과 불가. 메타데이터는 조회 성공했으나 pages가 없는 경우 상한 없이 입력 가능. 외부 조회 실패 503. 진행률 100%가 되어도 상태 자동 변경 없음.
- 200: LibraryItem; 400(상태 오류), 404, 422, 503.

### PATCH /library/{id}/format (#42)
Request:
```json
{"reading_format":"PAPER"}
```
- reading_format 키 필수, PAPER/EBOOK/AUDIOBOOK/null 허용. null은 미지정으로 전환. 빈 객체/추가 필드/잘못된 값은 422.
- 모든 독서 상태에서 수정 가능. 형태만 수정하며 진행률/상태/독서 시작·완독 시각/평가/세션은 유지. 같은 값이면 UPDATE 생략.
- 200: LibraryItem. JWT 필수, 타 사용자/없는 기록은 404. 메타데이터 조회 장애에도 사용자 기록 저장 유지, book=null 및 metadata_status=UNAVAILABLE 반환.
- 기존 행은 null. 오디오북 시간 진행률 및 매체별 통계는 별도 범위.

### PUT /library/{id}/review
Request:
```json
{"rating":4.5,"review":"독서 감상평"}
```
- rating/review 키 둘 다 필수, 각 null 허용(삭제). rating은 JSON number 0.5~5.0, 0.5점 간격만 허용(문자열, boolean 금지). review는 문자열 최대 2000자, 원문 유지(빈 문자열 허용, 삭제는 null). 독서 상태 무관. 다른 필드 변경 금지.
- 동일 평가 재요청은 UPDATE 생략. DB 저장 후 선택적으로 메타데이터를 조회하며 YES24 조회 실패에도 평가가 저장되고 200 LibraryItem(book=null, metadata_status=UNAVAILABLE)이 반환된다.
- 200: LibraryItem; 404/422.

### DELETE /library/{id}
- 사용자 서재 기록 및 연결 태그 삭제. 태그 자체는 유지. 다른 사용자 기록에 영향 없음.
- 204: 응답 body 없음. 404: 없음/타 사용자.

## 6. 태그 (Issue #15)

### GET /tags
- 200: `{"items":[{"id":1,"name":"SF","created_at":"2026-12-03T04:00:00Z"}]}`. 사용자 태그 목록, 이름 ASC, id ASC. MVP 페이지네이션 없음.

### POST /tags
Request: `{"name":"SF"}`
- trim 후 1~50자 문자열. 같은 사용자의 이름은 MySQL utf8mb4_unicode_ci 기준으로 중복 금지(대소문자 등 collation 규칙 적용). 201: Tag. 중복 409 TAG_ALREADY_EXISTS, 형식 오류 422.

### DELETE /tags/{id}
- 태그 및 해당 연결만 삭제. 204 body 없음; 404.

### PUT /library/{id}/tags
Request: `{"tag_ids":[1,2]}`
- 기존 연결 전체 교체. 빈 배열은 모든 연결 해제. 엄격한 양의 정수 배열(안전 정수 범위), 중복 금지, 도서당 최대 20개. 소유권을 모든 ID에 대해 검증하고 원자적으로 반영. 교체 요청 성공 시 서재 updated_at 갱신. 모든 LibraryItem 응답은 실제 연결 태그를 이름 ASC/id ASC 순으로 반환하며 외부 메타데이터 실패 시에도 유지. 잠금 충돌은 503 SERVICE_UNAVAILABLE 및 Retry-After: 1.
- 200: LibraryItem; 404(서재/태그 없음 또는 타인 소유), 422. 일부만 저장하지 않는다.

## 7. 통계 (Issue #16~17)

### GET /statistics/monthly?year=2026&month=12
- year 1900~9998, month 1~12, 생략 시 KST 현재 연/월. month만 주면 현재 연도.
- 매일 0건 포함, 현재 완독 상태이고 finished_at이 해당 KST 월 범위 내인 기록만 집계.
- 200 예시 (12월은 실제 응답에 31개 일자 전체 포함):
```json
{"year":2026,"month":12,"timezone":"Asia/Seoul","completed_count":1,"daily_counts":[{"date":"2026-12-01","count":0},{"date":"2026-12-02","count":1}]}
```
- 위 예시는 배열 일부만 표시. 입력 오류 422.

### GET /statistics/yearly?year=2026
- year 기본 KST 현재 연도. 1~12월 전체 포함. 200 예시(배열 일부):
```json
{"year":2026,"timezone":"Asia/Seoul","completed_count":3,"monthly_counts":[{"month":1,"count":0},{"month":2,"count":3}]}
```

### GET /statistics/preferences
- JWT 필수. 현재 COMPLETED인 본인 서재 전체를 집계한다. 완독 권수가 카테고리 비율의 분모다. 태그 비율의 분모는 완독 도서에 연결된 본인 태그의 총 연결 수다. 태그가 여러 개면 각각 세며, 태그가 없는 도서는 태그 분모에 포함하지 않는다.
- 200 예시:
```json
{"completed_count":2,"rated_count":1,"tag_assignment_count":3,"partial":false,"categories":[{"name":"소설/시/희곡","count":2,"percentage":100.0,"rated_count":1,"avg_rating":4.5,"score":88.9}],"tags":[{"id":1,"name":"SF","count":2,"percentage":66.7,"rated_count":1,"avg_rating":4.5,"score":88.9},{"id":2,"name":"추리","count":1,"percentage":33.3,"rated_count":0,"avg_rating":null,"score":null}]}
```
- 완독이 없으면 모든 수치는 0, `partial=false`, `categories=[]`, `tags=[]`다. 두 배열은 `count DESC, name ASC`로 정렬된다. 조회 실패와 별점 계산 정책은 §11.6을 참고한다.
- FE는 분류 관련 도서 정보 화면에 YES24 출처를 표시하고 개별 상품을 표시할 때 해당 링크를 제공한다.

## 8. 추천 (Issue #18)

### GET /recommendations?limit=10
- JWT 필수. limit 기본 10, 범위 1~20. 사용자 서재의 모든 상태에 등록된 상품을 제외한다. YES24 상품 ID로 중복을 제거하며, 제목이 같아도 상품 ID가 다르면 각각 반환할 수 있다.
- 200 예시:
```json
{"strategy":"PREFERENCE","partial":false,"items":[{"book":{"yes24_item_id":12345,"isbn13":null,"title":"예시 도서","author":"예시 저자","publisher":null,"published_date":null,"category_name":"국내도서-SF","cover_url":null,"product_url":"https://www.yes24.com/product/goods/12345","source":"YES24"},"reason":"평가한 SF 분야의 도서","reasons":["평가한 SF 분야의 도서","사용자가 등록한 SF 태그를 검색한 결과"],"score":88.9}]}
```
- 취향 검색 후보가 응답에 있으면 PREFERENCE, 그 외에는 POPULAR다. 후보 부족 시 국내도서 베스트셀러로 보완하며, 전체 후보가 적으면 limit보다 적게 반환한다. 정상적으로 조회된 빈 목록은 200이다.
- 취향 분석이 불완전하거나 일부 후보 조회가 실패하면 partial=true다. 모든 후보 공급 조회가 실패하면 503 UPSTREAM_UNAVAILABLE이다. 후보 선정과 호출 예산은 §11.7을 참고한다.

## 9. FE 통합 체크

FE develop `298c573`의 API 호출 코드, 타입, 화면 및 기능 플래그 확인 기준이다.

- [x] 기존 업무 API 32개의 경로와 메서드, snake_case 및 공통 오류 형식 대조
- [ ] #54 독서 기간 수정은 [FE Issue #27](https://github.com/mxxxdxxx/ReadPalette-FE/issues/27)에서 연동·브라우저 검증
- [x] Bearer 토큰 전달, 인증 요청의 401 처리, 204 빈 응답 처리 확인
- [x] 태그·별점·독서 형태·세션, 월별·연간 통계·summary·완독 기간 필터가 FE 코드에 반영됨
- [x] 검색·서재 화면에서 YES24 상품 링크 및 서재 메타데이터 조회 실패 표시 확인
- [ ] 연간 목표, 독서 활동, 취향 분석, 추천, 메모의 FE 기능 플래그 활성화 및 화면 연동 검증
- [ ] 취향 점수와 추천 이유 확장 표시 활성화 및 화면 검증
- [ ] 배포 환경에서 프록시, 인증 흐름과 주요 화면 검증

## 10. 관련 자료 및 범위

- YES24 FAQ: https://developers.yes24.com/support/faq
- YES24 개발자 문서: https://developers.yes24.com/docs
- 외부 API 키는 서버 전용이다. FE는 Next.js에서 같은 출처의 `/api/v1` 요청을 BE에 전달한다. 배포 주소, 프록시·CORS 정책과 운영 설정은 배포 검증에서 확정한다.
- YES24 이용 권한, 계정 한도, 검색 필터·신상품 공급은 확인이 남아 있다. 외부 데이터의 지속 저장과 요청 간 캐시 운영은 보류하며 개발 테스트는 Mock과 합성 데이터를 사용한다.

## 11. v0.2 FE v3 대응 확장 계약

§2에 포함된 확장 API의 상세 정책이다. JSON 예시는 가상 데이터이며 시간은 UTC ISO 8601, 날짜·연도 집계 기준은 Asia/Seoul이다. DB 제약은 [ERD §8](./erd.md)을 참고한다.

### 11.2 연간 독서 목표 / 올해의 책장 (#23)

GET /goals/yearly?year=2026은 인증된 사용자의 목표를 조회한다. year 생략 시 현재 KST 연도를 사용하며, 허용 범위는 1900~9998이다.

200 예시:
```json
{"year":2026,"target_count":12,"completed_count":5,"achievement_percent":41.7}
```
- 미설정 시 target_count=null, achievement_percent=null. completed_count는 연간 통계와 동일하게 해당 KST 연도에 완독했고 현재 상태가 COMPLETED인 본인 서재 기록을 센다.
- PUT /goals/yearly/{year}는 `{"target_count":12}`를 받아 본인의 해당 연도 목표를 생성하거나 갱신하고, 위 형식으로 200을 반환한다. target_count는 JSON 정수 1~365만 허용한다. 경로 연도 범위는 조회와 동일하다. 추가 필드와 입력 형식·범위 오류는 422, JWT 누락·오류는 두 API 모두 401이다.
- achievement_percent는 completed_count / target_count × 100을 소수점 첫째 자리까지 반올림한 JSON 숫자다. 목표 초과 시 100을 넘을 수 있다. 책장 칸 채움은 FE가 목표/완독 수를 이용하여 구성한다.
- 올해 완독 도서 목록은 GET /library?status=COMPLETED&finished_year=2026&sort=finished_desc&page=1&page_size=50로 별도 페이지네이션 조회. 기존 목록에 finished_year(1900~9998), finished_month(1~12, year 필수) 선택 필터 지원(#16). 필터 사용 시 COMPLETED인 행만 반환, 다른 status를 명시하면 422. KST 기간 반개구간을 UTC로 변환. FE는 필요한 페이지를 추가 조회하고 책장 순서를 finished_at 오름차순으로 표시. book=null일 때 제목 없이 안전하게 표시.

### 11.3 독서 진행률과 일일 기록 (#13/#24)

기존 PATCH /library/{id}/progress {"current_page":120}는 절대 페이지 정정 API. READING 전용. 전체 페이지 도달 시 자동 완독하지 않고, 활동 이벤트도 생성하지 않는다. 정수 0~4294967295, 알려진 전체 페이지 이하, 외부 조회 실패 503. 상태 위반 400, 유효하지 않은 페이지 422, 소유권 404.

POST /library/{id}/sessions 요청:
```json
{"request_id":"df0a48b2-c2fb-46c7-8891-6d4149916efe","pages_read":30}
```
201 예시:
```json
{"id":15,"library_item_id":1,"request_id":"df0a48b2-c2fb-46c7-8891-6d4149916efe","reading_date":"2026-12-03","pages_read":30,"current_page_after":150,"created_at":"2026-12-03T07:00:00Z"}
```
- request_id는 FE가 독서 기록 제출마다 생성하는 UUID. 같은 요청 재시도에는 동일 UUID 사용. pages_read 엄격한 정수 1~2000. 날짜 직접 입력 없음; 서버가 KST 날짜 지정.
- READING 상태 전용. 상태 오류 400, 타인/없는 기록 404, 동일 UUID 다른 서재/증가량 409, 잘못된 형식 또는 전체 페이지/DB 상한 초과 422, 외부 조회 실패 503.
- 동일 요청 재시도는 200 및 최초 Session 응답, 추가 페이지 증가 없음. UUID 중복 확인/페이지 증가/세션 저장을 원자적으로 처리. FE는 성공 응답 후 GET /library/{id}와 activity/summary를 갱신한다. 타 사용자의 UUID와는 독립.
- 마지막 페이지에 도달해도 자동 완독하지 않는다. FE는 명시적 상태 변경으로 완독을 처리한다.
- 절대 페이지 정정/수동 완독/상태 초기화는 일일 기록에 포함되지 않는다. 과거 세션 정정·삭제 및 독서 시간은 후순위. 서재 삭제 시 세션도 삭제되어 통계 변경 가능.

### 11.4 활동 통계 / 홈 요약 (#16/#25)

GET /statistics/activity (JWT 필수, 200, 인증 실패 시 401)
```json
{"timezone":"Asia/Seoul","as_of":"2026-12-03","today_pages":30,"today_logged":true,"total_pages_read":180,"streak":2,"longest_streak":3,"pages_last_14":[{"date":"2026-11-20","pages":0},{"date":"2026-12-03","pages":30}]}
```
- `as_of`는 KST 기준 오늘이다. `pages_last_14`는 오늘을 포함한 최근 14일을 오름차순으로 반환하며, 기록 없는 날의 `pages`는 0이다. 예시 배열에는 일부 날짜만 표시했다. 최근 7일이 필요하면 마지막 7개를 사용한다.
- 본인의 남아 있는 독서 세션을 도서와 현재 서재 상태에 관계없이 날짜별로 합산한다. `today_pages`는 오늘의 합계, `today_logged`는 오늘 세션 존재 여부, `total_pages_read`는 오늘까지 저장된 세션의 전체 합계다. 미래 날짜는 모든 집계에서 제외한다.
- `streak`는 오늘 기록이 있으면 오늘, 없으면 어제부터 이어지는 기록 날짜 수다. 두 날짜 모두 기록이 없으면 0이다. `longest_streak`는 오늘까지의 전체 기록에서 가장 긴 연속 날짜 수다. 같은 날짜의 여러 세션은 연속일 계산에서 하루로 센다.
- 기록이 없으면 모든 수치가 0이고 `today_logged`는 false다. 절대 페이지 수정, 상태 변경, 수동 완독은 활동을 생성하지 않는다. 서재 삭제로 세션이 함께 삭제되면 집계가 달라질 수 있다. 독서 시간과 임의 기간 캘린더는 후속 범위다.

GET /statistics/summary
```json
{"status_counts":{"WANT_TO_READ":3,"READING":2,"COMPLETED":5},"rated_count":4,"avg_rating":4.25}
```
- 현재 서재 전체 기준 상태별 권수, 별점 있는 기록 수와 평균(소수점 2자리; 없으면 null). 취향 분석 rated_count(완독 기준)와 다름. 외부 도서 조회 없이 계산.
- 홈의 읽는 중 도서는 GET /library?status=READING, 연간 완독 권수는 GET /statistics/yearly, 목표는 GET /goals/yearly, 추천은 GET /recommendations 사용. 부분 실패 시 해당 섹션만 안내; 시안처럼 모든 호출을 하나의 성공 조건으로 묶지 않음.
- 기존 월별/연간 통계 응답 형식은 유지. #16은 KST(서비스 고정 UTC+09:00) 경계, 빈 날짜/월 0, 전체 서재 평균은 소수점 둘째 자리 ROUND_HALF_UP. 과거 상태 변경/삭제에 따라 통계도 변경된다. 장르 집계는 #17, 목표/활동은 #23/#25.

### 11.5 인상 깊은 문장 / 메모 (#22)

GET /library/{id}/notes?page=1&page_size=20은 `items`, `page`, `page_size`, `total_count`, `total_pages`를 반환한다. 기본값은 page=1, page_size=20이며 page_size는 최대 50이다. created_at DESC, id DESC로 정렬한다. 메모가 없는 본인 서재는 200과 빈 배열을 반환한다.

POST /library/{id}/notes
```json
{"text":"기억하고 싶은 문장","page":120}
```
201 Note:
```json
{"id":7,"library_item_id":1,"text":"기억하고 싶은 문장","page":120,"created_at":"2026-12-03T07:00:00Z","updated_at":"2026-12-03T07:00:00Z"}
```
- text는 엄격한 문자열이며 앞뒤 공백 제거 후 1~1000자다. page 생략 또는 null을 허용한다. 값이 있으면 엄격한 정수 1~4294967295이며, 전체 페이지 수가 알려져 있으면 해당 수 이하로 제한한다.
- PATCH /library/{id}/notes/{note_id}는 text와 page 중 하나 이상을 받아 200 Note를 반환한다. 추가 필드와 text=null은 422다. page=null은 페이지를 지우고, 생략한 필드는 최신 DB 값을 유지한다. 정규화 후 값이 같으면 updated_at을 유지한다.
- 생성 시 양수 page를 지정하거나 PATCH로 새 양수 page로 바꿀 때 YES24 상세가 필요하다. 조회 실패는 503이며 정상 응답에 전체 페이지 수가 없으면 DB 상한만 적용한다. 읽기, 삭제, text-only 수정, 동일 페이지 요청, page 생략·해제에는 외부 조회가 없다.
- DELETE는 204와 빈 body를 반환한다. 모든 메모 API는 JWT가 필요하며 모든 독서 상태를 지원한다. 서재·메모가 없거나 본인 소유가 아니거나 메모가 다른 서재에 속하면 404다. 서재 삭제 시 연결 메모도 삭제된다. 메모는 서재별 경로로 조회하며 일시는 UTC ISO 8601 Z 형식으로 반환한다.

### 11.6 취향 분석 집계 정책 (#17 구현)

- 카테고리는 YES24 상세의 `goodsSortNm`을 사용한다. `국내도서` 또는 대소문자를 무시한 `eBook` 접두사 뒤에서 확인되는 첫 분류를 사용하고, 공백과 대소문자 차이를 정규화해 동일 분류를 묶는다. 세부 장르와 카테고리 ID는 추정하지 않는다.
- 카테고리가 없거나 분류할 수 없거나 YES24 상세가 404·502·503으로 실패하면 `UNKNOWN`으로 집계하고 `partial=true`로 표시한다. 외부 조회가 모두 실패해도 완독 수, 태그와 별점 집계를 포함해 200을 반환한다. `UNKNOWN`은 카테고리 분포와 평가에 포함하고 향후 추천의 선호 장르 후보에서는 제외한다.
- 전체 및 그룹별 `rated_count`는 별점이 null이 아닌 완독 도서 수다. 그룹 `avg_rating`은 소수점 둘째 자리, 비율과 점수는 소수점 첫째 자리까지 ROUND_HALF_UP을 적용한다. 반올림 때문에 비율의 합계는 100과 차이가 날 수 있다.
- `score`는 반올림 전 평균을 사용해 `(평균 - 0.5) / 4.5 × 100`으로 계산한 0~100의 환산값이다. 평가 없는 그룹의 평균과 점수는 null이다. 평가가 3권 미만이어도 API는 계산 가능한 점수를 반환하며, 데이터 부족 안내와 표시 여부는 FE에서 처리한다.
- DB 읽기 트랜잭션을 마친 뒤 상품별로 요청당 한 번, 최대 4개를 동시에 조회한다. 외부 메타데이터는 영구 저장하거나 요청 간 캐싱하지 않는다.

### 11.7 추천 후보·점수·호출 예산 (#18 구현)

- 별점이 있는 완독이 3권 이상이면 #17의 평가된 카테고리와 태그에서 각각 상위 2개를 고른다. 정렬 기준은 점수 DESC, 평가 수 DESC, 권수 DESC, 이름 ASC다. UNKNOWN 카테고리는 제외한다. 실제 그룹 이름으로 검색하고 대소문자만 다른 키워드는 한 번만 사용한다. 기준을 충족하지 못하거나 유효한 그룹이 없으면 베스트셀러만 조회한다.
- 검색어마다 BOOK과 EBOOK의 첫 페이지(20권)를 독립적으로 조회한다. 어느 한 유형이 실패해도 다른 유형의 결과를 유지한다. 공급 순서는 카테고리·태그 키워드 순서, BOOK→EBOOK 순서, 각 조회의 응답 순서다.
- 후보의 실제 대분류를 #17과 같은 방식으로 정규화하고, 평가된 카테고리가 일치하면 그 점수를 사용한다. 점수가 있는 후보를 내림차순으로 배치하며 동점과 미평가 후보는 각각 공급 순서를 유지한다. 분류 불명확·미평가 및 베스트셀러 후보의 점수는 null이다.
- reason은 항상 reasons의 첫 항목이다. 분류가 일치하면 그 근거를 표시하고, 검색 이유에는 실제 검색한 키워드를 표시한다. 같은 상품이 여러 키워드에서 나오면 추가 근거를 병합한다. 태그 검색은 후보에 태그가 연결됐다는 의미가 아니다.
- 평가가 3권 미만이어도 현재는 #17 상세 조회를 수행해 취향 분석의 partial 값을 보존한다. 해당 경로에서 상세를 생략하는 최적화는 partial 의미 합의 후 검토한다.
- 후보 공급 예산은 요청당 최대 10회다. 검색 최대 8회와 보완 시 국내도서 분류 목록 1회 및 베스트셀러 첫 페이지(50권) 1회를 포함한다. #17 취향 상세 조회는 이 후보 예산과 별도로 완독 상품당 한 번이며, DB 읽기 트랜잭션 종료 후 수행된다. 두 단계는 순차 실행하며 외부 조회는 요청당 최대 4개를 동시에 진행한다. 외부 데이터는 요청 간 캐싱하거나 영구 저장하지 않는다.

### 11.8 FE 이관 체크 및 합의 항목

| FE 화면 | 실제 계약 / 수정 |
|---|---|
| 로그인 | /auth/register, /auth/login, /users/me + Bearer; 데모 세션 제거 |
| 홈 | /library, /goals/yearly, /statistics/summary, /statistics/yearly, /statistics/activity, /recommendations; 부분 실패 분리 |
| 책 찾기 | /books/search(q 필수), /books/categories, /books/{item_id}; 검색 장르 필터 미지원이면 숨기고 베스트셀러 분류 탐색 사용 |
| 내 서재 | /library 페이지네이션, yes24_item_id 정수, status 대문자 enum, book=null 안전 처리, 상태/진도/평가/태그/세션/메모 API 분리 |
| 취향 | /statistics/preferences, /statistics/yearly; 기존 비율과 별점 점수 구분 |
| 추천 | /recommendations?limit=5, items/reason/reasons/score nullable, 실제 출처/상품 링크 |

- [x] 클라이언트의 세션 UUID와 201·200 재시도 처리, 자동 완독 없이 명시적 상태 변경하는 API 흐름 확인
- [x] 미설정 목표의 null, 취향·추천 점수의 null 및 메모 페이지의 null을 FE 타입에서 확인
- [ ] 비활성 기능의 서버 응답과 화면 동작을 활성화한 상태에서 통합 검증
- [ ] 실제 YES24 이용 권한·계정 한도 및 배포 환경 검증

## 12. 통합 도서 검색 (#41)

- 국내 종이책 및 전자책 통합 검색
- 기존 검색 API 요청 및 응답 구조 유지
- 유형별 검색 결과를 교차 배치
- 한 유형의 결과 소진 시 나머지 유형 반환
- 전체 검색 결과 수를 기준으로 페이지네이션
- 서로 다른 상품 ID는 별도 도서로 유지
- 전자책의 전체 페이지 수가 없으면 null 처리
- 외부 API 오류 발생 시 기존 502/503 정책 적용
- 외국도서 및 비도서 상품은 검색 범위 제외
- 검색 결과의 실시간 변경에 따라 페이지 간 결과가 달라질 수 있음

## 13. 계층형 장르 탐색 (#56)

두 공개 API를 별도 추가했다. 기존 평면 카테고리, 국내도서 기본 `category_id=001`, 키워드 검색 및 추천 공급 경로는 기존 계약을 유지한다. [공급 범위 확인](./yes24-api.md#11-카테고리-계층-탐색-확인-범위-56) 및 [FE Issue #28](https://github.com/mxxxdxxx/ReadPalette-FE/issues/28)을 참고한다.

### 계층 모델과 매핑

`GET /books/category-tree`는 인증 없이 200과 `items`를 반환한다. 트리는 `categoryFullPath`의 `>` 구분자로 구성하며 3단계 이상의 하위 경로를 지원한다. 국내도서와 전자책 루트는 출처로 보존하되 화면 탭으로 사용하지 않는다.

- 정규화된 루트와 전체 표시 경로의 SHA-256으로 안정적인 불투명 노드 ID를 만든다. 경로 조각의 가장자리 공백만 정리하고, 서로 다른 상위 경로의 동명 분류를 구분한다. 종이책·전자책 사이에서 의미가 같다는 근거가 생긴 경로만 명시적으로 한 노드에 연결한다.
- 원본 목록에서 받은 문자열 ID, 이름, 전체 경로, 링크를 보존한다. 같은 원본 ID는 공급 집합에서 한 번만 사용하고 충돌하는 행은 임의 선택하지 않는다. 상품의 분류명, 서점 링크의 숫자, ISBN으로 조회 ID를 만들지 않는다.
- 중간 경로가 목록에 별도 ID로 존재하지 않으면 트리의 펼침 그룹으로만 사용한다. 확인된 조회 가능 원본이 붙은 노드만 선택으로 결과를 불러온다. 현재는 문서화된 국내도서 목록에서 실제로 반환된 하위 ID만 조회 대상으로 사용한다. 전자책 계열의 eBook·전자책 표기는 수신하면 출처와 함께 표시할 수 있지만, 경로별 조회 근거가 확보되기 전에는 전자책 원본을 선택 가능 공급원으로 활성화하지 않는다. 원본이 없는 상위 노드에서 하위를 자동으로 조회하지 않는다. 화면의 ‘전체’는 기존 국내도서 기본 조회를 사용하는 UI 선택으로 둘 수 있다.
- 아래는 그룹만 있는 경우의 **구조 예시**다. `id`는 BE 트리 내부의 불투명 키이며 YES24 ID가 아니다. 조회 가능한 노드의 `sources`에는 `category_id`, `category_name`, `category_full_path`, `category_url`, `source`(YES24)를 반환한다.

```json
{"items":[{"id":"group-key","name":"표시 그룹 예시","selectable":false,"sources":[],"children":[]}]}
```

### 결과 조회 및 페이지 방식

`GET /books/category-tree/{node_id}/bestsellers?limit=20&cursor=...`는 인증 없이 200을 반환한다. `limit`은 1~50, 기본 20이며 `cursor`는 후속 요청에서만 사용한다. `items`는 기존 BookSummary를 사용한다. 이 결과는 각 원본 분류의 베스트셀러를 조합한 탐색 목록이다. YES24가 공식 집계한 통합 판매 순위를 뜻하지 않는다.

1. 카테고리 목록을 요청당 한 번 검증하고 승인된 원본 ID별로 베스트셀러 첫 페이지(최대 50개)를 조회한다. 원본 ID가 하나면 응답 순서를 유지한다. 복수면 국내도서 우선, 이후 루트 및 원본 문자열 ID 순서로 각 원본의 동일 순위에서 한 권씩 교차 배치한다. 동일 상품 ID는 첫 등장만 남기며, 제목·ISBN이 같아도 상품 ID가 다르면 별도 후보로 유지한다.
2. 탐색 요청은 **목록 1회 + 원본 조회 최대 4회**, 동시 베스트셀러 조회 최대 2개로 제한한다. 원본 개수가 4개를 넘는 그룹은 일단 펼침 그룹으로 둔다. 요청 내 재호출이나 하위 분류 순회는 하지 않는다.
3. 다음 페이지는 제한된 후보 집합 안에서만 커서로 이동한다. 커서는 노드·요청 크기·위치와 공급 성공 집합 및 정렬된 상품 ID의 검증값을 포함한다. 다음 요청에서는 같은 범위를 다시 조회한다. 결과가 달라지면 409 CATEGORY_RESULTS_CHANGED로 첫 페이지 재조회를 안내한다. 커서는 버전·노드·limit·위치·성공한 원본 ID·검증값을 담은 Base64url JSON에 HMAC-SHA-256 서명을 붙이며 최대 1024자다. 서명에는 기존 `JWT_SECRET_KEY`에서 커서 전용 문자열로 파생한 키를 사용한다. 신규 환경변수는 없으며 기존 JWT 비밀키를 바꾸면 발급된 커서도 무효화된다. 형식·서명·노드·limit·위치가 유효하지 않으면 422다. 이 방식은 요청 간 외부 데이터 캐싱을 요구하지 않는다.
4. 합산한 원본 `totalCount`로 고유 상품 수를 표시할 수 없으므로 `total_count`, `total_pages`는 이 계약에서 생략한다. `next_cursor=null`은 확보한 범위의 끝이다. `truncated`는 예산 때문에 정상 공급원의 후속 페이지를 조회하지 않았음을, `partial`은 실패한 공급원이 있음을 나타낸다.
5. 정상 빈 결과와 문서화된 `BEST_001`은 성공한 빈 원본으로 계산한다. 일부 원본의 타임아웃·429·502·503이나 예기치 않은 공급원 404는 `partial=true`로 처리한다. 필요한 원본 조회가 모두 실패하면 공통 503을 사용한다. 존재하지 않는 노드는 404이며, 펼침 전용 노드를 선택한 요청은 400으로 반환한다.

```json
{"items":[],"next_cursor":null,"partial":false,"truncated":false}
```

교차 매핑은 근거가 있는 정확한 경로만 적용할 수 있다. 운영에서는 등록된 교차 매핑이 없으며 전자책 다중 원본은 합성 fixture로 검증했다. 개별 장르의 Open API 노출, 전자책 베스트셀러 지원, 실제 호출 한도는 Issue #3 제약을 지키며 별도로 확인한다. FE는 실제 트리의 깊이를 렌더링하고 `selectable`로 펼침과 선택을 구분한다. 기존 키워드 검색 및 서재 등록의 독서 형태 선택은 동일하다.
