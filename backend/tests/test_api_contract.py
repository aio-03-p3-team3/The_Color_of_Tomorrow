"""Regression checks for Swagger, JWT authentication, and the API error body."""

# ruff: noqa: S101
# Pytest rewrites assertions to report test failures.

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path
from secrets import token_urlsafe
from uuid import UUID, uuid4

import jwt
import pytest
from httpx2 import ASGITransport, AsyncClient, Response
from pydantic import SecretStr
from sqlalchemy import select

from app import main
from app.api.auth import ALGORITHM, ISSUER, SUBJECT
from app.api.errors import Error
from app.main import app
from app.schema import accounts
from app.settings import Settings, get_settings

AUTH_ENDPOINT = "/api/auth/token"
SESSION_PATH = f"/api/game/sessions/{uuid4()}"

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    """Run the in-process HTTP client on asyncio."""
    return "asyncio"


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    """Provide unique keys independently of the developer's environment."""
    return Settings(
        api_access_key=SecretStr(token_urlsafe(32)),
        jwt_secret_key=SecretStr(token_urlsafe(32)),
        jwt_expire_seconds=900,
        database_url=SecretStr(f"sqlite:///{tmp_path / 'game.db'}"),
    )


@pytest.fixture
async def client(
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[AsyncClient]:
    """Start a client whose authentication uses the test settings."""

    async def test_settings() -> Settings:
        return settings

    monkeypatch.setitem(app.dependency_overrides, get_settings, test_settings)
    monkeypatch.setattr(main, "get_settings", lambda: settings)
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client,
    ):
        yield client


def assert_error(response: Response, expected: Error) -> None:
    """Check the HTTP status and exact public JSON body."""
    assert response.status_code == expected.status
    assert response.json() == {"code": expected.name, "message": expected.message}


async def test_fixed_key_issues_token_for_game_routes(
    client: AsyncClient, settings: Settings
) -> None:
    """The new JWT passes authorization on a protected game route."""
    assert settings.api_access_key is not None
    response = await client.post(
        AUTH_ENDPOINT, json={"key": settings.api_access_key.get_secret_value()}
    )
    assert response.status_code == HTTPStatus.OK
    assert response.headers["Cache-Control"] == "no-store"
    token = response.json()
    assert token["token_type"] == "bearer"  # noqa: S105 - protocol token type.
    assert token["expires_in"] == settings.jwt_expire_seconds
    headers = {"Authorization": f"Bearer {token['access_token']}"}
    assert (await client.get(SESSION_PATH, headers=headers)).status_code == HTTPStatus.NOT_FOUND
    assert (
        await client.get("/api/game/sessions/invalid", headers=headers)
    ).status_code == HTTPStatus.UNPROCESSABLE_ENTITY


async def test_authentication_errors_use_contract(client: AsyncClient, settings: Settings) -> None:
    """Missing, incorrect, malformed, and expired credentials have distinct codes."""
    assert_error(
        await client.post(AUTH_ENDPOINT, json={"key": token_urlsafe(32)}), Error.INVALID_API_KEY
    )
    assert_error(await client.post(AUTH_ENDPOINT, json={"key": ""}), Error.VALIDATION_ERROR)
    assert_error(await client.post(AUTH_ENDPOINT, content="{"), Error.VALIDATION_ERROR)

    missing = await client.get(SESSION_PATH)
    assert_error(missing, Error.AUTH_REQUIRED)
    assert missing.headers["WWW-Authenticate"] == "Bearer"

    now = datetime.now(UTC)
    claims = {"iss": ISSUER, "sub": SUBJECT, "iat": now - timedelta(minutes=2)}
    assert settings.jwt_secret_key is not None
    signing_key = settings.jwt_secret_key.get_secret_value()
    expired = jwt.encode(
        {**claims, "exp": now - timedelta(minutes=1)},
        signing_key,
        algorithm=ALGORITHM,
    )
    wrong_signature = jwt.encode(
        {**claims, "exp": now + timedelta(minutes=1)},
        token_urlsafe(32),
        algorithm=ALGORITHM,
    )
    assert_error(
        await client.get(SESSION_PATH, headers={"Authorization": f"Bearer {expired}"}),
        Error.TOKEN_EXPIRED,
    )
    assert_error(
        await client.get(SESSION_PATH, headers={"Authorization": f"Bearer {wrong_signature}"}),
        Error.INVALID_TOKEN,
    )


@pytest.mark.parametrize("signing_key", [None, "short", "same"])
async def test_invalid_auth_configuration(
    client: AsyncClient, settings: Settings, signing_key: str | None
) -> None:
    """The issuer stays unavailable when a separate signing key is missing or unsafe."""
    if signing_key == "same":
        settings.jwt_secret_key = settings.api_access_key
    else:
        settings.jwt_secret_key = SecretStr(signing_key) if signing_key else None
    assert_error(
        await client.post(AUTH_ENDPOINT, json={"key": token_urlsafe(32)}), Error.AUTH_NOT_CONFIGURED
    )
    assert (await client.get("/api/health")).json() == {"status": "ok"}


