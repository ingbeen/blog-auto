"""조용한 시간 — 그 시각이면 알림을 무음(`disable_notification`)으로 보낸다. 대기열은 두지 않는다 (D81, DESIGN §7.8)."""

from dataclasses import dataclass
from datetime import datetime, time

import holidays

from blog_auto.clock import KST
from blog_auto.config import NotifyConfig

SATURDAY = 5
WEEKDAY_NAMES = ("월", "화", "수", "목", "금", "토", "일")


@dataclass(frozen=True)
class QuietWindow:
    day_kind: str  # 평일 · 토요일 · 일요일 · 공휴일(이름)
    start: time
    end: time
    quiet: bool

    def describe(self) -> str:
        state = "무음" if self.quiet else "소리 있음"
        return f"{state} — {self.day_kind} 무음 구간 {self.start:%H:%M} ~ {self.end:%H:%M}"


def quiet_window(moment: datetime, config: NotifyConfig) -> QuietWindow:
    """토 · 일 · 공휴일은 weekend_quiet, 그 밖은 weekday_quiet. 구간은 시작 포함 · 끝 제외, 날짜 · 시각은 KST."""
    if moment.tzinfo is None:
        raise ValueError("시각에 시간대가 없습니다 — KST 시각을 넘기세요")
    local = moment.astimezone(KST)
    day = local.date()
    holiday = holidays.country_holidays(config.holidays_country, years=day.year).get(day)
    if local.weekday() >= SATURDAY:
        day_kind, (start, end) = f"{WEEKDAY_NAMES[local.weekday()]}요일", config.weekend_quiet
    elif holiday is not None:
        day_kind, (start, end) = f"공휴일({holiday})", config.weekend_quiet
    else:
        day_kind, (start, end) = "평일", config.weekday_quiet
    return QuietWindow(day_kind=day_kind, start=start, end=end, quiet=start <= local.time() < end)
