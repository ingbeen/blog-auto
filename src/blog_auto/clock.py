"""한국 시각 — DB · 실행 로그 · 호출 상한의 날짜 경계는 모두 KST 다 (DESIGN §6.1, D76)."""

from datetime import datetime
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")


def now_kst() -> datetime:
    return datetime.now(KST)


def iso(moment: datetime) -> str:
    # 같은 오프셋(+09:00) 문자열이어야 DB 에서 문자열 비교로 기간을 자를 수 있음
    if moment.tzinfo is None:
        raise ValueError("시각에 시간대가 없습니다 — KST 시각을 넘기세요")
    return moment.astimezone(KST).isoformat(timespec="seconds")
