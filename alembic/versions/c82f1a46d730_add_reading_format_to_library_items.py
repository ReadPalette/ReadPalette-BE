"""add reading format to library items

Revision ID: c82f1a46d730
Revises: a614f03c289e
"""
from alembic import op
import sqlalchemy as sa

revision = "c82f1a46d730"
down_revision = "a614f03c289e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "library_items",
        sa.Column(
            "reading_format",
            sa.Enum("PAPER", "EBOOK", "AUDIOBOOK", name="reading_format"),
            nullable=True,
        ),
    )


def downgrade() -> None:
    # 이 컬럼의 사용자 독서 형태 데이터는 downgrade 시 삭제된다.
    op.drop_column("library_items", "reading_format")
