import base64
import hashlib
import hmac
import json
import re
from dataclasses import dataclass

from app.core.exceptions import AppException
from app.core.security import get_jwt_secret

MAX_CURSOR_LENGTH = 1024
MAX_SOURCES = 4
SOURCE_PAGE_SIZE = 50
CURSOR_VERSION = 1
SIGNING_CONTEXT = b"readpalette:category-bestsellers:v1"


@dataclass(frozen=True)
class CategoryCursor:
    offset: int
    successful_sources: tuple[str, ...]
    fingerprint: str


def _signature(encoded: str) -> str:
    key = hmac.digest(get_jwt_secret().encode("utf-8"), SIGNING_CONTEXT, "sha256")
    return hmac.new(key, encoded.encode("ascii"), hashlib.sha256).hexdigest()


def encode_cursor(node_id: str, limit: int, cursor: CategoryCursor) -> str:
    payload = [CURSOR_VERSION, node_id, limit, cursor.offset, cursor.successful_sources, cursor.fingerprint]
    encoded = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode().rstrip("=")
    return f"{encoded}.{_signature(encoded)}"


def invalid_cursor() -> AppException:
    return AppException(422, "VALIDATION_ERROR", "유효한 탐색 커서를 입력해 주세요.")


def decode_cursor(value: str, node_id: str, limit: int) -> CategoryCursor:
    if len(value) > MAX_CURSOR_LENGTH or not re.fullmatch(r"[A-Za-z0-9_-]+\.[a-f0-9]{64}", value):
        raise invalid_cursor()
    encoded, signature = value.split(".")
    if not hmac.compare_digest(signature, _signature(encoded)):
        raise invalid_cursor()
    try:
        version, token_node, token_limit, offset, sources, fingerprint = json.loads(
            base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
        )
    except (ValueError, TypeError) as exc:
        raise invalid_cursor() from exc

    if (
        type(version) is not int or version != CURSOR_VERSION
        or token_node != node_id or type(token_limit) is not int or token_limit != limit
        or type(offset) is not int or not 0 < offset < MAX_SOURCES * SOURCE_PAGE_SIZE
        or offset % limit != 0
        or not isinstance(sources, list) or not 1 <= len(sources) <= MAX_SOURCES
        or any(not isinstance(source, str) or not re.fullmatch(r"[0-9]{1,30}", source) for source in sources)
        or len(set(sources)) != len(sources)
        or not isinstance(fingerprint, str) or not re.fullmatch(r"[a-f0-9]{64}", fingerprint)
    ):
        raise invalid_cursor()
    return CategoryCursor(offset, tuple(sources), fingerprint)
