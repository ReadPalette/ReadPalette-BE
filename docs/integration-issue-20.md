# Issue #20 FE·BE 통합 검증

## 검증 기준 및 환경

| 항목 | 기준 |
|---|---|
| BE | develop `f6d2567a57978afc79e71b20755ee83cf6ebbe51`에서 `chore/integration` 생성 |
| FE | 원격 develop `298c57321f9c0edbed009458cf37e5058423b7db`의 임시 스냅샷. 기존 FE 작업 트리의 미추적 디렉터리 보존 |
| 개발 Docker Compose | API 이미지 재빌드 및 실행. 기존 MySQL 컨테이너와 `readpalette-be_mysql_data` 볼륨 유지. Alembic current와 head 모두 `e31b6a492cf0` |
| 브라우저 실험 | Chrome Headless · Playwright, FE 프로덕션 빌드 → 동일 출처 Next.js rewrite → 실제 FastAPI → 임시 Docker MySQL 8.4 |
| 데이터 격리 | 임시 MySQL의 `quality_test` 스키마, 합성 계정·도서. YES24 의존성은 `httpx.MockTransport`로 교체. 브라우저 외부 요청도 차단 |

개발 Docker에서는 `/health`, `/health/db`, `/openapi.json`만 호출해 모두 200임을 확인했다. 브라우저의 쓰기 요청과 마이그레이션 다운그레이드는 임시 MySQL에서만 실행했다.

## API 계약과 FE 플래그

FE client의 32개 업무 API 경로와 메서드 집합은 BE OpenAPI와 동일했다. FE 요청·응답 정의와 OpenAPI의 snake_case, 주요 nullable 필드, Bearer 보안 및 성공 상태를 대조했다. Chrome에서 브라우저가 Next.js의 동일 출처 `/api/v1`로 요청하고 `API_BASE_URL`이 가리키는 BE로 전달되는 것을 확인했다. 프록시를 통한 JWT 처리, 204 빈 응답, 페이지네이션, 빈 검색·서재, 공통 오류 메시지와 KST 완독 기간 필터도 확인했다.

| FE 상태 | 확인 결과 |
|---|---|
| 활성화 | `review`, `tags`, `statistics` 모두 실제 화면 요청 확인. 독서 형태·세션도 실제 화면 요청 확인 |
| 비활성화 | `goals`, `activity`, `preferences`, `recommendations`, `notes`, `tasteScore` 모두 false. 해당 기능의 서버 계약은 브라우저의 동일 출처 API 요청으로 검증 |
| 후속 검증 | 비활성 기능의 화면 표시와 조작, 특히 목표 서버 저장 UI, 활동 달력, 취향·추천 점수와 이유 표시, 메모 화면은 기능을 활성화한 FE 빌드에서 검증 필요 |

## 시나리오별 실제 실행 결과

| 범위 | Chrome 화면 조작 | 동일 출처 API 또는 별도 테스트 |
|---|---|---|
| 인증 | 가입, 중복 이메일 안내, 로그인, 새로고침 후 유지, 로그아웃, 만료·위조 JWT로 로그인 화면 이동 및 저장 토큰 제거 | 다른 계정의 서재 404, 해당 계정의 빈 서재 확인 |
| 탐색 | 국내도서 분류와 베스트셀러, 종이책·전자책 검색, 24권 중 첫 20권 및 더 보기, 상세, YES24 출처 링크 표시, 검색 결과 없음 | 기존 공개 검색과 추천의 오류 정책은 각각 유지됨을 회귀 테스트로 확인 |
| 탐색 장애 | 합성 503 및 브라우저 네트워크 단절 후 재시도 성공. 느린 이전 응답이 빠른 새 검색 결과를 덮어쓰지 않음 | 실제 YES24 호출 없음 |
| 서재 | 등록과 중복 409 안내, 상태·형태·진행률·별점·감상·태그 연결 변경, 태그 및 서재 삭제의 204 처리, 완독 및 완료 기간 필터 | `reading_format=UNKNOWN`은 422, 미지정은 null. 완독의 진행률 변경 400, 음수 422. 태그 이름 변경 API는 현재 계약에 없으며 태그 연결 교체를 확인 |
| 세션 | 홈에서 읽은 페이지 기록, 저장 응답 유실 후 화면의 다시 보내기 | 같은 `request_id`로 재전송해 200이며 페이지가 한 번만 증가함 |
| 통계 | 서재 요약, 연간 차트, 월 선택 후 월별 차트 | 활동 14일 응답 및 삭제 후 페이지 합계 변경, 미설정 목표 null, 목표 등록·변경 및 달성률 확인 |
| 취향·추천 | 비활성 플래그 상태 확인 | 완독 평가 1권일 때 POPULAR 및 null 점수, 3권일 때 PREFERENCE 및 점수·대표 이유, 메타데이터 부분 실패의 UNKNOWN 및 partial 확인 |
| 메모 | 비활성 플래그 상태 확인 | 페이지 생략, 등록·페이지 포함 수정·목록·204 삭제, 서재 삭제 후 메모 접근 404 |
| 대체 표시 | 초기 빈 서재, `book=null`에서 YES24 상품 번호 표시, `total_pages=null`의 빈 상세 표시 | nullable 목표·추천 점수 확인 |

