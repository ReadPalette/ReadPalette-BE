from datetime import datetime

from sqlalchemy import ForeignKey, ForeignKeyConstraint, Index, UniqueConstraint
from sqlalchemy.dialects.mysql import BIGINT, DATETIME, VARCHAR
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, utc_now


class Tag(Base):
    __tablename__ = "tags"
    __table_args__ = (
        UniqueConstraint("user_id", "name", name="uq_tags_user_name"),
        UniqueConstraint("id", "user_id", name="uq_tags_id_user"),
        {"mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False,
    )
    name: Mapped[str] = mapped_column(VARCHAR(50, charset="utf8mb4", collation="utf8mb4_unicode_ci"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), default=utc_now, nullable=False)


class LibraryItemTag(Base):
    __tablename__ = "library_item_tags"
    __table_args__ = (
        ForeignKeyConstraint(
            ["library_item_id", "user_id"], ["library_items.id", "library_items.user_id"],
            name="fk_library_item_tags_library_user", ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tag_id", "user_id"], ["tags.id", "tags.user_id"],
            name="fk_library_item_tags_tag_user", ondelete="CASCADE",
        ),
        Index("ix_library_item_tags_tag_user", "tag_id", "user_id"),
        Index("ix_library_item_tags_library_user", "library_item_id", "user_id"),
    )

    library_item_id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=False)
    tag_id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=False)
    user_id: Mapped[int] = mapped_column(BIGINT(unsigned=True), nullable=False)
