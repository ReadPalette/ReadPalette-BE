from datetime import datetime
from decimal import Decimal
from enum import Enum

from sqlalchemy import (
    and_,
    CheckConstraint,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Numeric,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.mysql import (
    BIGINT,
    DATETIME,
    INTEGER,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, utc_now
from app.models.tag import LibraryItemTag, Tag


class ReadingStatus(str, Enum):
    WANT_TO_READ = "WANT_TO_READ"
    READING = "READING"
    COMPLETED = "COMPLETED"


class ReadingFormat(str, Enum):
    PAPER = "PAPER"
    EBOOK = "EBOOK"
    AUDIOBOOK = "AUDIOBOOK"


class LibraryItem(Base):
    __tablename__ = "library_items"

    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "book_id",
            name="uq_library_items_user_book",
        ),

        UniqueConstraint(
            "id",
            "user_id",
            name="uq_library_items_id_user",
        ),

        Index(
            "ix_library_items_user_status_updated",
            "user_id",
            "status",
            "updated_at",
            "id",
        ),

        Index(
            "ix_library_items_user_status_finished",
            "user_id",
            "status",
            "finished_at",
        ),

        CheckConstraint(
            "rating IS NULL OR "
            "(rating BETWEEN 0.5 AND 5.0 "
            "AND MOD(rating * 10, 5) = 0)",
            name="rating_range",
        ),

        CheckConstraint(
            "("
            "status = 'WANT_TO_READ' "
            "AND current_page = 0 "
            "AND started_at IS NULL "
            "AND finished_at IS NULL"
            ") OR ("
            "status = 'READING' "
            "AND started_at IS NOT NULL "
            "AND finished_at IS NULL"
            ") OR ("
            "status = 'COMPLETED' "
            "AND started_at IS NOT NULL "
            "AND finished_at IS NOT NULL "
            "AND finished_at >= started_at"
            ")",
            name="status_dates",
        ),
    )

    id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        primary_key=True,
        autoincrement=True,
    )

    user_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey(
            "users.id",
            ondelete="CASCADE",
        ),
        nullable=False,
    )

    book_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey(
            "books.id",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    status: Mapped[ReadingStatus] = mapped_column(
        SAEnum(
            ReadingStatus,
            name="reading_status",
            native_enum=True,
            validate_strings=True,
        ),
        default=ReadingStatus.WANT_TO_READ,
        server_default="WANT_TO_READ",
        nullable=False,
    )

    reading_format: Mapped[ReadingFormat | None] = mapped_column(
        SAEnum(
            ReadingFormat,
            name="reading_format",
            native_enum=True,
            validate_strings=True,
        ),
        nullable=True,
    )

    # Explicitly eager-loaded by library CRUD. No async lazy-loading in serialization.
    tags: Mapped[list[Tag]] = relationship(
        Tag,
        secondary=LibraryItemTag.__table__,
        primaryjoin=lambda: and_(LibraryItem.id == LibraryItemTag.library_item_id, LibraryItem.user_id == LibraryItemTag.user_id),
        secondaryjoin=lambda: and_(Tag.id == LibraryItemTag.tag_id, Tag.user_id == LibraryItemTag.user_id),
        order_by=lambda: (Tag.name, Tag.id),
        viewonly=True,
        lazy="raise",
    )

    current_page: Mapped[int] = mapped_column(
        INTEGER(unsigned=True),
        default=0,
        server_default="0",
        nullable=False,
    )

    rating: Mapped[Decimal | None] = mapped_column(
        Numeric(2, 1),
        nullable=True,
    )

    review: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    started_at: Mapped[datetime | None] = mapped_column(
        DATETIME(fsp=6),
        nullable=True,
    )

    finished_at: Mapped[datetime | None] = mapped_column(
        DATETIME(fsp=6),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DATETIME(fsp=6),
        default=utc_now,
        nullable=False,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DATETIME(fsp=6),
        default=utc_now,
        onupdate=utc_now,
        nullable=False,
    )