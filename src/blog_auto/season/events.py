from dataclasses import dataclass
from datetime import date
from typing import Literal

SeasonKind = Literal["holiday", "festival", "release", "seasonal"]


class SeasonSourceError(Exception):
    pass


@dataclass(frozen=True)
class SeasonEvent:
    kind: SeasonKind
    name: str
    start: date
    end: date
    detail: str
    source: str
