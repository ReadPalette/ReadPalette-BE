import httpx
import pytest

from fastapi.testclient import TestClient

from app.clients.yes24 import (
    Yes24Client,
    get_yes24_client,
)
from app.main import app


CATEGORIES_URL = "/api/v1/books/categories"

BESTSELLERS_URL = "/api/v1/books/bestsellers"

UPSTREAM_CATEGORIES = "/v1/category/list"

UPSTREAM_BESTSELLERS = "/v1/category/bestseller"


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


def make_category_response():
    return {
        "success": True,
        "message": "success",
        "errorCode": None,
        "data": {
            "data": [
                {
                    "categoryId": "001",
                    "categoryName": "국내도서",
                    "categoryFullPath": "국내도서",
                    "categoryUrl": (
                        "https://www.yes24.com/"
                        "Product/Category/Display/001"
                    ),
                },
                {
                    "categoryId": "001001001",
                    "categoryName": "가정 살림",
                    "categoryFullPath": (
                        "국내도서>가정 살림"
                    ),
                    "categoryUrl": (
                        "https://www.yes24.com/"
                        "Product/Category/Display/001001001"
                    ),
                },
                {
                    "categoryId": "002",
                    "categoryName": "외국도서",
                    "categoryFullPath": "외국도서",
                    "categoryUrl": (
                        "https://www.yes24.com/"
                        "Product/Category/Display/002"
                    ),
                },
            ],
        },
    }


def make_book(item_id: int, title: str):
    return {
        "itemId": item_id,
        "title": title,
        "author": "테스트 저자",
        "publisher": "테스트 출판사",
        "publishDate": "20240607",
        "goodsSortNm": "국내도서",
        "link": (
            "https://www.yes24.com/product/goods/"
            f"{item_id}"
        ),
    }


def make_bestseller_response():
    return {
        "success": True,
        "message": "success",
        "errorCode": None,
        "data": {
            "items": [
                make_book(12345, "테스트 도서 1"),
                make_book(54321, "테스트 도서 2"),
            ],
            "currentPage": 1,
            "pageSize": 5,
            "totalCount": 28,
        },
    }


def test_categories_success(make_client):

    def handler(request):
        assert request.url.path == UPSTREAM_CATEGORIES

        return httpx.Response(
            200,
            json=make_category_response(),
        )

    with make_client(handler) as client:
        response = client.get(CATEGORIES_URL)

    assert response.status_code == 200

    items = response.json()["items"]

    assert len(items) == 2

    assert items[0]["category_id"] == "001"

    assert items[1]["category_id"] == "001001001"

    assert items[1]["category_full_path"] == (
        "국내도서>가정 살림"
    )

    assert all(
        item["category_id"] != "002"
        for item in items
    )


def test_categories_invalid_data(make_client):

    def handler(request):
        payload = make_category_response()

        payload["data"]["data"] = None

        return httpx.Response(
            200,
            json=payload,
        )

    with make_client(handler) as client:
        response = client.get(CATEGORIES_URL)

    assert response.status_code == 502

    assert response.json()["error"]["code"] == (
        "UPSTREAM_ERROR"
    )


def test_categories_upstream_not_found(make_client):

    def handler(request):
        return httpx.Response(
            404,
            json={
                "success": False,
                "errorCode": "CATEGORY_001",
                "data": None,
            },
        )

    with make_client(handler) as client:
        response = client.get(CATEGORIES_URL)

    assert response.status_code == 502


def test_bestsellers_success(make_client):

    calls = []

    def handler(request):
        calls.append(request.url.path)

        if request.url.path == UPSTREAM_CATEGORIES:
            return httpx.Response(
                200,
                json=make_category_response(),
            )

        assert request.url.path == (
            UPSTREAM_BESTSELLERS
        )

        assert request.url.params[
            "categoryId"
        ] == "001"

        assert request.url.params["sex"] == "A"

        assert request.url.params["age"] == "255"

        assert request.url.params["page"] == "1"

        assert request.url.params[
            "pageSize"
        ] == "5"

        assert request.url.params["detail"] == "N"

        return httpx.Response(
            200,
            json=make_bestseller_response(),
        )

    with make_client(handler) as client:
        response = client.get(
            BESTSELLERS_URL,
            params={
                "category_id": "001",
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

    assert data["items"][0]["yes24_item_id"] == 12345

    assert data["items"][1]["yes24_item_id"] == 54321

    assert data["items"][0]["source"] == "YES24"

    assert calls == [
        UPSTREAM_CATEGORIES,
        UPSTREAM_BESTSELLERS,
    ]


@pytest.mark.parametrize(
    "category_id",
    ["999999999", "002"],
)
def test_bestsellers_unknown_category(
    make_client,
    category_id,
):

    def handler(request):
        assert request.url.path == UPSTREAM_CATEGORIES

        return httpx.Response(
            200,
            json=make_category_response(),
        )

    with make_client(handler) as client:
        response = client.get(
            BESTSELLERS_URL,
            params={
                "category_id": category_id,
            },
        )

    assert response.status_code == 404

    assert response.json()["error"]["code"] == (
        "NOT_FOUND"
    )


def test_bestsellers_empty(make_client):

    def handler(request):
        if request.url.path == UPSTREAM_CATEGORIES:
            return httpx.Response(
                200,
                json=make_category_response(),
            )

        return httpx.Response(
            404,
            json={
                "success": False,
                "errorCode": "BEST_001",
                "data": None,
            },
        )

    with make_client(handler) as client:
        response = client.get(BESTSELLERS_URL)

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
        {"category_id": "abc"},
        {"category_id": ""},
        {"page": 0},
        {"page_size": 51},
    ],
)
def test_bestsellers_invalid_input(
    make_client,
    params,
):

    def handler(request):
        pytest.fail(
            "잘못된 입력으로 외부 API가 호출됨"
        )

    with make_client(handler) as client:
        response = client.get(
            BESTSELLERS_URL,
            params=params,
        )

    assert response.status_code == 422

    assert response.json()["error"]["code"] == (
        "VALIDATION_ERROR"
    )


