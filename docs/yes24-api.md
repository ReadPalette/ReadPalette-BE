# YES24 Open API 연동 검증

## 1. 개요

- 검증 일자: 2026-12-03
- Base URL: `https://apis.yes24.com/v1`
- 인증 방식: `X-Api-Key` 요청 헤더
- 응답 형식: JSON
- HTTP Client: httpx
- API Key 관리: `.env` 환경변수

## 2. API 검증 결과

| API | Method | Endpoint | 검증 결과 |
|---|---|---|---|
| 도서 검색 | GET | /goods/itemList | HTTP 200 |
| 도서 상세 | GET | /goods/itemDetail | HTTP 200 |
| 카테고리 목록 | GET | /category/list | HTTP 200 |
| 베스트셀러 | GET | /category/bestseller | 미검증 |
| 신상품 | GET | /category/newproduct | 미검증 |

## 3. 공통 응답 구조

- success: 요청 성공 여부
- message: 응답 메시지
- data: 실제 응답 데이터
- errorCode: 오류 코드

## 4. 도서 검색 API

### 요청 파라미터

| Parameter | Value |
|---|---|
| query | 검색어 |
| category | BOOK, EBOOK (개별 요청) |
| page | 페이지 번호 |
| pageSize | 페이지당 조회 개수 |
| detail | N |

### 주요 응답 필드

- items: 검색 결과 목록
- totalCount: 전체 검색 결과 수
- itemId: YES24 상품 번호
- title: 도서명
- author: 저자
- isbn13: ISBN13

### 검증 결과

- 검색어: 삼체
- 전체 검색 결과: 28개
- 요청한 검색 결과 5개 정상 반환

## 5. 도서 상세 API

### 요청 파라미터

| Parameter | Value |
|---|---|
| searchType | ItemId |
| query | YES24 상품 번호 |
| detail | Y |

### 주요 응답 필드

| Field | Description |
|---|---|
| itemId | 상품 번호 |
| title | 도서명 |
| subTitle | 부제목 |
| author | 저자 |
| publisher | 출판사 |
| isbn13 | ISBN13 |
| goodsType | 상품 유형 |
| goodsSortNm | 상품 분류 |
| publishDate | 출간일 |
| pages | 전체 페이지 수 |
| starScore | YES24 평점 |
| cover | 표지 이미지 URL |
| link | YES24 상품 페이지 URL |
| contentDetail | 책 소개 및 목차 |
| ebookId | 전자책 상품 번호 |

### 검증 결과

- 상세 정보 및 전체 페이지 수 정상 반환
- 상품 대분류 정보 확인
- 일부 필드에 null 값 존재
- 세부 장르 및 상품별 카테고리 ID 미제공
- 세트 상품과 개별 도서가 서로 다른 상품 번호를 가짐

## 6. 카테고리 API

### 주요 응답 필드

- categoryId: 카테고리 식별자
- categoryName: 카테고리명
- categoryFullPath: 전체 카테고리 경로
- categoryUrl: 카테고리 URL

### 응답 특성

- 계층형 카테고리 구조
- 카테고리 ID는 문자열로 처리
- 카테고리 목록과 개별 상품의 세부 분류를 직접 연결하기 어려움

## 7. 데이터 관리 정책

### 영구 저장 설계안

- YES24 상품 ID 및 ISBN13 (장기 보관 허용 범위 확인 전까지 조건부)
- 사용자 계정
- 독서 상태 및 읽은 페이지
- 독서 시작일 및 완독일
- 사용자 별점 및 감상평
- 사용자 직접 등록 태그

### 실시간 조회 및 임시 캐싱

