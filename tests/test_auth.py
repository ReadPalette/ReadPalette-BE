from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

import jwt
import pytest

from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import (
    create_access_token,
    hash_password,
)
from app.main import app
from app.models.user import User


TEST_SECRET = "test-secret-key-only-for-pytest-1234567890"


@pytest.fixture(autouse=True)
def test_settings(monkeypatch):
    monkeypatch.setenv("MYSQL_DATABASE", "test_db")
    monkeypatch.setenv("MYSQL_USER", "test_user")
    monkeypatch.setenv("MYSQL_PASSWORD", "test_password")
    monkeypatch.setenv("JWT_SECRET_KEY", TEST_SECRET)
    monkeypatch.setenv(
        "JWT_ACCESS_TOKEN_EXPIRE_MINUTES",
        "60",
    )

    get_settings.cache_clear()

    yield

    get_settings.cache_clear()


@pytest.fixture
def test_user():
    now = datetime.now(
        timezone.utc
    ).replace(tzinfo=None)

    return User(
        id=1,
        email="reader@example.com",
        password_hash=hash_password(
            "ReadPalette123!"
        ),
        nickname="독서가",
        created_at=now,
        updated_at=now,
    )


@pytest.fixture
def mock_db(test_user):
    db = AsyncMock(spec=AsyncSession)

    result = MagicMock()

    result.scalar_one_or_none.return_value = (
        test_user
    )

    db.execute.return_value = result

    db.get.return_value = test_user

    return db


@pytest.fixture
def client(mock_db):

    async def override_get_db():
        yield mock_db

    app.dependency_overrides[get_db] = (
        override_get_db
    )

    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()


def test_login_success(client):
    response = client.post(
        "/api/v1/auth/login",
        json={
            "email": "reader@example.com",
            "password": "ReadPalette123!",
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert data["token_type"] == "bearer"
    assert data["expires_in"] == 3600
    assert "access_token" in data

    payload = jwt.decode(
        data["access_token"],
        TEST_SECRET,
        algorithms=["HS256"],
        options={
            "require": ["sub", "iat", "exp"],
        },
    )

    assert payload["sub"] == "1"
    assert payload["exp"] - payload["iat"] == 3600


def test_login_wrong_password(client):
    response = client.post(
        "/api/v1/auth/login",
        json={
            "email": "reader@example.com",
            "password": "WrongPassword123!",
        },
    )

    assert response.status_code == 401

    assert response.json()["error"]["code"] == (
        "INVALID_CREDENTIALS"
    )

    assert response.headers[
        "WWW-Authenticate"
    ] == "Bearer"


def test_login_unknown_email(client, mock_db):
    mock_db.execute.return_value \
        .scalar_one_or_none.return_value = None

    response = client.post(
        "/api/v1/auth/login",
        json={
            "email": "unknown@example.com",
            "password": "ReadPalette123!",
        },
    )

    assert response.status_code == 401

    assert response.json()["error"]["code"] == (
        "INVALID_CREDENTIALS"
    )


def test_get_me_success(client):
    token = create_access_token(1)

    response = client.get(
        "/api/v1/users/me",
        headers={
            "Authorization": f"Bearer {token}",
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert data["id"] == 1
    assert data["email"] == "reader@example.com"
    assert "password_hash" not in data
    assert "password" not in data


@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "invalid",
        "expired",
        "forged",
        "missing_exp",
    ],
)
def test_get_me_invalid_token(
    client,
    case,
):
    now = datetime.now(timezone.utc)

    payload = {
        "sub": "1",
        "iat": now,
        "exp": now + timedelta(hours=1),
    }

    headers = {}

    if case == "invalid":
        headers["Authorization"] = (
            "Bearer invalid-token"
        )

    elif case == "expired":
        payload["iat"] = now - timedelta(hours=2)
        payload["exp"] = now - timedelta(hours=1)

        token = jwt.encode(
            payload,
            TEST_SECRET,
            algorithm="HS256",
        )

        headers["Authorization"] = f"Bearer {token}"

    elif case == "forged":
        token = jwt.encode(
            payload,
            "another-secret-key-for-testing-123456789",
            algorithm="HS256",
        )

        headers["Authorization"] = f"Bearer {token}"

    elif case == "missing_exp":
        del payload["exp"]

        token = jwt.encode(
            payload,
            TEST_SECRET,
            algorithm="HS256",
        )

        headers["Authorization"] = f"Bearer {token}"

    response = client.get(
        "/api/v1/users/me",
        headers=headers,
    )

    assert response.status_code == 401

    assert response.json()["error"]["code"] == (
        "UNAUTHORIZED"
    )

    assert response.headers[
        "WWW-Authenticate"
    ] == "Bearer"


def test_get_me_deleted_user(client, mock_db):
    mock_db.get.return_value = None

    token = create_access_token(1)

    response = client.get(
        "/api/v1/users/me",
        headers={
            "Authorization": f"Bearer {token}",
        },
    )

    assert response.status_code == 401

    assert response.json()["error"]["code"] == (
        "UNAUTHORIZED"
    )