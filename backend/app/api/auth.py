"""Exchange the configured key for a JWT and verify Bearer requests."""

from datetime import UTC, datetime, timedelta
from hmac import compare_digest
from typing import Annotated, Literal

import jwt
from fastapi import APIRouter, Depends, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import ExpiredSignatureError, InvalidTokenError
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from app.api.errors import ApiError, Error, error_responses
from app.settings import Settings, get_settings

ALGORITHM = "HS256"
ISSUER = "the-color-of-tomorrow"
SUBJECT = "player"
MIN_SIGNING_KEY_BYTES = 32

router = APIRouter(prefix="/auth", tags=["인증"])
bearer = HTTPBearer(
    auto_error=False,
    scheme_name="BearerAuth",
    bearerFormat="JWT",
    description="POST /api/auth/token에서 받은 access_token을 입력하세요.",
)
RuntimeSettings = Annotated[Settings, Depends(get_settings)]
BearerCredentials = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]


class TokenRequest(BaseModel):
    """The server's configured access key."""

    model_config = ConfigDict(extra="forbid")

    key: Annotated[SecretStr, Field(min_length=1, description="서버의 API_ACCESS_KEY 값.")]


class TokenView(BaseModel):
    """A short-lived token used to call the game APIs."""

    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105 - protocol token type, not a secret.
    expires_in: int = Field(description="토큰 발급 시점부터 만료까지 남은 시간(초).")


def auth_keys(settings: Settings) -> tuple[bytes, bytes]:
    """Load distinct keys for token issuance and signing."""
    access_key = settings.api_access_key.get_secret_value() if settings.api_access_key else ""
    signing_key = settings.jwt_secret_key.get_secret_value() if settings.jwt_secret_key else ""
    signing_key_bytes = signing_key.encode()
    if (
        not access_key.strip()
        or not signing_key.strip()
        or len(signing_key_bytes) < MIN_SIGNING_KEY_BYTES
        or compare_digest(access_key.encode(), signing_key_bytes)
    ):
        raise ApiError(Error.AUTH_NOT_CONFIGURED)
    return access_key.encode(), signing_key_bytes


@router.post(
    "/token",
    summary="고정 키로 JWT 발급",
    responses=error_responses(
        Error.INVALID_API_KEY,
        Error.VALIDATION_ERROR,
        Error.INTERNAL_ERROR,
        Error.AUTH_NOT_CONFIGURED,
    ),
)
async def issue_token(
    request: TokenRequest, response: Response, settings: RuntimeSettings
) -> TokenView:
    """
    고정 키를 검증하고 HS256 액세스 토큰을 발급합니다.

    만료 후에는 같은 키로 다시 발급받습니다.
    """
    access_key, signing_key = auth_keys(settings)
    if not compare_digest(request.key.get_secret_value().encode(), access_key):
        raise ApiError(Error.INVALID_API_KEY)

    issued_at = datetime.now(UTC)
    token = jwt.encode(
        {
            "iss": ISSUER,
            "sub": SUBJECT,
            "iat": issued_at,
            "exp": issued_at + timedelta(seconds=settings.jwt_expire_seconds),
        },
        signing_key,
        algorithm=ALGORITHM,
    )
    response.headers["Cache-Control"] = "no-store"
    return TokenView(access_token=token, expires_in=settings.jwt_expire_seconds)


async def require_token(credentials: BearerCredentials, settings: RuntimeSettings) -> None:
    """Verify the token's signature, required claims, and expiration."""
    if credentials is None:
        raise ApiError(Error.AUTH_REQUIRED)

    _, signing_key = auth_keys(settings)
    try:
        jwt.decode(
            credentials.credentials,
            signing_key,
            algorithms=[ALGORITHM],
            issuer=ISSUER,
            subject=SUBJECT,
            options={"require": ["iss", "sub", "iat", "exp"]},
        )
    except ExpiredSignatureError as exc:
        raise ApiError(Error.TOKEN_EXPIRED) from exc
    except InvalidTokenError as exc:
        raise ApiError(Error.INVALID_TOKEN) from exc
