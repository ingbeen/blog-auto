from dataclasses import dataclass
from datetime import date
from typing import Literal, get_args

DateKind = Literal["holiday", "festival", "release", "seasonal"]
MoneyKind = Literal["policy", "economy", "finance", "realestate"]
SeasonKind = Literal[DateKind, MoneyKind]
MONEY_KINDS: frozenset[SeasonKind] = frozenset(get_args(MoneyKind))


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