async def test_account_password_storage_and_login(client: AsyncClient, settings: Settings) -> None:
    """Validate and normalize emails while storing only Argon2id hashes."""
    password = token_urlsafe(24)
    credentials = {"email": " Alice@EXAMPLE.COM ", "password": password}
    invalid = await client.post("/api/auth/register", json={**credentials, "email": "invalid"})
    assert_error(invalid, Error.VALIDATION_ERROR)
    assert password not in invalid.text

    registered = await client.post("/api/auth/register", json=credentials)
    assert registered.status_code == HTTPStatus.CREATED, registered.text
    account = registered.json()
    assert account["email"] == "alice@example.com"
    with app.state.session_store.engine.connect() as connection:
        stored = connection.execute(select(accounts)).one()
    assert stored.id == UUID(account["id"])
    assert stored.password_hash.startswith("$argon2id$")
    assert password not in stored.password_hash

    normalized = {**credentials, "email": account["email"]}
    assert_error(
        await client.post("/api/auth/register", json=normalized), Error.EMAIL_ALREADY_REGISTERED
    )
    assert_error(
        await client.post("/api/auth/login", json={**normalized, "password": token_urlsafe(24)}),
        Error.INVALID_CREDENTIALS,
    )
    settings.api_access_key = None
    login = await client.post("/api/auth/login", json=credentials)
    assert login.status_code == HTTPStatus.OK, login.text
    assert login.headers["Cache-Control"] == "no-store"
    assert settings.jwt_secret_key is not None
    claims = jwt.decode(
        login.json()["access_token"],
        settings.jwt_secret_key.get_secret_value(),
        algorithms=[ALGORITHM],
        issuer=ISSUER,
    )
    assert claims["sub"] == account["id"]


async def account_headers(client: AsyncClient, email: str) -> dict[str, str]:
    """Register a player and return the authorization header for their login."""
    payload = {"email": email, "password": token_urlsafe(24)}
    registered = await client.post("/api/auth/register", json=payload)
    assert registered.status_code == HTTPStatus.CREATED, registered.text
    login = await client.post("/api/auth/login", json=payload)
    assert login.status_code == HTTPStatus.OK, login.text
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


async def test_session_ownership_and_account_request_scope(
    client: AsyncClient, settings: Settings
) -> None:
    """Isolate reads and mutations across accounts and legacy demo tokens."""
    first = await account_headers(client, "first@example.com")
    second = await account_headers(client, "second@example.com")
    assert settings.api_access_key is not None
    demo_token = await client.post(
        AUTH_ENDPOINT, json={"key": settings.api_access_key.get_secret_value()}
    )
    demo = {"Authorization": f"Bearer {demo_token.json()['access_token']}"}
    root = "/api/game/sessions"
    command = {"client_request_id": str(uuid4())}
    owner_session = await client.post(root, headers=first, json=command)
    assert owner_session.status_code == HTTPStatus.CREATED, owner_session.text
    saved_id = owner_session.json()["id"]
    assert (await client.post(root, headers=first, json=command)).json()["id"] == saved_id

    demo_save = await client.post(root, headers=demo, json=command)
    other_save = await client.post(root, headers=second, json=command)
    distinct_owners = 3
    assert len({saved_id, demo_save.json()["id"], other_save.json()["id"]}) == distinct_owners
    path = f"{root}/{saved_id}"
    for headers in (second, demo):
        assert (await client.get(path, headers=headers)).status_code == HTTPStatus.NOT_FOUND
        assert (
            await client.post(f"{path}/advance", headers=headers, json={"revision": 0})
        ).status_code == HTTPStatus.NOT_FOUND
        assert (
            await client.post(
                f"{path}/choices", headers=headers, json={"revision": 0, "choice_id": "demo"}
            )
        ).status_code == HTTPStatus.NOT_FOUND
    assert (await client.get(path, headers=first)).json()["revision"] == 0
    demo_path = f"{root}/{demo_save.json()['id']}"
    assert (await client.get(demo_path, headers=first)).status_code == HTTPStatus.NOT_FOUND


async def test_swagger_describes_authentication(client: AsyncClient) -> None:
    """Describe public authentication and protected game endpoints in Swagger."""
    assert (await client.get("/docs")).status_code == HTTPStatus.OK
    schema = (await client.get("/openapi.json")).json()
    assert schema["components"]["securitySchemes"]["BearerAuth"]["scheme"] == "bearer"
    paths = schema["paths"]
    for path in (AUTH_ENDPOINT, "/api/auth/register", "/api/auth/login"):
        assert "security" not in paths[path]["post"]
    for path, methods in paths.items():
        if path.startswith("/api/game/"):
            for operation in methods.values():
                assert operation["security"] == [{"BearerAuth": []}]
