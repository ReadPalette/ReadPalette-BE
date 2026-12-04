from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKeyConstraint, Index, Text
from sqlalchemy.dialects.mysql import BIGINT, DATETIME, INTEGER
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, utc_now


class ReadingNote(Base):
    __tablename__ = "reading_notes"
    __table_args__ = (
        ForeignKeyConstraint(
            ["library_item_id", "user_id"], ["library_items.id", "library_items.user_id"],
            name="fk_reading_notes_library_user", ondelete="CASCADE",
        ),
        CheckConstraint("page IS NULL OR page >= 1", name="page_range"),
        Index("ix_reading_notes_library_user_created_id", "library_item_id", "user_id", "created_at", "id"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    library_item_id: Mapped[int] = mapped_column(BIGINT(unsigned=True))
    user_id: Mapped[int] = mapped_column(BIGINT(unsigned=True))
    text: Mapped[str] = mapped_column(Text)
    page: Mapped[int | None] = mapped_column(INTEGER(unsigned=True))
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), default=utc_now, onupdate=utc_now)