## FE 담당자 전달 항목

| 대상 | 관찰 및 권장 방향 |
|---|---|
| `src/app/library/page.tsx` 서재 목록 | 저자가 null이고 `book` 및 `metadata_status=AVAILABLE`이 유효해도 목록이 “도서 정보를 불러오지 못했어요”라고 표시한다. `r.book?.author ?? ...`가 저자 미상과 조회 실패를 같은 분기로 처리한다. 조회 실패 문구는 `book` 또는 `metadata_status`로 판단하고 저자 미상은 별도로 표시한다. |
| `src/lib/features.ts` 및 관련 화면 | 목표·활동·취향·추천·메모·취향 점수의 서버 계약은 확인됐다. 화면을 활성화한 뒤 빈 값, 부분 실패 및 점수 0과 null을 검증한다. |
| `src/app/library/page.tsx`의 `Notes` | 정적 검토상 목록 첫 페이지, 등록, 삭제를 구현했다. client에는 PATCH와 페이지 파라미터가 있으므로 활성화 시 수정 및 다음 페이지 조작을 연결한다. |
| `prototype/app/static/app.js:77` | ESLint 경고 1건. 현재 Next.js 화면과 별도인 프로토타입에서 사용하지 않는 표현식이 감지됐다. |

BE의 계약 위반이나 수정이 필요한 오류는 이번 검증에서 확인되지 않았다. FE 파일과 기능 플래그도 변경하지 않았다.

## 실행 결과 및 재현 방법

