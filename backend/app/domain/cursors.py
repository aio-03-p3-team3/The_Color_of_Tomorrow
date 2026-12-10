"""Page cursor encoding scoped to a session and one listing."""

import base64
import json

from app.api.errors import ApiError, Error


def encode(scope: str, *position: object) -> str:
    """Encode a fixed position rather than a mutable row offset."""
    payload = json.dumps([scope, *(str(part) for part in position)]).encode()
    return base64.urlsafe_b64encode(payload).decode()


def decode(cursor: str, scope: str, length: int) -> list[str]:
    """Check that a cursor belongs to this listing before using its values."""
    try:
        decoded = json.loads(base64.b64decode(cursor, altchars=b"-_", validate=True))
    except ValueError as exc:
        raise ApiError(Error.INVALID_CURSOR) from exc
    if (
        not isinstance(decoded, list)
        or len(decoded) != length + 1
        or not all(isinstance(part, str) for part in decoded)
        or decoded[0] != scope
    ):
        raise ApiError(Error.INVALID_CURSOR)
    return decoded[1:]
