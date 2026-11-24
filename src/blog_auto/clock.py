from datetime import datetime
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")


def now_kst() -> datetime:
    return datetime.now(KST)


def iso(moment: datetime) -> str:
    if moment.tzinfo is None:
        raise ValueError("시각에 시간대가 없습니다 — KST 시각을 넘기세요")
    return moment.astimezone(KST).isoformat(timespec="seconds")
