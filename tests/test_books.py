import httpx
import pytest
from fastapi.testclient import TestClient

from app.clients.yes24 import Yes24Client, get_yes24_client
from app.main import app

SEARCH_URL = "/api/v1/books/search"


@pytest.fixture
def make_client():
    old = app.dependency_overrides.copy()
    def factory(handler):
        async def override_client():
            async with httpx.AsyncClient(
                base_url="https://apis.yes24.com/v1/",
                headers={"X-Api-Key": "test-api-key"},
                transport=httpx.MockTransport(handler),
            ) as client:
                yield Yes24Client(client)
        app.dependency_overrides[get_yes24_client] = override_client
        return TestClient(app)
    yield factory
    app.dependency_overrides.clear()
    app.dependency_overrides.update(old)


def row(item_id):
    return {"itemId": item_id, "title": f"테스트 도서 {item_id}",
            "author": "테스트 작가", "publisher": "테스트 출판사",
            "isbn13": "9788954442688", "publishDate": "20240607",
            "goodsSortNm": "국내도서-소설/시/희곡",
            "cover": f"https://image.yes24.com/goods/{item_id}/L",
            "link": f"https://www.yes24.com/product/goods/{item_id}"}


def success(items, page, size, count):
    return httpx.Response(200, json={"success": True, "message": "success", "errorCode": None,
        "data": {"items": items, "currentPage": page, "pageSize": size, "totalCount": count}})


def empty():
    return httpx.Response(404, json={"success": False, "errorCode": "SEARCH_001", "data": None})


def provider(books, ebooks, calls=None):
    def handler(request):
        assert request.url.path == "/v1/goods/itemList"
        assert request.headers["X-Api-Key"] == "test-api-key"
        p = request.url.params
        assert p["query"] == "삼체"
        assert p["detail"] == "N"
        category = p["category"]
        page, size = int(p["page"]), int(p["pageSize"])
        if calls is not None:
            calls.append((category, page))
        items = {"BOOK": books, "EBOOK": ebooks}[category]
        if not items:
            return empty()
        return success(items[(page-1)*size:page*size], page, size, len(items))
    return handler


def test_search_books_success(make_client):
    with make_client(provider([row(12345)], [row(23456)])) as client:
        r = client.get(SEARCH_URL, params={"q": "  삼체  ", "page": 1, "page_size": 5})
    assert r.status_code == 200
    data = r.json()
    assert (data["total_count"], data["total_pages"], data["page"], data["page_size"]) == (2, 1, 1, 5)
    assert [x["yes24_item_id"] for x in data["items"]] == [12345, 23456]
    book = data["items"][0]
    assert book["source"] == "YES24" and book["published_date"] == "2024-06-07"
    assert "itemId" not in book and "shopPrice" not in book


def test_search_books_empty(make_client):
    with make_client(lambda request: empty()) as client:
        r = client.get(SEARCH_URL, params={"q": "없는도서"})
    assert r.status_code == 200
    assert r.json() == {"items": [], "page": 1, "page_size": 20, "total_count": 0, "total_pages": 0}


@pytest.mark.parametrize("params", [{}, {"q": "   "}, {"q": "a"*101}, {"q": "삼체", "page": 0}, {"q": "삼체", "page_size": 51}])
def test_search_invalid_parameters(make_client, params):
    def handler(request):
        pytest.fail("invalid request reached YES24")
    with make_client(handler) as client:
        r = client.get(SEARCH_URL, params=params)
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "VALIDATION_ERROR"


def test_search_rate_limit(make_client):
    def handler(request):
        return httpx.Response(429, headers={"Retry-After": "30"}, json={"success": False, "errorCode": "RATE_001", "data": None})
    with make_client(handler) as client:
        r = client.get(SEARCH_URL, params={"q": "삼체"})
    assert r.status_code == 503 and r.headers["Retry-After"] == "30"
    assert r.json()["error"]["code"] == "UPSTREAM_UNAVAILABLE"


def test_search_timeout(make_client):
    def handler(request):
        raise httpx.ReadTimeout("timeout", request=request)
    with make_client(handler) as client:
        r = client.get(SEARCH_URL, params={"q": "삼체"})
    assert r.status_code == 503 and r.json()["error"]["code"] == "UPSTREAM_UNAVAILABLE"


