"""create user tags and library tag associations

Revision ID: d9f4a1c7b820
Revises: c82f1a46d730
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "d9f4a1c7b820"
down_revision = "c82f1a46d730"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tags",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("user_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("name", mysql.VARCHAR(50, charset="utf8mb4", collation="utf8mb4_unicode_ci"), nullable=False),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tags")),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_tags_user_id_users"), ondelete="CASCADE"),
        sa.UniqueConstraint("user_id", "name", name="uq_tags_user_name"),
        sa.UniqueConstraint("id", "user_id", name="uq_tags_id_user"),
        mysql_charset="utf8mb4", mysql_collate="utf8mb4_unicode_ci",
    )
    op.create_table(
        "library_item_tags",
        sa.Column("library_item_id", mysql.BIGINT(unsigned=True), autoincrement=False, nullable=False),
        sa.Column("tag_id", mysql.BIGINT(unsigned=True), autoincrement=False, nullable=False),
        sa.Column("user_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.PrimaryKeyConstraint("library_item_id", "tag_id", name=op.f("pk_library_item_tags")),
        sa.ForeignKeyConstraint(
            ["library_item_id", "user_id"], ["library_items.id", "library_items.user_id"],
            name="fk_library_item_tags_library_user", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tag_id", "user_id"], ["tags.id", "tags.user_id"],
            name="fk_library_item_tags_tag_user", ondelete="CASCADE",
        ),
    )
    op.create_index("ix_library_item_tags_tag_user", "library_item_tags", ["tag_id", "user_id"])
    op.create_index("ix_library_item_tags_library_user", "library_item_tags", ["library_item_id", "user_id"])


def downgrade() -> None:
    # Drop the dependent table first. User tag data is lost on downgrade.
    op.drop_table("library_item_tags")
    op.drop_table("tags")
