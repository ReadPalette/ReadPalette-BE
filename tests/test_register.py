from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest

from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import verify_password
from app.main import app


@pytest.fixture
def mock_db():
    db = AsyncMock(spec=AsyncSession)

    result = MagicMock()

    result.scalar_one_or_none.return_value = None

    db.execute.return_value = result

    def add_user(user):
        user.id = 1

        user.created_at = datetime.now(
            timezone.utc
        ).replace(tzinfo=None)

        user.updated_at = user.created_at

    db.add.side_effect = add_user

    return db


@pytest.fixture
def client(mock_db):

    async def override_get_db():
        yield mock_db

    app.dependency_overrides[get_db] = override_get_db

    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()


def test_register_success(client, mock_db):

    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "reader@example.com",
            "password": "ReadPalette123!",
            "nickname": "독서가",
        },
    )

    assert response.status_code == 201

    data = response.json()

    assert data["email"] == "reader@example.com"
    assert data["nickname"] == "독서가"

    assert "password" not in data
    assert "password_hash" not in data

    saved_user = mock_db.add.call_args.args[0]

    assert saved_user.password_hash.startswith(
        "$argon2id$"
    )

    assert verify_password(
        "ReadPalette123!",
        saved_user.password_hash,
    )

    mock_db.commit.assert_awaited_once()


def test_register_duplicate_email(client, mock_db):

    mock_db.execute.return_value \
        .scalar_one_or_none.return_value = MagicMock()

    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "reader@example.com",
            "password": "ReadPalette123!",
            "nickname": "독서가",
        },
    )

    assert response.status_code == 409

    assert response.json()["error"]["code"] == (
        "EMAIL_ALREADY_EXISTS"
    )

    mock_db.commit.assert_not_awaited()


@pytest.mark.parametrize(
    "payload",
    [
        {
            "email": "invalid-email",
            "password": "ReadPalette123!",
            "nickname": "독서가",
        },
        {
            "email": "reader@example.com",
            "password": "1234",
            "nickname": "독서가",
        },
        {
            "email": "reader@example.com",
            "password": "ReadPalette123!",
            "nickname": "   ",
        },
    ],
)
def test_register_invalid_input(
    client,
    payload,
):

    response = client.post(
        "/api/v1/auth/register",
        json=payload,
    )

    assert response.status_code == 422

    assert response.json()["error"]["code"] == (
        "VALIDATION_ERROR"
    )

    assert payload["password"] not in response.text