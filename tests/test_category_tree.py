import asyncio
from collections import Counter

import httpx
import pytest

from app.services import category_cursor, category_tree as service
from tests.test_book_discovery import UPSTREAM_BESTSELLERS, UPSTREAM_CATEGORIES, make_client

TREE = "/api/v1/books/category-tree"
DOMESTIC = ("국내도서", "합성 문학")
DIGITAL = ("ebook", "합성 전자 문학")


def category(category_id, path):
    return {
        "categoryId": category_id,
        "categoryName": path.split(">")[-1].strip(),
        "categoryFullPath": path,
        "categoryUrl": f"https://www.yes24.com/Product/Category/Display/{category_id}",
    }


def data(payload):
    return httpx.Response(200, json={"success": True, "data": payload})


def listings(*ids, total=None):
    return data({
        "items": [{"itemId": item_id, "title": "같은 합성 제목", "isbn13": "9788954442688"} for item_id in ids],
        "pageSize": 50, "currentPage": 1, "totalCount": len(ids) if total is None else total,
    })


def node_by_name(nodes, name):
    return next(node for node in nodes if node["name"] == name)


def products(response):
    assert response.status_code == 200
    return [book["yes24_item_id"] for book in response.json()["items"]]


@pytest.fixture
def signed(monkeypatch):
    monkeypatch.setattr(category_cursor, "get_jwt_secret", lambda: "synthetic-category-test-signing-secret")


@pytest.fixture
def catalog(monkeypatch, make_client, signed):
    monkeypatch.setattr(service, "CATEGORY_POLICY", service.CategoryPolicy(
        verified_digital_paths=frozenset({DIGITAL}),
        equivalent_paths={DIGITAL: DOMESTIC},
    ))
    rows = [
        category("001", "국내도서"),
        category("000001", "국내도서>합성 문학"),
        category("000002", " eBook > 합성 전자 문학 "),
        category("000010", "국내도서>다른 분류"),
    ]
    responses = {"000001": listings(10, 11, 12), "000002": listings(20, 11, 21), "000010": listings(30)}
    calls = []

    async def handler(request):
        if request.url.path == UPSTREAM_CATEGORIES:
            calls.append("list")
            return data({"data": rows})
        assert request.url.path == UPSTREAM_BESTSELLERS
        assert request.url.params["page"] == "1" and request.url.params["pageSize"] == "50"
        source = request.url.params["categoryId"]
        calls.append(source)
        response = responses[source]
        if isinstance(response, Exception):
            raise response
        return response

    with make_client(handler) as client:
        tree = client.get(TREE)
        assert tree.status_code == 200
        first = node_by_name(tree.json()["items"], "합성 문학")
        other = node_by_name(tree.json()["items"], "다른 분류")
        calls.clear()
        yield client, rows, responses, calls, first, other


def browse(client, node, **params):
    return client.get(f'{TREE}/{node["id"]}/bestsellers', params=params)


def test_tree_preserves_deep_paths_and_keeps_unverified_digital_disabled(make_client):
    long_path = category("000041", "국내도서 > 문학 > 장르소설 > 같은 이름")
    rows = [
        long_path, long_path.copy(),
        category("000042", "국내도서>다른 대분류>같은 이름"),
        category("000043", "eBook>문학>장르소설>같은 이름"),
        category("111", "외국도서>문학"),
    ]

    def handler(request):
        assert request.url.path == UPSTREAM_CATEGORIES
        return data({"data": rows})

    with make_client(handler) as client:
        r = client.get(TREE)
        assert r.status_code == 200
        original = r.json()
        rows.reverse()
        assert client.get(TREE).json() == original
        branches = [node for node in original["items"] if node["name"] == "문학"]
        assert len(branches) == 2
        leaf_nodes = [node["children"][0]["children"][0] for node in branches]
        leaf = next(node for node in leaf_nodes if node["selectable"])
        assert leaf["sources"] == [{
            "category_id": "000041", "category_name": "같은 이름",
            "category_full_path": long_path["categoryFullPath"], "category_url": long_path["categoryUrl"],
            "source": "YES24",
        }]
        assert leaf["id"] != node_by_name(original["items"], "다른 대분류")["children"][0]["id"]
        assert browse(client, next(node for node in leaf_nodes if not node["selectable"])).status_code == 400
        assert browse(client, branches[0]).status_code == 400
        assert browse(client, {"id": "not-known"}).status_code == 404


@pytest.mark.parametrize("rows", [
    None, ["invalid"],
    [category("00001", "국내도서>분류"), category("00001", "국내도서>다른 분류")],
    [category("00001", "국내도서>>분류")], [category("no-id", "국내도서>분류")],
    [{**category("00001", "국내도서>분류"), "categoryUrl": "https://example.com/"}],
])
def test_tree_rejects_malformed_or_conflicting_sources(make_client, rows):
    with make_client(lambda _: data({"data": rows})) as client:
        response = client.get(TREE)
        assert response.status_code == 502
        assert response.json()["error"]["code"] == "UPSTREAM_ERROR"


def test_empty_tree(make_client):
    with make_client(lambda _: data({"data": []})) as client:
        assert client.get(TREE).json() == {"items": []}


