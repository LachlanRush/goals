"""Dates. A day starts at 04:00 local time, so ticking something off after midnight still counts for the evening
it belongs to. Weeks start on Monday."""
from __future__ import annotations

from datetime import date, datetime, timedelta

DAY_STARTS_HOUR = 4
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def today(now: datetime | None = None) -> date:
    now = now or datetime.now()
    return (now - timedelta(hours=DAY_STARTS_HOUR)).date()


def minute(now: datetime | None = None) -> int:
    """Minutes since today's midnight; past 1440 until the day ends at 04:00."""
    now = now or datetime.now()
    d = today(now)
    return round((now - datetime(d.year, d.month, d.day)).total_seconds() // 60)


def week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


def week_dates(start: date) -> list[date]:
    return [start + timedelta(days=i) for i in range(7)]


def day_key(d: date) -> str:
    return DAYS[d.weekday()]


def parse_days(text: str | None) -> list[str]:
    """'mon,wed,fri' -> ['mon', 'wed', 'fri'], in week order, unknown names dropped."""
    picked = {t.strip().lower()[:3] for t in (text or "").split(",")}
    return [k for k in DAYS if k in picked]


def join_days(days: list[str]) -> str:
    return ",".join(parse_days(",".join(days)))
