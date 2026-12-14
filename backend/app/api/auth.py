"""Issue and verify JWTs for accounts and the legacy demo."""

from datetime import UTC, datetime, timedelta
from hmac import compare_digest
from http import HTTPStatus
from typing import Annotated, Literal
from uuid import UUID

import jwt
from email_validator import EmailNotValidError, validate_email
from fastapi import APIRouter, Depends, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import ExpiredSignatureError, InvalidTokenError
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from app.accounts import authenticate, register_account
from app.api.dependencies import Store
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
    description="로그인 또는 데모 토큰 발급에서 받은 access_token을 입력하세요.",
)
RuntimeSettings = Annotated[Settings, Depends(get_settings)]
BearerCredentials = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]


class TokenRequest(BaseModel):
    """The server's configured demo access key."""

    model_config = ConfigDict(extra="forbid")

    key: Annotated[SecretStr, Field(min_length=1, description="서버의 API_ACCESS_KEY 값.")]


class LoginRequest(BaseModel):
    """Account credentials supplied by the player."""

    model_config = ConfigDict(extra="forbid")

    email: Annotated[str, Field(min_length=1, max_length=320)]
    password: Annotated[SecretStr, Field(min_length=1, max_length=128)]

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        """Validate address syntax and normalize the account identifier."""
        try:
            return validate_email(value.strip(), check_deliverability=False).normalized.lower()
        except EmailNotValidError as exc:
            message = "Invalid email address"
            raise ValueError(message) from exc


class RegistrationRequest(LoginRequest):
    """Credentials for an account being created."""

    password: Annotated[SecretStr, Field(min_length=8, max_length=128)]


class AccountView(BaseModel):
    """Public fields for a newly registered account."""

    id: UUID
    email: str


class TokenView(BaseModel):
    """A short-lived token used to call the game APIs."""

    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105 - protocol token type, not a secret.
    expires_in: int = Field(description="토큰 발급 시점부터 만료까지 남은 시간(초).")


def _signing_key(settings: Settings) -> bytes:
    access_key = settings.api_access_key.get_secret_value() if settings.api_access_key else ""
    key = settings.jwt_secret_key.get_secret_value() if settings.jwt_secret_key else ""
    signing_key = key.encode()
    if (
        not key.strip()
        or len(signing_key) < MIN_SIGNING_KEY_BYTES
        or compare_digest(access_key.encode(), signing_key)
    ):
        raise ApiError(Error.AUTH_NOT_CONFIGURED)
    return signing_key


def _token(subject: str, key: bytes, response: Response, expires_in: int) -> TokenView:
    issued_at = datetime.now(UTC)
    token = jwt.encode(
        {
            "iss": ISSUER,
            "sub": subject,
            "iat": issued_at,
            "exp": issued_at + timedelta(seconds=expires_in),
        },
        key,
        algorithm=ALGORITHM,
    )
    response.headers["Cache-Control"] = "no-store"
    return TokenView(access_token=token, expires_in=expires_in)


@router.post(
    "/register",
    status_code=HTTPStatus.CREATED,
    summary="회원가입",
    responses=error_responses(
        Error.EMAIL_ALREADY_REGISTERED, Error.VALIDATION_ERROR, Error.SERVICE_UNAVAILABLE
    ),
)
def register(request: RegistrationRequest, store: Store) -> AccountView:
    """Register one account using the normalized email and an Argon2id hash."""
    account = register_account(store.engine, request.email, request.password.get_secret_value())
    if account is None:
        raise ApiError(Error.EMAIL_ALREADY_REGISTERED)
    return AccountView(id=account, email=request.email)


@router.post(
    "/login",
    summary="계정 로그인",
    responses=error_responses(
        Error.INVALID_CREDENTIALS,
        Error.VALIDATION_ERROR,
        Error.AUTH_NOT_CONFIGURED,
        Error.SERVICE_UNAVAILABLE,
    ),
)
def login(
    request: LoginRequest, response: Response, settings: RuntimeSettings, store: Store
) -> TokenView:
    """Issue a JWT whose subject is the authenticated account UUID."""
    key = _signing_key(settings)
    account = authenticate(store.engine, request.email, request.password.get_secret_value())
    if account is None:
        raise ApiError(Error.INVALID_CREDENTIALS)
    return _token(str(account), key, response, settings.jwt_expire_seconds)


@router.post(
    "/token",
    summary="고정 키로 데모 JWT 발급",
    responses=error_responses(
        Error.INVALID_API_KEY,
        Error.VALIDATION_ERROR,
        Error.AUTH_NOT_CONFIGURED,
    ),
)
async def issue_token(
    request: TokenRequest, response: Response, settings: RuntimeSettings
) -> TokenView:
    """Issue a token scoped to the ownerless demo sessions."""
    access_key = settings.api_access_key.get_secret_value() if settings.api_access_key else ""
    if not access_key.strip():
        raise ApiError(Error.AUTH_NOT_CONFIGURED)
    signing_key = _signing_key(settings)
    if not compare_digest(request.key.get_secret_value().encode(), access_key.encode()):
        raise ApiError(Error.INVALID_API_KEY)
    return _token(SUBJECT, signing_key, response, settings.jwt_expire_seconds)


async def require_token(credentials: BearerCredentials, settings: RuntimeSettings) -> UUID | None:
    """Verify the JWT and return its account UUID or the legacy demo scope."""
    if credentials is None:
        raise ApiError(Error.AUTH_REQUIRED)

    signing_key = _signing_key(settings)
    try:
        claims = jwt.decode(
            credentials.credentials,
            signing_key,
            algorithms=[ALGORITHM],
            issuer=ISSUER,
            options={"require": ["iss", "sub", "iat", "exp"]},
        )
        subject = claims["sub"]
        return None if subject == SUBJECT else UUID(subject)
    except ExpiredSignatureError as exc:
        raise ApiError(Error.TOKEN_EXPIRED) from exc
    except (InvalidTokenError, ValueError) as exc:
        raise ApiError(Error.INVALID_TOKEN) from exc


Owner = Annotated[UUID | None, Depends(require_token)]


async def require_account(owner: Owner) -> UUID:
    """Require an account token for account-wide save operations."""
    if owner is None:
        raise ApiError(Error.ACCOUNT_REQUIRED)
    return owner


AccountOwner = Annotated[UUID, Depends(require_account)]
