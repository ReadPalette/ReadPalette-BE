"""Create annual reading goals.

Revision ID: b7e54c8b1a29
Revises: d9f4a1c7b820
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "b7e54c8b1a29"
down_revision = "d9f4a1c7b820"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "reading_goals",
        sa.Column("user_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("year", mysql.SMALLINT(unsigned=True), nullable=False),
        sa.Column("target_count", mysql.SMALLINT(unsigned=True), nullable=False),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("updated_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.PrimaryKeyConstraint("user_id", "year", name=op.f("pk_reading_goals")),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"],
            name=op.f("fk_reading_goals_user_id_users"), ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "year BETWEEN 1900 AND 9998", name=op.f("ck_reading_goals_year_range"),
        ),
        sa.CheckConstraint(
            "target_count BETWEEN 1 AND 365", name=op.f("ck_reading_goals_target_count_range"),
        ),
        mysql_engine="InnoDB",
    )


def downgrade() -> None:
    op.drop_table("reading_goals")