def test_search_invalid_api_key(make_client):
    with make_client(lambda request: httpx.Response(401, json={"success": False, "errorCode": "AUTH_002", "data": None})) as client:
        r = client.get(SEARCH_URL, params={"q": "삼체"})
    assert r.status_code == 502 and r.json()["error"]["code"] == "UPSTREAM_ERROR"


def test_search_invalid_json(make_client):
    with make_client(lambda request: httpx.Response(200, text="invalid json")) as client:
        r = client.get(SEARCH_URL, params={"q": "삼체"})
    assert r.status_code == 502


def test_search_invalid_data(make_client):
    with make_client(lambda request: success(None, 1, 20, 1)) as client:
        r = client.get(SEARCH_URL, params={"q": "삼체"})
    assert r.status_code == 502


def test_search_optional_fields(make_client):
    item = row(12345)
    item.update(publishDate="invalid-date", isbn13="", author=None, publisher="", cover=None, link=None)
    with make_client(provider([item], [])) as client:
        r = client.get(SEARCH_URL, params={"q": "삼체", "page_size": 5})
    assert r.status_code == 200
    b = r.json()["items"][0]
    assert all(b[k] is None for k in ["published_date", "isbn13", "author", "publisher", "cover_url"])
    assert b["product_url"] == "https://www.yes24.com/product/goods/12345"


@pytest.mark.parametrize("nb,ne,size", [(7, 5, 3), (2, 9, 4), (9, 2, 4), (0, 7, 3), (7, 0, 3), (1, 1, 1), (11, 13, 5)])
def test_unified_pagination(make_client, nb, ne, size):
    books = list(range(100, 100+nb)); ebooks = list(range(200, 200+ne))
    expected = []
    for i in range(max(nb, ne)):
        if i < nb: expected.append(books[i])
        if i < ne: expected.append(ebooks[i])
    calls = []
    seen = []
    total_pages = (nb + ne + size - 1) // size
    with make_client(provider([row(i) for i in books], [row(i) for i in ebooks], calls)) as client:
        for page in range(1, total_pages + 2):
            calls.clear()
            r = client.get(SEARCH_URL, params={"q": "삼체", "page": page, "page_size": size})
            assert r.status_code == 200
            data = r.json()
            assert data["total_count"] == nb + ne and data["total_pages"] == total_pages
            assert data["page"] == page and data["page_size"] == size
            assert len(calls) <= 6 and len(calls) == len(set(calls))
            seen.extend(x["yes24_item_id"] for x in data["items"])
    assert seen == expected


def test_same_title_different_product_ids(make_client):
    a, b = row(1), row(2)
    a["title"] = b["title"] = "동일 제목"
    with make_client(provider([a], [b])) as client:
        r = client.get(SEARCH_URL, params={"q": "삼체"})
    assert r.status_code == 200 and len(r.json()["items"]) == 2


def test_duplicate_product_id_detected(make_client):
    with make_client(provider([row(1)], [row(1)])) as client:
        r = client.get(SEARCH_URL, params={"q": "삼체"})
    assert r.status_code == 502


def test_ebook_upstream_failure_not_silent(make_client):
    def handler(request):
        if request.url.params["category"] == "BOOK":
            return success([row(1)], 1, 20, 1)
        return httpx.Response(429, headers={"Retry-After": "10"}, json={"success": False, "errorCode": "RATE_001", "data": None})
    with make_client(handler) as client:
        r = client.get(SEARCH_URL, params={"q": "삼체"})
    assert r.status_code == 503 and r.headers["Retry-After"] == "10"


def test_count_changed_during_request(make_client):
    def handler(request):
        p = request.url.params
        if p["category"] == "EBOOK": return empty()
        if p["page"] == "1": return success([row(1), row(2)], 1, 2, 5)
        return success([row(3), row(4)], 2, 2, 4)
    with make_client(handler) as client:
        r = client.get(SEARCH_URL, params={"q": "삼체", "page": 2, "page_size": 2})
    assert r.status_code == 503