일시적 캐싱은 공식 약관에서 허용한다. 이번 변경에서는 외부 메타데이터 캐싱을 구현하지 않았다. [YES24 이용약관 제6조](https://developers.yes24.com/support/terms) · [운영 보안 정책](production-security.md)

- 도서명, 저자, 출판사
- 표지 이미지
- 전체 페이지 수
- 책 소개 및 목차
- YES24 평점 및 카테고리

### 이용 정책 준수

- 이용약관 제6조의 허용 범위 밖 저장·가공·배포 금지. 상품 식별자의 장기 보관 범위는 별도 확인한다.
- ReadPalette에 발급된 기본키의 공식 한도는 키당 일 20,000회와 초당 10회다. 일일 한도는 자정에 초기화되며 초과 응답은 HTTP 429다. 서비스의 운영 초기값은 KST 일 18,000회, rolling 1초 8회, rolling 60초 480회, 동시 4개다. [YES24 공식 호출 한도](https://developers.yes24.com/docs#rate-limit)

- API Key 외부 노출 금지
- YES24 상품 정보의 영구적인 자체 DB 구축 금지
- 도서 정보 출처 표기
- YES24 상품 상세 페이지 연결
- 상품 정보 재배포 및 재판매 금지

## 8. 구현 방향

- YES24 상품 ID를 외부 도서 식별자로 활용
- FastAPI를 통한 외부 API 호출
- 사용자 독서 기록과 외부 도서 정보 분리
- 카테고리 기반 대분류 취향 분석
- 사용자 태그 기반 세부 취향 분석
- 전체 페이지 수가 없거나 유효하지 않은 경우 진행률 계산 예외 처리
- API 호출 제한 및 오류 응답 처리

## 9. 참고 문서

- https://developers.yes24.com/docs
- https://developers.yes24.com/docs/catalog
- https://developers.yes24.com/support/faq
- https://developers.yes24.com/docs/error-codes
- https://developers.yes24.com/support/terms

## 10. 통합 검색 실제 검증 (#41)

| 검색어 | HTTP | 전체 결과 | 전체 페이지 |
|---|---|---|---|
| 삼체 | 200 | 39 | 4 |
| 해리포터 | 200 | 614 | 62 |
| 클린 코드 | 200 | 71 | 8 |

- page_size=10 기준
- 종이책 및 전자책 검색 결과 반환 확인
- ebook/eBook 카테고리 대소문자 혼용 확인
- 추가 페이지네이션 및 전자책 상세 테스트 완료 사용자 보고
- 검색 결과를 영구 저장하거나 캐싱하지 않음
- 전체 검색어에 대한 상품 ID 중복 부재는 미확인

## 11. 카테고리 계층 탐색 확인 범위 (#56)

이번 검토는 공개 개발자 문서, 공개 서점 분류 화면 및 위 기존 검증 기록에 한정했다. 인증이 필요한 Open API에는 요청하지 않았다.

| 확인 대상 | 확인 결과 |
|---|---|
| 카테고리 응답 | `/category/list`는 공통 응답의 `data.data`에 배열을 반환한다. 각 행은 문자열 `categoryId`, `categoryName`, `categoryFullPath`, `categoryUrl`을 포함한다. 공식 예시는 국내도서 `001`이며 앞자리 0을 보존한다. 기존 저장소 자료에는 실제 HTTP 200 결과가 기록돼 있으나 전체 행 목록은 포함되지 않는다. |
| 분류 깊이 | FAQ에 따르면 목록 API는 일부 상위 단계까지 제공한다. 상품의 `goodsSortNm`은 다른 분류 체계이고, 상품 응답에는 해당 값을 전시 분류 ID에 연결할 정보가 없다. |
| eBook 루트 | 공개 서점에 eBook 분류가 있으며 기존 검색 검증에서 BOOK/EBOOK 결과 및 eBook 계열 표기가 확인됐다. 이는 검색 상품 분류의 증거다. `category/list`에서의 eBook 루트 문자열, 반환 깊이 및 ID 목록은 미확인이다. |
| 베스트셀러 | 문서는 호출당 문자열 `categoryId` 하나와 `page`, `pageSize`를 명시하고 국내도서 `001`로 예시를 든다. `BEST_001`은 결과 없음이다. 전자책 ID 및 구체적인 하위 분류별 실제 지원은 현재 자료로 확인할 수 없다. |
| 키워드 검색 | `category`는 BOOK/EBOOK 등 상품 유형을 선택한다. 숫자 전시 분류 코드는 사용할 수 없다고 명시돼 있다. 장르와 키워드를 결합하는 전시 분류 필터는 적용 근거가 없다. |
| 호출량 | 확인된 기본키의 공통 한도는 키당 일 20,000회 및 초당 10회다. 카테고리·베스트셀러 전용 별도 상한과 실제 트래픽 응답은 이번 작업에서 검증하지 않았다. [공식 호출 한도](https://developers.yes24.com/docs#rate-limit) |

공식 문서: [분류 목록](https://developers.yes24.com/api-doc/category-list), [종합 베스트셀러](https://developers.yes24.com/api-doc/category-bestseller), [상품 검색](https://developers.yes24.com/api-doc/goods-item-list), [FAQ](https://developers.yes24.com/support/faq).

### 장르별 근거

| 검토 대상 | 공개 서점에서 확인된 범위 | Open API 개별 지원 |
|---|---|---|
| 소설·문학, 한국소설, 시·희곡, 에세이 | 공개 소설/시/희곡 분야와 한국소설·시/희곡 표기, 에세이 분야 확인 | 국내도서 루트 외 개별 행과 베스트셀러 조회 미확인 |
| 외국소설 | 뭉뚱그린 단일 이름을 검증하지 못했다. 공개 장르 메뉴에는 스페인/중남미소설처럼 권역별 이름이 보인다. 외국어 상품 유형과 번역소설 분류의 의미도 구분해야 한다. | 미확인 |
| 추리·미스터리 | 국내도서 → 소설/시/희곡 → 장르소설 → 추리/미스터리 공개 경로 및 공개 베스트셀러 화면 확인 | Open API 조회 미확인 |
| 로맨스, 로맨스판타지 | 공개 eBook 로맨스 아래 `로맨틱판타지`를 확인했다. 이름이 다른 요청 개념과 자동으로 대응시키지 않는다. | 미확인 |
| 판타지, 현대판타지, 무협 | 공개 eBook 판타지/무협 및 판타지 진입점 확인. 현대판타지와 독립 무협 하위 노드는 확보한 문서·자료에서 미확인이다. | 미확인 |
| BL | 공개 eBook BL → 소설 → 국내 경로 확인 | 미확인 |
| SF | 공개 문학·장르 화면에서 SF 관련 상품 표기를 확인했다. 이 증거로 독립 탐색 노드를 만들 수 없다. | 미확인 |

공개 서점 근거: [소설/시/희곡](https://m.yes24.com/category/display/001001046), [공식 분야 자료](https://image.yes24.com/images/00_Event/2024/0125ADGuide/YES24_AD_Proposal_202403.pdf#page=4), [국내 장르소설](https://www.yes24.com/Product/Category/Display/001001046011), [추리/미스터리](https://m.yes24.com/category/display/001001046011001), [전자책 로맨틱판타지](https://m.yes24.com/category/display/017001046025), [전자책 판타지](https://www.yes24.com/product/category/display/017001049012), [전자책 BL 소설](https://m.yes24.com/Category/Display/017001064001001). 링크의 전시 번호는 API용 매핑으로 채택하지 않는다.
