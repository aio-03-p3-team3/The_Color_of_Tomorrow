"""HTTP fixtures for a migrated game database."""

from collections.abc import AsyncIterator
from pathlib import Path
from secrets import token_urlsafe

import pytest
from httpx2 import ASGITransport, AsyncClient
from pydantic import SecretStr

from app import main
from app.main import app
from app.settings import Settings, get_settings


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
