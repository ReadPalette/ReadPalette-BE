import httpx
import pytest

from fastapi.testclient import TestClient

from app.clients.yes24 import (
    Yes24Client,
    get_yes24_client,
)
from app.main import app


ITEM_ID = 12345

DETAIL_URL = (
    f"/api/v1/books/{ITEM_ID}"
)


@pytest.fixture
def make_client():
    def factory(handler):

        async def override_client():
            async with httpx.AsyncClient(
                base_url="https://apis.yes24.com/v1/",
                headers={
                    "X-Api-Key": "test-api-key"
                },
                transport=httpx.MockTransport(
                    handler
                ),
            ) as client:
                yield Yes24Client(client)

        app.dependency_overrides[
            get_yes24_client
        ] = override_client

        return TestClient(app)

    yield factory

    app.dependency_overrides.clear()


def make_detail_response():
    return {
        "success": True,
        "message": "success",
        "errorCode": None,
        "data": {
            "items": [
                {
                    "itemId": ITEM_ID,
                    "isbn13": "9788954442688",
                    "title": "테스트 도서",
                    "subTitle": "테스트 부제목",
                    "author": "테스트 저자",
                    "publisher": "테스트 출판사",
                    "publishDate": "20240607",
                    "goodsSortNm": (
                        "국내도서-소설/시/희곡"
                    ),
                    "pages": 300,
                    "starScore": 9.5,
                    "cover": (
                        "https://image.yes24.com/"
                        "goods/12345/L"
                    ),
                    "link": (
                        "https://www.yes24.com/"
                        "product/goods/12345"
                    ),
                    "contentDetail": {
                        "bookIntroduction": (
                            "테스트 도서 소개"
                        ),
                        "tableOfContents": (
                            "1장\n2장\n3장"
                        ),
                    },
                    "ebookId": 54321,
                }
            ],
            "currentPage": 1,
            "pageSize": 1,
            "totalCount": 1,
        },
    }


def test_book_detail_success(make_client):

    def handler(request):
        assert request.url.path == (
            "/v1/goods/itemDetail"
        )

        assert request.url.params[
            "searchType"
        ] == "ItemId"

        assert request.url.params[
            "query"
        ] == str(ITEM_ID)

        assert request.url.params[
            "detail"
        ] == "Y"

        return httpx.Response(
            200,
            json=make_detail_response(),
        )

    with make_client(handler) as client:
        response = client.get(DETAIL_URL)

    assert response.status_code == 200

    data = response.json()

    assert data["yes24_item_id"] == ITEM_ID
    assert data["title"] == "테스트 도서"
    assert data["subtitle"] == "테스트 부제목"
    assert data["total_pages"] == 300
    assert data["external_rating"] == 9.5

    assert data["description"] == (
        "테스트 도서 소개"
    )

    assert data["table_of_contents"] == (
        "1장\n2장\n3장"
    )

    assert data["ebook_id"] == 54321
    assert data["source"] == "YES24"


def test_book_detail_not_found(make_client):

    def handler(request):
        return httpx.Response(
            404,
            json={
                "success": False,
                "errorCode": "GOODS_001",
                "message": "상품 정보가 없습니다.",
                "data": None,
            },
        )

    with make_client(handler) as client:
        response = client.get(DETAIL_URL)

    assert response.status_code == 404

    assert response.json()["error"]["code"] == (
        "NOT_FOUND"
    )


def test_book_detail_empty_items(make_client):

    def handler(request):
        payload = make_detail_response()

        payload["data"]["items"] = []
        payload["data"]["totalCount"] = 0

        return httpx.Response(
            200,
            json=payload,
        )

    with make_client(handler) as client:
        response = client.get(DETAIL_URL)

    assert response.status_code == 404


def test_book_detail_missing_fields(make_client):

    def handler(request):
        payload = make_detail_response()

        item = payload["data"]["items"][0]

        item["subTitle"] = ""
        item["pages"] = 0
        item["starScore"] = None
        item["contentDetail"] = None
        item["ebookId"] = None

        return httpx.Response(
            200,
            json=payload,
        )

    with make_client(handler) as client:
        response = client.get(DETAIL_URL)

    assert response.status_code == 200

    data = response.json()

    assert data["subtitle"] is None
    assert data["total_pages"] is None
    assert data["external_rating"] is None
    assert data["description"] is None
    assert data["table_of_contents"] is None
    assert data["ebook_id"] is None


def test_book_detail_wrong_item_id(make_client):

    def handler(request):
        payload = make_detail_response()

        payload["data"]["items"][0][
            "itemId"
        ] = 99999

        return httpx.Response(
            200,
            json=payload,
        )

    with make_client(handler) as client:
        response = client.get(DETAIL_URL)

    assert response.status_code == 502

    assert response.json()["error"]["code"] == (
        "UPSTREAM_ERROR"
    )


@pytest.mark.parametrize(
    "item_id",
    [
        "0",
        "-1",
        "invalid",
        "9007199254740992",
    ],
)
def test_book_detail_invalid_id(
    make_client,
    item_id,
):

    def handler(request):
        pytest.fail(
            "잘못된 ID로 외부 API가 호출됨"
        )

    with make_client(handler) as client:
        response = client.get(
            f"/api/v1/books/{item_id}"
        )

    assert response.status_code == 422


def test_book_detail_timeout(make_client):

    def handler(request):
        raise httpx.ReadTimeout(
            "timeout",
            request=request,
        )

    with make_client(handler) as client:
        response = client.get(DETAIL_URL)

    assert response.status_code == 503

    assert response.json()["error"]["code"] == (
        "UPSTREAM_UNAVAILABLE"
    )


def test_book_detail_invalid_data(make_client):

    def handler(request):
        payload = make_detail_response()

        payload["data"]["items"] = None

        return httpx.Response(
            200,
            json=payload,
        )

    with make_client(handler) as client:
        response = client.get(DETAIL_URL)

    assert response.status_code == 502