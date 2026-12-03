from calendar import monthrange
from datetime import date, datetime, timedelta, timezone

# Application KST convention, consistent with reading-session dates.
KST = timezone(timedelta(hours=9))
TIMEZONE_NAME = "Asia/Seoul"


def today_kst() -> date:
    return datetime.now(KST).date()


def utc_midnight(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=KST).astimezone(timezone.utc).replace(tzinfo=None)


def period_bounds(year: int, month: int | None = None) -> tuple[datetime, datetime]:
    if not 1900 <= year <= 9998 or (month is not None and not 1 <= month <= 12):
        raise ValueError("Invalid statistics period")
    if month is None:
        first, after = date(year, 1, 1), date(year + 1, 1, 1)
    else:
        first = date(year, month, 1)
        after = date(year + (month == 12), 1 if month == 12 else month + 1, 1)
    return utc_midnight(first), utc_midnight(after)


def daily_buckets(year: int, month: int) -> list[tuple[datetime, datetime]]:
    first = date(year, month, 1)
    return [(utc_midnight(first + timedelta(days=i)), utc_midnight(first + timedelta(days=i + 1)))
            for i in range(monthrange(year, month)[1])]


def monthly_buckets(year: int) -> list[tuple[datetime, datetime]]:
    return [period_bounds(year, month) for month in range(1, 13)]
