"""Cron expressions in the clock of this computer: which minute comes next.

Five fields: minute, hour, day of month, month, day of week (0 and 7 are Sunday).
Lists, ranges, steps and English names work as in cron. When both day fields are
restricted, a day that matches either one counts.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from functools import lru_cache

_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_WEEKDAYS = ("sun", "mon", "tue", "wed", "thu", "fri", "sat")
_FIELDS = (
    ("minute", 0, 59, {}),
    ("hour", 0, 23, {}),
    ("day of month", 1, 31, {}),
    ("month", 1, 12, {name: number for number, name in enumerate(_MONTHS, 1)}),
    ("day of week", 0, 7, {name: number for number, name in enumerate(_WEEKDAYS)}),
)
# February 29 can be eight years away.
_HORIZON_DAYS = 8 * 366 + 1


@dataclass(frozen=True)
class CronSchedule:
    minutes: frozenset[int]
    hours: frozenset[int]
    days: frozenset[int]
    months: frozenset[int]
    weekdays: frozenset[int]
    every_hour: bool
    any_day: bool
    any_weekday: bool

    def next_after(self, now: float) -> float | None:
        """The first matching minute after ``now``, or None when no date ever matches."""
        today = datetime.fromtimestamp(now).date()
        for offset in range(_HORIZON_DAYS):
            day = today + timedelta(days=offset)
            if self._matches(day):
                later = [stamp for stamp in self._times(day) if stamp > now]
                if later:
                    return min(later)
        return None

    def _matches(self, day: date) -> bool:
        if day.month not in self.months:
            return False
        by_date, by_weekday = day.day in self.days, day.isoweekday() % 7 in self.weekdays
        if self.any_day or self.any_weekday:
            return by_date and by_weekday
        return by_date or by_weekday

    def _times(self, day: date) -> list[float]:
        # A time that the clock skips in spring comes as much later as it skipped. In autumn an
        # hour happens twice: a job for that hour runs once, one for every hour in both.
        folds = (0, 1) if self.every_hour else (0,)
        return [
            datetime.combine(day, time(hour, minute, fold=fold)).timestamp()
            for hour in self.hours for minute in self.minutes for fold in folds
        ]


@lru_cache(maxsize=256)
def parse_cron(expression: str) -> CronSchedule:
    parts = expression.lower().split()
    if len(parts) != len(_FIELDS):
        raise ValueError("a cron expression has five fields: minute hour day-of-month month day-of-week")
    values = [
        _field(text, name, low, high, names)
        for text, (name, low, high, names) in zip(parts, _FIELDS, strict=True)
    ]
    return CronSchedule(
        *values[:4],
        weekdays=frozenset(value % 7 for value in values[4]),
        every_hour=parts[1].startswith("*"),
        any_day=parts[2].startswith("*"),
        any_weekday=parts[4].startswith("*"),
    )


def _field(text: str, name: str, low: int, high: int, names: dict[str, int]) -> frozenset[int]:
    def number(value: str) -> int:
        if value in names:
            return names[value]
        if not (value.isascii() and value.isdigit()) or not low <= int(value) <= high:
            raise ValueError(f"cron {name}: {value!r} is not between {low} and {high}")
        return int(value)

    found: set[int] = set()
    for item in text.split(","):
        span, slash, step_text = item.partition("/")
        step = 1
        if slash:
            if not (step_text.isascii() and step_text.isdigit()) or int(step_text) < 1:
                raise ValueError(f"cron {name}: {step_text!r} is not a step")
            step = int(step_text)
        first, dash, last = span.partition("-")
        if span == "*":
            start, end = low, high
        elif dash:
            start, end = number(first), number(last)
            if start > end:
                raise ValueError(f"cron {name}: the range {span!r} runs backwards")
        else:
            start = number(first)
            end = high if slash else start
        found.update(range(start, end + 1, step))
    return frozenset(found)
