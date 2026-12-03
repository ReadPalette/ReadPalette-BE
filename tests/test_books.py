import httpx
import pytest

from fastapi.testclient import TestClient

from app.clients.yes24 import (
    Yes24Client,
    get_yes24_client,
)
from app.main import app


SEARCH_URL = "/api/v1/books/search"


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


def make_success_response():
    return {
        "success": True,
        "message": "success",
        "errorCode": None,
        "data": {
            "items": [
                {
                    "itemId": 12345,
                    "isbn13": "9788954442688",
                    "title": "테스트 도서",
                    "author": "테스트 작가",
                    "publisher": "테스트 출판사",
                    "publishDate": "20240607",
                    "goodsSortNm": "국내도서-소설/시/희곡",
                    "cover": (
                        "https://image.yes24.com/"
                        "goods/12345/L"
                    ),
                    "link": (
                        "https://www.yes24.com/"
                        "product/goods/12345"
                    ),
                }
            ],
            "currentPage": 1,
            "pageSize": 5,
            "totalCount": 28,
        },
    }


def test_search_books_success(make_client):

    def handler(request):
        assert request.url.path == (
            "/v1/goods/itemList"
        )

        assert request.headers[
            "X-Api-Key"
        ] == "test-api-key"

        assert request.url.params["query"] == "삼체"
        assert request.url.params["category"] == "BOOK"
        assert request.url.params["page"] == "1"
        assert request.url.params["pageSize"] == "5"
        assert request.url.params["detail"] == "N"

        return httpx.Response(
            200,
            json=make_success_response(),
        )

    with make_client(handler) as client:
        response = client.get(
            SEARCH_URL,
            params={
                "q": "  삼체  ",
                "page": 1,
                "page_size": 5,
            },
        )

    assert response.status_code == 200

    data = response.json()

    assert data["total_count"] == 28
    assert data["total_pages"] == 6
    assert data["page"] == 1
    assert data["page_size"] == 5

    book = data["items"][0]

    assert book["yes24_item_id"] == 12345
    assert book["source"] == "YES24"
    assert book["published_date"] == "2024-06-07"

    assert "itemId" not in book
    assert "shopPrice" not in book


def test_search_books_empty(make_client):

    def handler(request):
        return httpx.Response(
            404,
            json={
                "success": False,
                "errorCode": "SEARCH_001",
                "message": "검색 결과가 없습니다.",
                "data": None,
            },
        )

    with make_client(handler) as client:
        response = client.get(
            SEARCH_URL,
            params={"q": "없는도서"},
        )

    assert response.status_code == 200

    assert response.json() == {
        "items": [],
        "page": 1,
        "page_size": 20,
        "total_count": 0,
        "total_pages": 0,
    }


@pytest.mark.parametrize(
    "params",
    [
        {},
        {"q": "   "},
        {"q": "a" * 101},
        {"q": "삼체", "page": 0},
        {"q": "삼체", "page_size": 51},
    ],
)
def test_search_invalid_parameters(
    make_client,
    params,
):

    def handler(request):
        pytest.fail(
            "잘못된 입력으로 외부 API가 호출됨"
        )

    with make_client(handler) as client:
        response = client.get(
            SEARCH_URL,
            params=params,
        )

    assert response.status_code == 422

    assert response.json()["error"]["code"] == (
        "VALIDATION_ERROR"
    )


def test_search_rate_limit(make_client):

    def handler(request):
        return httpx.Response(
            429,
            headers={
                "Retry-After": "30"
            },
            json={
                "success": False,
                "errorCode": "RATE_001",
                "data": None,
            },
        )

    with make_client(handler) as client:
        response = client.get(
            SEARCH_URL,
            params={"q": "삼체"},
        )

    assert response.status_code == 503

    assert response.headers["Retry-After"] == "30"

    assert response.json()["error"]["code"] == (
        "UPSTREAM_UNAVAILABLE"
    )


def test_search_timeout(make_client):

    def handler(request):
        raise httpx.ReadTimeout(
            "timeout",
            request=request,
        )

    with make_client(handler) as client:
        response = client.get(
            SEARCH_URL,
            params={"q": "삼체"},
        )

    assert response.status_code == 503

    assert response.json()["error"]["code"] == (
        "UPSTREAM_UNAVAILABLE"
    )


def test_search_invalid_api_key(make_client):

    def handler(request):
        return httpx.Response(
            401,
            json={
                "success": False,
                "errorCode": "AUTH_002",
                "data": None,
            },
        )

    with make_client(handler) as client:
        response = client.get(
            SEARCH_URL,
            params={"q": "삼체"},
        )

    assert response.status_code == 502

    assert response.json()["error"]["code"] == (
        "UPSTREAM_ERROR"
    )


def test_search_invalid_json(make_client):

    def handler(request):
        return httpx.Response(
            200,
            text="invalid json",
        )

    with make_client(handler) as client:
        response = client.get(
            SEARCH_URL,
            params={"q": "삼체"},
        )

    assert response.status_code == 502


def test_search_invalid_data(make_client):

    def handler(request):
        payload = make_success_response()

        payload["data"]["items"] = None

        return httpx.Response(
            200,
            json=payload,
        )

    with make_client(handler) as client:
        response = client.get(
            SEARCH_URL,
            params={"q": "삼체"},
        )

    assert response.status_code == 502


def test_search_optional_fields(make_client):

    def handler(request):
        payload = make_success_response()

        item = payload["data"]["items"][0]

        item["publishDate"] = "invalid-date"
        item["isbn13"] = ""
        item["author"] = None
        item["publisher"] = ""
        item["cover"] = None
        item["link"] = None

        return httpx.Response(
            200,
            json=payload,
        )

    with make_client(handler) as client:
        response = client.get(
            SEARCH_URL,
            params={
                "q": "삼체",
                "page_size": 5,
            },
        )

    assert response.status_code == 200

    book = response.json()["items"][0]

    assert book["published_date"] is None
    assert book["isbn13"] is None
    assert book["author"] is None
    assert book["publisher"] is None
    assert book["cover_url"] is None

    assert book["product_url"] == (
        "https://www.yes24.com/product/goods/12345"
    )