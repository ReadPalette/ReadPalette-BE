from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey
from sqlalchemy.dialects.mysql import BIGINT, DATETIME, SMALLINT
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, utc_now


class ReadingGoal(Base):
    __tablename__ = "reading_goals"

    __table_args__ = (
        CheckConstraint("year BETWEEN 1900 AND 9998", name="year_range"),
        CheckConstraint("target_count BETWEEN 1 AND 365", name="target_count_range"),
    )

    user_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    year: Mapped[int] = mapped_column(SMALLINT(unsigned=True), primary_key=True)
    target_count: Mapped[int] = mapped_column(SMALLINT(unsigned=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DATETIME(fsp=6), default=utc_now, onupdate=utc_now,
    )
