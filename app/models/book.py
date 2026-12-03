from datetime import datetime

from sqlalchemy import CheckConstraint, String
from sqlalchemy.dialects.mysql import BIGINT, DATETIME
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, utc_now


class Book(Base):
    __tablename__ = "books"

    __table_args__ = (
        CheckConstraint(
            "yes24_item_id > 0",
            name="positive_item_id",
        ),
    )

    id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        primary_key=True,
        autoincrement=True,
    )

    yes24_item_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        unique=True,
        nullable=False,
    )

    isbn13: Mapped[str | None] = mapped_column(
        String(13),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DATETIME(fsp=6),
        default=utc_now,
        nullable=False,
    )