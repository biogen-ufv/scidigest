"""Double opt-in: subscriptions.is_confirmed / confirmed_at.

Subscriptions that already exist are marked as confirmed (their owners have been
receiving e-mails); new rows default to unconfirmed.

Revision ID: 0002_email_confirmation
Revises: 0001_baseline
"""
from alembic import op
import sqlalchemy as sa

revision = "0002_email_confirmation"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    columns = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("subscriptions")}
    with op.batch_alter_table("subscriptions") as batch:
        if "is_confirmed" not in columns:
            batch.add_column(
                sa.Column("is_confirmed", sa.Boolean(), nullable=False, server_default=sa.true())
            )
        if "confirmed_at" not in columns:
            batch.add_column(sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True))
    if "is_confirmed" not in columns:
        op.execute(sa.text("UPDATE subscriptions SET confirmed_at = created_at WHERE confirmed_at IS NULL"))
        with op.batch_alter_table("subscriptions") as batch:
            batch.alter_column("is_confirmed", server_default=sa.false())


def downgrade() -> None:
    with op.batch_alter_table("subscriptions") as batch:
        batch.drop_column("confirmed_at")
        batch.drop_column("is_confirmed")