def test_approved_alias_single_source_and_interleaved_cursor_without_duplicates(catalog):
    client, _, _, calls, node, other = catalog
    assert node["selectable"]
    assert [source["category_id"] for source in node["sources"]] == ["000001", "000002"]
    assert products(browse(client, other)) == [30]
    assert calls == ["list", "000010"]
    calls.clear()
    first = browse(client, node, limit=2)
    assert products(first) == [10, 20]
    assert set(first.json()) == {"items", "next_cursor", "partial", "truncated"}
    second = browse(client, node, limit=2, cursor=first.json()["next_cursor"])
    assert products(second) == [11, 12]
    third = browse(client, node, limit=2, cursor=second.json()["next_cursor"])
    assert products(third) == [21] and third.json()["next_cursor"] is None
    assert Counter(calls) == {"list": 3, "000001": 3, "000002": 3}


@pytest.mark.parametrize("failure", [
    httpx.Response(429), httpx.Response(502, text="invalid"), httpx.Response(503),
    httpx.Response(404, json={"success": False, "errorCode": "UNKNOWN_404"}),
    httpx.ReadTimeout("synthetic timeout"),
])
def test_partial_and_truncated_are_independent(catalog, failure):
    client, _, responses, calls, node, _ = catalog
    responses["000002"] = failure
    result = browse(client, node)
    assert products(result) == [10, 11, 12]
    assert (result.json()["partial"], result.json()["truncated"]) == (True, False)

    responses["000001"] = listings(*range(1, 51), total=51)
    result = browse(client, node, limit=50)
    assert len(products(result)) == 50
    assert (result.json()["partial"], result.json()["truncated"], result.json()["next_cursor"]) == (True, True, None)
    assert Counter(calls) == {"list": 2, "000001": 2, "000002": 2}


def test_best_001_and_empty_result_are_success_and_all_failure_is_503(catalog):
    client, _, responses, _, node, _ = catalog
    responses["000001"] = httpx.Response(404, json={"success": False, "errorCode": "BEST_001"})
    responses["000002"] = listings()
    assert browse(client, node).json() == {
        "items": [], "next_cursor": None, "partial": False, "truncated": False,
    }
    responses.update({"000001": httpx.Response(503), "000002": httpx.Response(429)})
    failure = browse(client, node)
    assert failure.status_code == 503
    assert failure.json()["error"]["code"] == "UPSTREAM_UNAVAILABLE"


def test_invalid_cursor_never_calls_upstream(catalog):
    client, _, _, calls, node, other = catalog
    cursor = browse(client, node, limit=2).json()["next_cursor"]
    calls.clear()
    forged = cursor[:-1] + ("1" if cursor[-1] == "0" else "0")
    for token in ("invalid", "a" * 1025, "", forged):
        assert browse(client, node, limit=2, cursor=token).status_code == 422
    assert browse(client, node, limit=3, cursor=cursor).status_code == 422
    assert browse(client, other, limit=2, cursor=cursor).status_code == 422
    for limit in (0, 51):
        assert browse(client, node, limit=limit).status_code == 422
    for offset in (-2, 200, 1):
        wrongly_signed = category_cursor.encode_cursor(
            node["id"], 2, category_cursor.CategoryCursor(offset, ("000001",), "0" * 64),
        )
        assert browse(client, node, limit=2, cursor=wrongly_signed).status_code == 422
    assert calls == []


@pytest.mark.parametrize("change", ["items", "sources"])
def test_cursor_rejects_changed_supply_even_when_item_ids_stay_same(catalog, change):
    client, _, responses, _, node, _ = catalog
    if change == "sources":
        responses["000002"] = listings()
    cursor = browse(client, node, limit=2).json()["next_cursor"]
    responses["000002"] = listings(91) if change == "items" else httpx.Response(503)
    result = browse(client, node, limit=2, cursor=cursor)
    assert result.status_code == 409
    assert result.json()["error"]["code"] == "CATEGORY_RESULTS_CHANGED"


@pytest.mark.parametrize("source_count", [4, 5])
def test_source_budget_and_maximum_concurrency(make_client, monkeypatch, source_count):
    monkeypatch.setattr(service, "CATEGORY_POLICY", service.CategoryPolicy(
        equivalent_paths={("국내도서", f"테스트 {i}"): DOMESTIC for i in range(source_count)},
    ))
    calls = []
    active = peak = 0

    async def handler(request):
        nonlocal active, peak
        if request.url.path == UPSTREAM_CATEGORIES:
            calls.append("list")
            return data({"data": [
                category(f"00{i}", f"국내도서>테스트 {i}") for i in range(source_count)
            ]})
        source_id = request.url.params["categoryId"]
        calls.append(source_id)
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.01)
        active -= 1
        return listings(int(source_id) + 1)

    with make_client(handler) as client:
        node = client.get(TREE).json()["items"][0]
        calls.clear()
        result = browse(client, node)
        assert node["selectable"] is (source_count == 4)
        assert result.status_code == (200 if source_count == 4 else 400)
    assert len(calls) == (5 if source_count == 4 else 1)
    assert peak == (2 if source_count == 4 else 0)


def test_truncated_does_not_mean_partial_or_next_cursor(catalog):
    client, _, responses, _, _, other = catalog
    responses["000010"] = listings(*range(50, 0, -1), total=75)
    result = browse(client, other, limit=50)
    assert products(result) == list(range(50, 0, -1))
    assert (result.json()["partial"], result.json()["truncated"], result.json()["next_cursor"]) == (False, True, None)


def test_malformed_first_page_is_not_treated_as_success(catalog):
    client, _, responses, _, node, _ = catalog
    responses["000001"] = listings(1, total=20)
    result = browse(client, node)
    assert products(result) == [20, 11, 21]
    assert result.json()["partial"] is True
