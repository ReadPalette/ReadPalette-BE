from datetime import date, datetime

from sqlalchemy import (
    CheckConstraint,
    Date,
    ForeignKeyConstraint,
    Index,
    UniqueConstraint,
)
from sqlalchemy.dialects.mysql import BIGINT, CHAR, DATETIME, INTEGER
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, utc_now


class ReadingSession(Base):
    __tablename__ = "reading_sessions"

    __table_args__ = (
        ForeignKeyConstraint(
            ["library_item_id", "user_id"],
            ["library_items.id", "library_items.user_id"],
            name="fk_reading_sessions_library_user",
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "user_id", "request_id",
            name="uq_reading_sessions_user_request",
        ),
        CheckConstraint(
            "pages_read BETWEEN 1 AND 2000",
            name="pages_range",
        ),
        Index("ix_reading_sessions_user_date", "user_id", "reading_date"),
        Index("ix_reading_sessions_library_user", "library_item_id", "user_id"),
    )

    id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), primary_key=True, autoincrement=True,
    )
    library_item_id: Mapped[int] = mapped_column(BIGINT(unsigned=True), nullable=False)
    user_id: Mapped[int] = mapped_column(BIGINT(unsigned=True), nullable=False)
    request_id: Mapped[str] = mapped_column(
        CHAR(36, charset="ascii", collation="ascii_bin"), nullable=False,
    )
    reading_date: Mapped[date] = mapped_column(Date, nullable=False)
    pages_read: Mapped[int] = mapped_column(INTEGER(unsigned=True), nullable=False)
    current_page_after: Mapped[int] = mapped_column(INTEGER(unsigned=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DATETIME(fsp=6), default=utc_now, nullable=False,
    )
