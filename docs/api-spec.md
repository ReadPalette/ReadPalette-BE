# ReadPalette REST API 명세 (MVP)

- 작성일: 2026-12-03
- 버전: v0.1 설계안 (FE 합의 및 구현 전)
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
{"id":1,"yes24_item_id":12345,"status":"READING","current_page":120,"total_pages":300,"progress_percent":40.0,"rating":null,"review":null,"started_at":"2026-12-03T04:00:00Z","finished_at":null,"created_at":"2026-12-03T04:00:00Z","updated_at":"2026-12-03T04:00:00Z","tags":[],"metadata_status":"AVAILABLE","book":{"yes24_item_id":12345,"isbn13":null,"title":"예시 도서","author":"예시 저자","publisher":"예시 출판사","published_date":"2026-01-01","category_name":"국내도서-소설/시/희곡","cover_url":null,"product_url":"https://www.yes24.com/product/goods/12345","source":"YES24"}}
```

- `book`은 BookSummary 또는 null. `metadata_status`: AVAILABLE/UNAVAILABLE. 외부 조회 실패 시 기록은 유지하고 book=null, total_pages=null. COMPLETED는 progress_percent=100, 그 외 전체 페이지 수 미확인 시 null.
- rating은 JSON number 또는 null. review, started_at, finished_at은 null 가능. tags는 Tag 배열.
- 페이지 목록: `{"items":[],"page":1,"page_size":20,"total_count":0,"total_pages":0}`. total_pages는 페이지 개수(도서 페이지 수와 문맥으로 구분).

## 2. Endpoint 요약

| Method | Path | 인증 | 성공 |
|---|---|---|---|
| POST | /auth/register | X | 201 |
| POST | /auth/login | X | 200 |
| GET | /users/me | O | 200 |
| GET | /books/search | X | 200 |
| GET | /books/categories | X | 200 |
| GET | /books/bestsellers | X | 200 |
| GET | /books/{item_id} | X | 200 |
| GET | /library | O | 200 |
| POST | /library | O | 201 |
| GET | /library/{id} | O | 200 |
| PATCH | /library/{id} | O | 200 |
| DELETE | /library/{id} | O | 204 |
| PATCH | /library/{id}/progress | O | 200 |
| PUT | /library/{id}/review | O | 200 |
| GET | /tags | O | 200 |
| POST | /tags | O | 201 |
| DELETE | /tags/{id} | O | 204 |
| PUT | /library/{id}/tags | O | 200 |
| GET | /statistics/monthly | O | 200 |
| GET | /statistics/yearly | O | 200 |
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
- q 필수, page/page_size 선택. 서버는 YES24 `/goods/itemList`의 query, category=BOOK, page, pageSize, detail=N으로 요청한다.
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
{"yes24_item_id":12345,"status":"WANT_TO_READ"}
```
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
- 200: LibraryItem; 404/422/503.

### PATCH /library/{id}/progress
Request:
```json
{"current_page":120}
```
- READING 상태 전용, 정수 0 이상. 전체 페이지 수가 확인되면 초과 불가. 메타데이터는 조회 성공했으나 pages가 없는 경우 상한 없이 입력 가능. 외부 조회 실패 503. 진행률 100%가 되어도 상태 자동 변경 없음.
- 200: LibraryItem; 400(상태 오류), 404, 422, 503.

### PUT /library/{id}/review
Request:
```json
{"rating":4.5,"review":"독서 감상평"}
```
- rating/review 키 둘 다 필수, 각 null 허용(삭제). rating 0.5~5.0, 0.5점 간격. review 최대 2000자. 독서 상태 무관.
- 200: LibraryItem; 404/422.

### DELETE /library/{id}
- 사용자 서재 기록 및 연결 태그 삭제. 태그 자체는 유지. 다른 사용자 기록에 영향 없음.
- 204: 응답 body 없음. 404: 없음/타 사용자.

## 6. 태그 (Issue #15)

### GET /tags
- 200: `{"items":[{"id":1,"name":"SF","created_at":"2026-12-03T04:00:00Z"}]}`. 사용자 태그 목록, 이름 ASC, id ASC. MVP 페이지네이션 없음.

