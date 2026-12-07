import calendar
from datetime import date

MONTHS_IN_YEAR = 12
LAST_YEAR_MONTH_OFFSETS = (-13, -12, -11)


def month_first(day: date) -> date:
    return day.replace(day=1)


def month_last(day: date) -> date:
    return day.replace(day=calendar.monthrange(day.year, day.month)[1])


def add_months(day: date, months: int) -> date:
    index = day.year * MONTHS_IN_YEAR + (day.month - 1) + months
    return date(index // MONTHS_IN_YEAR, index % MONTHS_IN_YEAR + 1, 1)


def last_year_months(day: date) -> tuple[date, ...]:
    return tuple(add_months(day, offset) for offset in LAST_YEAR_MONTH_OFFSETS)


def month_label(day: date) -> str:
    return f"{day:%Y-%m}"


def from_month_label(label: str) -> date:
    try:
        return date.fromisoformat(f"{label}-01")
    except ValueError as exc:
        raise RuntimeError(f"내부 불변조건 위반: 「YYYY-MM」 꼴이 아닌 달 ({label!r})") from exc