def test_bestsellers_timeout(make_client):

    def handler(request):
        if request.url.path == UPSTREAM_CATEGORIES:
            return httpx.Response(
                200,
                json=make_category_response(),
            )

        raise httpx.ReadTimeout(
            "timeout",
            request=request,
        )

    with make_client(handler) as client:
        response = client.get(BESTSELLERS_URL)

    assert response.status_code == 503

    assert response.json()["error"]["code"] == (
        "UPSTREAM_UNAVAILABLE"
    )


def test_bestsellers_rate_limit(make_client):

    def handler(request):
        if request.url.path == UPSTREAM_CATEGORIES:
            return httpx.Response(
                200,
                json=make_category_response(),
            )

        return httpx.Response(
            429,
            headers={
                "Retry-After": "30",
            },
            json={
                "success": False,
                "errorCode": "RATE_001",
                "data": None,
            },
        )

    with make_client(handler) as client:
        response = client.get(BESTSELLERS_URL)

    assert response.status_code == 503

    assert response.headers["Retry-After"] == "30"


def test_bestsellers_invalid_data(make_client):

    def handler(request):
        if request.url.path == UPSTREAM_CATEGORIES:
            return httpx.Response(
                200,
                json=make_category_response(),
            )

        payload = make_bestseller_response()

        payload["data"]["items"] = None

        return httpx.Response(
            200,
            json=payload,
        )

    with make_client(handler) as client:
        response = client.get(BESTSELLERS_URL)

    assert response.status_code == 502

    assert response.json()["error"]["code"] == (
        "UPSTREAM_ERROR"
    )

@pytest.mark.parametrize("ebook_root", ["eBook", "전자책"])
def test_existing_category_contract_preserves_paths_and_domestic_bestseller_scope(make_client, ebook_root):
    payload = make_category_response()
    rows = payload["data"]["data"]
    child = {
        "categoryId": "000000041",
        "categoryName": "같은 이름",
        "categoryFullPath": "국내도서>합성 대분류>합성 중분류>같은 이름",
        "categoryUrl": "https://www.yes24.com/Product/Category/Display/000000041",
    }
    sibling = {
        **child,
        "categoryId": "000000042",
        "categoryFullPath": "국내도서>다른 합성 대분류>같은 이름",
    }
    ebook = {
        **child,
        "categoryId": "000000043",
        "categoryFullPath": f"{ebook_root}>합성 대분류>합성 중분류>같은 이름",
    }
    rows.extend([child, sibling, child.copy(), ebook])
    calls = []

    def handler(request):
        calls.append((request.url.path, request.url.params.get("categoryId")))
        if request.url.path == UPSTREAM_CATEGORIES:
            return httpx.Response(200, json=payload)
        assert request.url.path == UPSTREAM_BESTSELLERS
        return httpx.Response(200, json=make_bestseller_response())

    with make_client(handler) as client:
        categories = client.get(CATEGORIES_URL)
        assert categories.status_code == 200
        items = categories.json()["items"]
        assert [item["category_id"] for item in items] == ["001", "001001001", "000000041", "000000042"]
        assert [item["category_full_path"] for item in items[-2:]] == [
            child["categoryFullPath"], sibling["categoryFullPath"],
        ]
        assert set(items[-1]) == {"category_id", "category_name", "category_full_path", "category_url"}

        assert client.get(BESTSELLERS_URL, params={"category_id": ebook["categoryId"]}).status_code == 404
        assert client.get(BESTSELLERS_URL, params={"category_id": child["categoryId"]}).status_code == 200
        assert client.get(BESTSELLERS_URL).status_code == 200

    assert calls == [
        (UPSTREAM_CATEGORIES, None),
        (UPSTREAM_CATEGORIES, None),
        (UPSTREAM_CATEGORIES, None),
        (UPSTREAM_BESTSELLERS, "000000041"),
        (UPSTREAM_CATEGORIES, None),
        (UPSTREAM_BESTSELLERS, "001"),
    ]


def test_empty_category_list_does_not_fabricate_domestic_root(make_client):
    def handler(request):
        assert request.url.path == UPSTREAM_CATEGORIES
        return httpx.Response(200, json={"success": True, "data": {"data": []}})

    with make_client(handler) as client:
        response = client.get(CATEGORIES_URL)
        assert response.status_code == 200
        assert response.json() == {"items": []}
        assert client.get(BESTSELLERS_URL).status_code == 404
