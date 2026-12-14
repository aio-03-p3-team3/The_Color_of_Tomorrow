"""Scope creation retries to the authenticated account or the legacy demo."""

import sqlalchemy as sa

from alembic import op

revision = "20261216_session_owners"
down_revision = "20261215_scenario_accounts"
branch_labels = None
depends_on = None

TABLE = "visual_novel_sessions"
SQLITE_UNIQUE = {"uq": "uq_%(table_name)s_%(column_0_name)s"}


def upgrade() -> None:
    postgres = op.get_context().dialect.name == "postgresql"
    schema = "game" if postgres else None
    old_unique = f"{TABLE}_client_request_id_key" if postgres else f"uq_{TABLE}_client_request_id"
    # Some pre-Alembic SQLite files use inline uniqueness that batch reflection
    # does not carry forward into the table created by the preceding revision.
    has_old_unique = postgres or any(
        unique["column_names"] == ["client_request_id"]
        for unique in sa.inspect(op.get_bind()).get_unique_constraints(TABLE)
    )
    with op.batch_alter_table(TABLE, schema=schema, naming_convention=SQLITE_UNIQUE) as batch:
        if has_old_unique:
            batch.drop_constraint(old_unique, type_="unique")
        batch.create_unique_constraint(
            "uq_sessions_account_request", ["account_id", "client_request_id"]
        )
    op.create_index(
        "uq_sessions_demo_request", TABLE, ["client_request_id"], unique=True, schema=schema,
        postgresql_where=sa.text("account_id IS NULL"),
        sqlite_where=sa.text("account_id IS NULL"),
    )


def downgrade() -> None:
    postgres = op.get_context().dialect.name == "postgresql"
    schema = "game" if postgres else None
    old_unique = f"{TABLE}_client_request_id_key" if postgres else f"uq_{TABLE}_client_request_id"
    duplicates = op.get_bind().execute(
        sa.text(
            f"SELECT client_request_id FROM {'game.' if postgres else ''}{TABLE} "
            "GROUP BY client_request_id HAVING count(*) > 1 LIMIT 1"
        )
    ).first()
    if duplicates is not None:
        raise RuntimeError("Global request uniqueness cannot be restored while saves share a request ID")
    op.drop_index("uq_sessions_demo_request", table_name=TABLE, schema=schema)
    with op.batch_alter_table(TABLE, schema=schema, naming_convention=SQLITE_UNIQUE) as batch:
        batch.drop_constraint("uq_sessions_account_request", type_="unique")
        batch.create_unique_constraint(old_unique, ["client_request_id"])
