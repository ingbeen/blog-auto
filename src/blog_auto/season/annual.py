import tomllib
from datetime import date
from pathlib import Path
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from blog_auto.season.events import SeasonEvent, SeasonKind, SeasonSourceError

SOURCE = "연례 행사표"
END_UNKNOWN = "끝 날짜 미확인"


class AnnualEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)

    key: Annotated[str, Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")]
    name: Annotated[str, Field(min_length=1)]
    kind: SeasonKind
    start: date
    end: date | None = None
    where: str = ""
    source: Annotated[str, Field(pattern=r"^https://\S+$")]
    checked: date

    @model_validator(mode="after")
    def _check_end(self) -> Self:
        if self.end is not None and self.end < self.start:
            raise ValueError(f"끝({self.end})이 시작({self.start})보다 앞입니다")
        return self


class AnnualTable(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    events: list[AnnualEvent]

    @model_validator(mode="after")
    def _check_one_per_year(self) -> Self:
        seen: set[tuple[str, int]] = set()
        repeated: list[str] = []
        for event in self.events:
            slot = (event.key, event.start.year)
            if slot in seen:
                repeated.append(f"{event.key} {event.start.year}")
            seen.add(slot)
        if repeated:
            raise ValueError(f"같은 키가 같은 해에 두 줄 있습니다: {', '.join(repeated)}")
        return self


def load_annual(path: Path) -> list[SeasonEvent]:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise SeasonSourceError(f"연례 행사표를 읽지 못했습니다: {path}\n→ {exc}") from exc
    try:
        table = AnnualTable.model_validate(data)
    except ValidationError as exc:
        problems = [
            f"- {'.'.join(str(part) for part in error['loc']) or '파일 전체'}: {error['msg']}"
            for error in exc.errors(include_url=False, include_input=False)
        ]
        raise SeasonSourceError(
            "\n".join([f"연례 행사표의 값이 올바르지 않습니다: {path}", *problems, "→ 위 위치를 고치세요"])
        ) from exc
    return [_event(event) for event in table.events]


def _event(event: AnnualEvent) -> SeasonEvent:
    detail = " · ".join(part for part in (event.where, "" if event.end else END_UNKNOWN) if part)
    return SeasonEvent(
        event.kind, event.name, event.start, event.end or event.start, detail, f"{SOURCE} {event.source}"
    )