- BE `pytest` 전체 **401개 통과**. 임시 MySQL 통합 17개와 OpenAPI 계약 2개 포함. `poetry check --lock`, `pip check`, `git diff --check` 통과. Starlette TestClient 폐기 예정 경고 1건.
- FE Node 24 및 npm 12에서 `npm ci`, `npx tsc --noEmit`, `npm run lint`, `npm run build` 성공. 설치 시 ESLint 10에 대한 일부 플러그인의 peer 범위 경고, lint에서 프로토타입 경고 1건.
- [README의 MySQL 8.4 통합 테스트](../README.md#mysql-84-통합-테스트)와 같은 방식으로 빈 임시 DB를 시작한다. 기존 테스트 `tests/test_mysql_workflows.py`의 `MockCatalog`를 재사용해 실행용 ASGI 모듈에서 `app.dependency_overrides[get_yes24_client]`를 MockTransport client 의존성으로 지정한다. ASGI를 개발 서버와 다른 루프백 포트에 열고, FE 스냅샷을 그 주소로 `API_BASE_URL`을 설정한 상태에서 빌드·실행한다. 실제 YES24를 가리키지 않는지 확인한 뒤 Chrome에서 새 합성 계정으로 실행한다.
- 검색 실패 복구를 재현하려면 검색 첫 요청에만 503을, 응답 역전을 재현하려면 이전 검색어에 한해 응답을 지연시킨다. 세션 재시도는 POST를 임시 BE에 실제 전달해 201로 저장한 뒤 첫 응답만 브라우저에서 차단하고 “다시 보내기”를 누른다. 메타데이터 표시 문제는 저자가 null인 정상 책과 상세 조회가 503인 책을 각각 서재에 표시해 비교한다.

## 완료 판단

현재 활성 기능의 로컬 통합과 비활성 기능의 서버 계약 검증은 완료됐다. 비활성 기능 화면 연동, FE 표시 문제 수정 후 재확인, 실제 YES24 이용 권한과 계정 한도 확인, 배포 환경의 프록시·인증 검증이 남아 있다. 실제 외부 서비스와 해당 화면까지 포함하는 Issue #20 완료 조건은 아직 충족하지 않았다.

---

# FE PR #26 최종 재검증

## 기준 및 실제 실행

- BE `chore/integration` 기준 develop `f6d2567a57978afc79e71b20755ee83cf6ebbe51`. FE PR #26 원격 head 및 `feat/extensions-on` 모두 `d7a2b2c2a1b510ee2fbac07eb53ee286ba47b0f7`. 기존 FE 작업 트리는 수정하지 않고 Git 아카이브로 격리 스냅샷을 구성했다.
- 개발 Docker API와 DB는 실행 상태였고 기존 `readpalette-be_mysql_data`가 연결돼 있었다. Alembic current/head는 모두 `e31b6a492cf0`. `/health`, `/health/db`, `/openapi.json`은 모두 200이었다.
- Chrome → 프로덕션 빌드 Next.js 동일 출처 rewrite → BE FastAPI → 별도 Docker MySQL 8.4에서 검증했다. `API_BASE_URL`은 격리 BE 루프백 주소로 설정했다. 브라우저의 외부 네트워크는 차단했고 도서 외부 응답만 MockTransport로 합성했다. 목표 오류·메모 실패·세션 응답 유실은 브라우저의 네트워크 실패로 재현했다. 실제 YES24 호출은 0회다.
- BE **401개 통과**(MySQL 17개, OpenAPI 2개 포함), OpenAPI 2개 별도 재실행 통과. Poetry lock 및 pip check 통과. Starlette TestClient 경고 1건.
- FE `npm ci`, `npm run build`, `npx tsc --noEmit`, `npm run lint` 모두 종료 코드 0. 기존 프로토타입 `prototype/app/static/app.js:77`의 lint 경고 1건과 npm ESLint peer 범위 경고가 남아 있다.
- FE API client의 **32개** 경로·메서드가 BE OpenAPI와 일치했다. 성공 상태 코드, Bearer, 필수·nullable 필드, 공통 오류 형식을 대조했다. 기능 플래그 9개(review, tags, statistics, goals, activity, preferences, recommendations, notes, tasteScore)가 모두 true다.

## Chrome 시나리오 결과

| 기능 | 결과 | 실제 검증 범위 |
|---|---|---|
| 연간 목표 | 통과 | 목표 없음, 등록·변경, 새로고침·재로그인 후 유지, 계정 격리. 같은 계정·연도의 기존 localStorage 값 99를 넣어도 서버 미설정 상태를 사용했다. 목표 GET 실패 시 저장 버튼이 나타나지 않았고 재시도 후 복구했다. 완독 4권·목표 1권에서 서버 계산값 400%가 표시됐다. |
| 활동 | 통과 | 공백 계정의 오늘 기록 없음과 최근 7일, KST `as_of`, 기록 후 오늘 8쪽·현재 1일 표시. 과거 합성 기록으로 최장 3일 표시를 확인했다. 첫 응답 유실 후 같은 세션 UUID를 재전송해 페이지를 한 번만 집계했다. |
| 취향 분석 | 통과 | 완독 0권, 평가 3권 미만·정확히 3권, 장르·태그와 비율·점수 분리, 미평가 그룹의 ‘평가 없음’, UNKNOWN이 대표 분야에서 제외됨을 확인했다. 모든 분야가 UNKNOWN이면 완독 권수만 요약했고 부분 실패 안내가 표시됐다. |
| 추천 | 일부 실패 | POPULAR에서 PREFERENCE로 전환, 후보의 점수와 복수 이유, null 점수 숨김, 부분 실패 안내, 실제 BE 503에서 오류·재시도 및 FE 대체 호출 없음, 도서 등록과 새로고침 후 제외는 통과. 무점수 후보의 추천 출처 안내가 틀렸고 등록 직후 같은 화면의 목록은 갱신되지 않았다. |
| 메모 | 일부 실패 | 쪽수 포함·생략, 본문·쪽수만 수정, 쪽수 제거(null), 변경 필드만 PATCH, 무변경·취소 시 요청 없음, 삭제 확인·취소·삭제, 10개 초과 페이징, 마지막 페이지 삭제 후 이전 이동, 생성 후 첫 페이지 복귀, 수정·삭제 실패 후 재시도, 도서 선택 시 편집 상태 초기화, 타 사용자 404, 서재 삭제 후 404 확인. 전체 쪽수 초과는 FE 안내, 0·음수·소수는 HTML 입력 제약, 빈 값은 null로 처리됐다. 연속 등록 이벤트에서 POST 두 건과 실제 중복 행이 생성됐다. |
| 저자·독서 형태 | 통과 및 일부 미실행 | 정상 저자, null, 공백 저자(Mock 원본에서 BE가 null로 정규화), `book=null`/`UNAVAILABLE`을 확인했다. PAPER/EBOOK/AUDIOBOOK/null 저장·표시와 UNKNOWN 입력 422를 확인했다. 예기치 않은 독서 형태가 성공 응답에 섞인 경우는 정상 BE로 재현할 수 없어 **브라우저 미실행**이며, `formatLabel`의 ‘미지정’ 분기는 정적으로만 확인했다. |
| 기존 기능 | 통과 | 가입·중복 409·인증 만료·로그아웃, 검색·상세·BOOK/EBOOK 통합·페이지네이션·지연 응답·네트워크 오류 후 재시도, 서재 등록·중복 차단, 상태·형태·진행률, 세션 재시도, 별점·감상, 태그 생성·연결 교체·필터·삭제, 월별·연간 통계, 서재 삭제·사용자 격리. |

## FE 병합 차단 사항

1. **`src/app/picks/page.tsx`의 `strategyText`가 점수 null을 베스트셀러 후보로 해석한다.** 평가된 장르에 맞는 후보와 분류 불명 후보를 검색에서 충분히 반환하도록 구성해 재현했다. 실제 `PREFERENCE` 목록 10권의 `reasons`에 ‘국내도서 베스트셀러’가 한 건도 없었지만, 무점수 후보가 포함되자 “모자란 자리는 베스트셀러로 채웠어요”가 표시됐다. 베스트셀러 근거가 확인될 때만 보완 문구를 쓰거나, 출처를 특정하지 않는 공통 안내를 사용한다. BE의 score 및 reasons 계약은 그대로 유지한다.
2. **`src/app/library/page.tsx`의 `Notes.run`이 같은 렌더의 연속 등록 이벤트를 차단하지 못한다.** 메모를 입력하고 같은 이벤트 루프에서 버튼의 `click()`을 두 번 전달하면 POST가 두 번 보내지고 임시 DB에 동일 메모가 두 개 저장된다. 기대값은 한 번의 저장이다. React 상태가 반영되기 전에 동기적으로 잠기는 ref를 사용하고, 요청 완료 후 해제한다. 일반 POST가 별개 메모를 만드는 BE 계약은 유지한다.

## FE 후속 개선

- `src/app/picks/page.tsx`의 `PickRow.add`는 등록 성공을 표시하지만 목록을 다시 가져오지 않는다. 즉시 결과에서 제외하거나 추천을 다시 조회하도록 상위 재조회 함수를 연결한다. 새로고침 후 서버 결과에서 해당 도서가 빠지는 것은 확인했다.
- `src/app/taste/page.tsx`의 “3권을 넘으면” 문구는 정확히 3권부터 점수를 표시하는 동작에 맞춰 “3권 이상이면”으로 정정한다.
- FE lint의 기존 프로토타입 경고와 npm peer 범위 경고는 별도로 관리한다.

## 판정 및 재현 조건

FE PR #26 병합은 권장하지 않는다. 위 두 차단 사항이 수정된 새 head에서 추천 응답의 출처 문구와 메모 연속 등록을 다시 확인한 뒤 BE Issue #20 종료 여부를 판단한다. BE 오류나 계약 위반은 발견되지 않아 BE 소스와 DB 스키마는 수정하지 않았다. FE 코드와 원격 PR 상태도 변경하지 않았다.

재실행은 위의 임시 MySQL·MockTransport·동일 출처 프록시 절차를 따른다. 추천 문구는 검색에서 10권 이상을 공급하고 일부 후보의 `goodsSortNm`을 비우며, 모든 후보의 추천 이유에 베스트셀러 근거가 없는지 확인한 뒤 비교한다. 메모는 Chrome Playwright에서 등록 버튼에 `evaluate(el => { el.click(); el.click(); })`를 실행한 뒤 POST 횟수와 GET 목록을 확인한다. 예기치 않은 독서 형태 성공 응답의 방어 UI는 격리된 FE 테스트에서 계약 외 값의 별도 fixture가 필요하다. Issue #3 YES24 이용 권한과 #21 배포 환경 검증은 별도로 유지한다.