### POST /tags
Request: `{"name":"SF"}`
- trim 후 1~50자. 201: Tag. 중복 409, 형식 오류 422.

### DELETE /tags/{id}
- 태그 및 해당 연결만 삭제. 204 body 없음; 404.

### PUT /library/{id}/tags
Request: `{"tag_ids":[1,2]}`
- 기존 연결 전체 교체. 빈 배열은 모든 연결 해제. 양의 정수 배열, 중복 금지, 도서당 최대 20개. 소유권을 모든 ID에 대해 검증하고 원자적으로 반영.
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
- 현재 COMPLETED 기록 전체 기준. 대분류별 권수 및 비율, 태그 연결별 횟수 및 비율. 비율은 0~100 범위 소수점 1자리 반올림, 합계 반올림 오차 가능. 태그 분모는 연결 수, 카테고리 분모는 완독 수. 외부 조회 실패는 UNKNOWN, partial=true.
- 200 예시:
```json
{"completed_count":2,"tag_assignment_count":3,"partial":false,"categories":[{"name":"소설/시/희곡","count":2,"percentage":100.0}],"tags":[{"id":1,"name":"SF","count":2,"percentage":66.7},{"id":2,"name":"추리","count":1,"percentage":33.3}]}
```
- 집계 대상이 없으면 completed_count=0, tag_assignment_count=0, partial=false, categories=[], tags=[]. count DESC, name ASC 정렬.
- FE는 category_name/분류 관련 도서 정보 화면에 YES24 출처를 표시하고 개별 상품을 표시할 경우 해당 링크를 제공한다.

## 8. 추천 (Issue #18)

### GET /recommendations?limit=10
- limit 1~20, 기본 10. 완독 기록의 상위 카테고리/사용자 태그를 검색어로 활용하고, 초기 사용자 또는 후보 부족 시 국내도서 베스트셀러 보완. 기존 서재 상품 제외, item_id 중복 제거. 후보가 적으면 limit보다 적게 반환. 외부 원본/파생 데이터셋을 축적하지 않는다.
- categoryId와 goodsSortNm 직접 연결은 제공하지 않으므로 억지 매핑하지 않는다. 사용자 태그 검색 결과는 실제 세부 장르 일치가 보장되지 않는다.
- 200 예시:
```json
{"strategy":"PREFERENCE","partial":false,"items":[{"book":{"yes24_item_id":12345,"isbn13":null,"title":"예시 도서","author":"예시 저자","publisher":null,"published_date":null,"category_name":"국내도서-소설/시/희곡","cover_url":null,"product_url":"https://www.yes24.com/product/goods/12345","source":"YES24"},"reason":"등록한 SF 태그를 기반으로 검색한 도서"}]}
```
- strategy=PREFERENCE 또는 POPULAR. 부분 실패 시 유효 후보만 반환하고 partial=true; 모든 필요한 외부 요청 실패는 503. 단순 규칙 기반이며 LLM/ML 없음.

## 9. FE 통합 체크

- [ ] snake_case 타입/공통 오류 형식 합의
- [ ] 로그인 토큰 전달, 401 만료 시 로그인 화면 이동
- [ ] 외부 메타데이터 unavailable/null/빈 목록 UI 대응
- [ ] 도서 표시 화면 YES24 출처 및 상품 링크 표시
- [ ] 중복 서재/태그 409 UX, 422 입력 오류 표시
- [ ] 날짜 KST 표시 및 통계 차트 연결
- [ ] Swagger 실제 구현과 이 계약 비교
- [ ] FE 담당자 합의 후 버전 확정

## 10. 관련 자료 및 범위

- YES24 FAQ: https://developers.yes24.com/support/faq
- YES24 개발자 문서: https://developers.yes24.com/docs
- 외부 API 키는 서버 전용. CORS는 로컬 FE origin `http://localhost:3000` 및 배포 FE origin을 환경변수로 허용한다.
- 본 API는 설계안이며 현재 구현된 엔드포인트가 아님. 실제 호출 제한, 베스트셀러 파라미터, 인증 및 소유권, DB 마이그레이션은 각 구현 Issue에서 테스트한다.
