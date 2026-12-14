"""Account persistence and Argon2id password verification."""

from datetime import UTC, datetime
from functools import cache
from uuid import UUID, uuid4

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Engine

from app.schema import accounts

hasher = PasswordHasher()


@cache
def _dummy_hash() -> str:
    return hasher.hash(str(uuid4()))


def register_account(engine: Engine, email: str, password: str) -> UUID | None:
    """Insert one account, returning None if the normalized email already exists."""
    insert = sqlite_insert if engine.dialect.name == "sqlite" else pg_insert
    account_id = uuid4()
    statement = (
        insert(accounts)
        .values(
            id=account_id,
            email=email,
            password_hash=hasher.hash(password),
            created_at=datetime.now(UTC),
        )
        .on_conflict_do_nothing(index_elements=[accounts.c.email])
        .returning(accounts.c.id)
    )
    with engine.begin() as connection:
        return connection.execute(statement).scalar_one_or_none()


def authenticate(engine: Engine, email: str, password: str) -> UUID | None:
    """Verify the submitted password and refresh outdated hashes after successful login."""
    with engine.connect() as connection:
        account = connection.execute(
            select(accounts.c.id, accounts.c.password_hash).where(accounts.c.email == email)
        ).one_or_none()
    encoded = account.password_hash if account is not None else _dummy_hash()
    try:
        hasher.verify(encoded, password)
    except (InvalidHashError, VerificationError):
        return None
    if account is None:
        return None
    if hasher.check_needs_rehash(encoded):
        replacement = hasher.hash(password)
        with engine.begin() as connection:
            connection.execute(
                update(accounts)
                .where(accounts.c.id == account.id, accounts.c.password_hash == encoded)
                .values(password_hash=replacement)
            )
    return account.id
