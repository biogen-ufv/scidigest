"""Alembic environment. Migrations run programmatically from app.database.init_db()."""
from __future__ import annotations

from alembic import context

from app.database import Base
from app import models  # noqa: F401  (register tables on Base.metadata)

config = context.config
target_metadata = Base.metadata

connection = config.attributes.get("connection")
if connection is None:
    raise RuntimeError("Run migrations through app.database.init_db(), which supplies a connection.")

context.configure(
    connection=connection,
    target_metadata=target_metadata,
    render_as_batch=connection.dialect.name == "sqlite",
)
with context.begin_transaction():
    context.run_migrations()
