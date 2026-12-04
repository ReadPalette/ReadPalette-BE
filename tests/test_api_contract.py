import re
from pathlib import Path

from app.main import app


def test_documented_business_routes_match_openapi():
    spec = app.openapi()
    document = (Path(__file__).resolve().parents[1] / "docs/api-spec.md").read_text()
    table = document.split("## 2. Endpoint 요약", 1)[1].split("## 3.", 1)[0]
    rows = re.findall(r"^\| (GET|POST|PUT|PATCH|DELETE) \| (\S+) \| ([OX]) \| (.+?) \|$", table, re.M)
    expected = {
        (f"/api/v1{path}", method.lower()): (auth, set(re.findall(r"\b2\d\d\b", statuses)))
        for method, path, auth, statuses in rows
    }
    actual = {
        (path, method): operation
        for path, operations in spec["paths"].items() if path.startswith("/api/v1/")
        for method, operation in operations.items()
    }
    assert len(rows) == len(expected) == 35
    assert actual.keys() == expected.keys()
    assert spec["components"]["securitySchemes"]["BearerAuth"]["scheme"] == "bearer"
    for key, operation in actual.items():
        auth, statuses = expected[key]
        assert operation.get("security", []) == ([{"BearerAuth": []}] if auth == "O" else []), key
        assert {code for code in operation["responses"] if code.startswith("2")} == statuses, key
        if "204" in statuses:
            assert "content" not in operation["responses"]["204"], key


def test_openapi_nullable_and_snake_case_fields_used_by_fe():
    schemas = app.openapi()["components"]["schemas"]
    nullable = {
        "LibraryItemResponse": ("book", "reading_format", "rating", "review", "progress_percent", "total_pages"),
        "YearlyReadingGoal": ("target_count", "achievement_percent"),
        "ReadingNoteResponse": ("page",),
        "ReadingNoteUpdate": ("page",),
        "PreferenceGroup": ("avg_rating", "score"),
        "RecommendationItem": ("score",),
        "GenreBestsellerResponse": ("next_cursor",),
    }
    for schema, fields in nullable.items():
        for field in fields:
            assert {"type": "null"} in schemas[schema]["properties"][field]["anyOf"]
    assert schemas["ReadingNoteUpdate"]["properties"]["text"]["type"] == "string"
    assert "notes" not in schemas["LibraryItemResponse"]["properties"]
    period = schemas["ReadingPeriodUpdate"]
    assert period["additionalProperties"] is False and period["minProperties"] == 1
    assert not period.get("required")
    for name in ("started_date", "finished_date"):
        assert period["properties"][name]["type"] == "string"
        assert period["properties"][name]["format"] == "date"
    assert schemas["RecommendationItem"]["properties"]["reasons"]["type"] == "array"
    assert set(schemas["StatusCounts"]["properties"]) == {"WANT_TO_READ", "READING", "COMPLETED"}
    for name, schema in schemas.items():
        if name == "StatusCounts":
            continue
        for field in schema.get("properties", {}):
            assert re.fullmatch(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*", field), field
