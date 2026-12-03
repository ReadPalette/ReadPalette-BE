"""create reading sessions table

Revision ID: a614f03c289e
Revises: 40e8be1074c7
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql


revision = "a614f03c289e"
down_revision = "40e8be1074c7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "reading_sessions",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("library_item_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("user_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("request_id", mysql.CHAR(36, charset="ascii", collation="ascii_bin"), nullable=False),
        sa.Column("reading_date", sa.Date(), nullable=False),
        sa.Column("pages_read", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("current_page_after", mysql.INTEGER(unsigned=True), nullable=False),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reading_sessions")),
        sa.ForeignKeyConstraint(
            ["library_item_id", "user_id"],
            ["library_items.id", "library_items.user_id"],
            name="fk_reading_sessions_library_user",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("user_id", "request_id", name="uq_reading_sessions_user_request"),
        sa.CheckConstraint("pages_read BETWEEN 1 AND 2000", name=op.f("ck_reading_sessions_pages_range")),
    )
    op.create_index("ix_reading_sessions_user_date", "reading_sessions", ["user_id", "reading_date"])
    op.create_index("ix_reading_sessions_library_user", "reading_sessions", ["library_item_id", "user_id"])


def downgrade() -> None:
    # MySQL은 FK를 지원하는 인덱스를 먼저 삭제하면 실패할 수 있어 테이블 단위로 제거한다.
    op.drop_table("reading_sessions")
