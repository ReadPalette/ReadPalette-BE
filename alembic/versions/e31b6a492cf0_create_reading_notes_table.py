"""Create reading notes.

Revision ID: e31b6a492cf0
Revises: b7e54c8b1a29
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "e31b6a492cf0"
down_revision = "b7e54c8b1a29"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "reading_notes",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("library_item_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("user_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("page", mysql.INTEGER(unsigned=True), nullable=True),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("updated_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reading_notes")),
        sa.ForeignKeyConstraint(
            ["library_item_id", "user_id"], ["library_items.id", "library_items.user_id"],
            name="fk_reading_notes_library_user", ondelete="CASCADE",
        ),
        sa.CheckConstraint("page IS NULL OR page >= 1", name=op.f("ck_reading_notes_page_range")),
        sa.Index("ix_reading_notes_library_user_created_id", "library_item_id", "user_id", "created_at", "id"),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
    )


def downgrade() -> None:
    op.drop_table("reading_notes")
