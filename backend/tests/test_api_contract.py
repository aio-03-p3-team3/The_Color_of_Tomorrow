"""Regression checks for Swagger, JWT authentication, and the API error body."""

# ruff: noqa: S101
# Pytest rewrites assertions to report test failures.

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from secrets import token_urlsafe
from uuid import uuid4

import jwt
import pytest
from httpx2 import ASGITransport, AsyncClient, Response
from pydantic import SecretStr

from app.api.auth import ALGORITHM, ISSUER, SUBJECT
from app.api.errors import Error
from app.main import app
from app.settings import Settings, get_settings

AUTH_ENDPOINT = "/api/auth/token"
SESSION_PATH = f"/api/game/sessions/{uuid4()}"

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    """Run the in-process HTTP client on asyncio."""
    return "asyncio"


@pytest.fixture
def settings() -> Settings:
    """Provide unique keys independently of the developer's environment."""
    return Settings(
        api_access_key=SecretStr(token_urlsafe(32)),
        jwt_secret_key=SecretStr(token_urlsafe(32)),
        jwt_expire_seconds=900,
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
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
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
    assert_error(
        await client.get(
            SESSION_PATH, headers={"Authorization": f"Bearer {token['access_token']}"}
        ),
        Error.FEATURE_NOT_IMPLEMENTED,
    )
    assert_error(
        await client.get(
            "/api/game/sessions/invalid",
            headers={
                "Authorization": f"Bearer {token['access_token']}",
            },
        ),
        Error.VALIDATION_ERROR,
    )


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


async def test_framework_errors_use_contract(client: AsyncClient) -> None:
    """Unknown routes and unsupported methods use the public JSON envelope."""
    assert_error(await client.get("/api/does-not-exist"), Error.NOT_FOUND)
    wrong_method = await client.post("/api/health")
    assert_error(wrong_method, Error.METHOD_NOT_ALLOWED)
    assert "GET" in wrong_method.headers["Allow"]


async def test_direct_proposals_require_hourly_slots(
    client: AsyncClient, settings: Settings
) -> None:
    """A proposal must have a valid game time and begin on the hour."""
    assert settings.api_access_key is not None
    token = await client.post(
        AUTH_ENDPOINT, json={"key": settings.api_access_key.get_secret_value()}
    )
    headers = {"Authorization": f"Bearer {token.json()['access_token']}"}
    path = f"{SESSION_PATH}/messenger/conversations/{uuid4()}/proposals"
    proposal = {
        "client_request_id": str(uuid4()),
        "proposal": {
            "kind": "direct",
            "starts_at": "2026-12-20T20:30:00",
            "place": "막차 종점",
        },
    }
    assert_error(await client.post(path, headers=headers, json=proposal), Error.VALIDATION_ERROR)

    proposal["proposal"]["starts_at"] = "2026-12-20T20:00:00"
    assert_error(
        await client.post(path, headers=headers, json=proposal), Error.FEATURE_NOT_IMPLEMENTED
    )


async def test_conversation_profile_contract(client: AsyncClient, settings: Settings) -> None:
    """Expose a session-scoped public profile with the common API errors."""
    assert settings.api_access_key is not None
    token = await client.post(
        AUTH_ENDPOINT, json={"key": settings.api_access_key.get_secret_value()}
    )
    headers = {"Authorization": f"Bearer {token.json()['access_token']}"}
    conversations = f"{SESSION_PATH}/messenger/conversations"
    profile = f"{conversations}/{uuid4()}/profile"
    assert_error(await client.get(profile), Error.AUTH_REQUIRED)
    assert_error(await client.get(profile, headers=headers), Error.FEATURE_NOT_IMPLEMENTED)
    assert_error(
        await client.get(f"{conversations}/invalid/profile", headers=headers),
        Error.VALIDATION_ERROR,
    )

    schema = (await client.get("/openapi.json")).json()
    template = "/api/game/sessions/{session_id}/messenger/conversations/{conversation_id}/profile"
    responses = schema["paths"][template]["get"]["responses"]
    assert responses["200"]["content"]["application/json"]["schema"]["$ref"] == (
        "#/components/schemas/ConversationProfileView"
    )
    assert set(responses["404"]["content"]["application/json"]["examples"]) == {
        "SESSION_NOT_FOUND",
        "CONVERSATION_NOT_FOUND",
    }
    models = schema["components"]["schemas"]
    assert set(models["ConversationProfileView"]["properties"]) == {
        "id",
        "name",
        "avatar_url",
        "background_url",
        "music",
    }
    assert set(models["ProfileMusicView"]["properties"]) == {"title", "artist", "audio_url"}


async def test_swagger_describes_security_models_and_expected_errors(client: AsyncClient) -> None:
    """Swagger can render the schema, including errors that share a status code."""
    swagger = await client.get("/docs")
    assert swagger.status_code == HTTPStatus.OK
    assert "/openapi.json" in swagger.text

    schema = (await client.get("/openapi.json")).json()
    assert schema["components"]["securitySchemes"]["BearerAuth"]["scheme"] == "bearer"
    assert "HTTPValidationError" not in schema["components"]["schemas"]

    paths = schema["paths"]
    assert "security" not in paths[AUTH_ENDPOINT]["post"]
    assert "security" not in paths["/api/health"]["get"]
    error_schema = schema["components"]["schemas"]["ErrorBody"]
    assert set(error_schema["required"]) == {"code", "message"}
    assert error_schema["additionalProperties"] is False

    models = schema["components"]["schemas"]
    session = models["SessionView"]
    assert {"game_date", "game_time", "server_now"} <= set(session["required"])
    assert session["properties"]["game_date"]["format"] == "date"
    assert "place" in models["EventView"]["properties"]
    home_notifications = paths["/api/game/sessions/{session_id}/notifications"]["get"]
    assert home_notifications["tags"] == ["홈 알림"]
    assert home_notifications["summary"] == "홈 알림 조회"

    tags = set()
    for path, methods in paths.items():
        if not path.startswith("/api/game/"):
            continue
        for operation in methods.values():
            tags.update(operation["tags"])
            assert operation["security"] == [{"BearerAuth": []}]
            for response_code in ("401", "422", "500", "501", "503"):
                error = operation["responses"][response_code]["content"]["application/json"]
                assert error["schema"]["$ref"] == "#/components/schemas/ErrorBody"
    assert tags == {
        "게임 세션·홈",
        "메신저",
        "약속",
        "데이트 도우미",
        "캘린더",
        "SNS",
        "홈 알림",
        "취침·날짜 진행",
        "사건 참여",
        "최종 에피소드·엔딩",
    }

    choice = paths["/api/game/sessions/{session_id}/events/{event_id}/choice"]["post"]["responses"]
    assert set(choice["422"]["content"]["application/json"]["examples"]) == {
        "VALIDATION_ERROR",
        "INVALID_CHOICE",
    }
    assert set(choice["503"]["content"]["application/json"]["examples"]) == {
        "AUTH_NOT_CONFIGURED",
        "SERVICE_UNAVAILABLE",
    }
