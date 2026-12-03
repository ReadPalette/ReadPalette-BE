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

### 실시간 조회 및 임시 캐싱 (캐시 허용 범위 확인 전 적용 보류)

- 도서명, 저자, 출판사
- 표지 이미지
- 전체 페이지 수
- 책 소개 및 목차
- YES24 평점 및 카테고리

### 이용 정책 준수

- 이용약관 제6조의 허용 범위 밖 저장·가공·배포 금지. 식별자 장기 보관 및 캐시 허용 범위는 공식 문의로 확인 필요.
- 공식 기본 호출 한도는 일 5,000회(FAQ 기준 계정 단위, KST 자정 초기화). 초당 버스트 제한의 정확한 수치는 계정 정책 확인.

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
