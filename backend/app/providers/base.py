"""Provider-neutral DTOs and interfaces. Ingestion only ever sees these types, so a provider can be
swapped (ESPN -> Sportradar, BALLDONTLIE, API-Football...) without touching storage or analytics."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime


class ProviderUnavailable(RuntimeError):
    """Raised when a provider cannot serve a request (missing key, unsupported competition, outage)."""


@dataclass
class TeamDTO:
    ref: str
    name: str
    short_name: str | None = None
    abbreviation: str | None = None
    logo: str | None = None
    color: str | None = None


@dataclass
class EventDTO:
    ref: str
    start_time: datetime  # UTC naive
    status: str  # scheduled | live | final | postponed | canceled
    status_detail: str | None
    season_year: int | None
    season_label: str | None
    season_type: str  # regular | playoffs | play-in | preseason | cup
    home: TeamDTO
    away: TeamDTO
    home_score: int | None
    away_score: int | None
    venue: str | None = None
    neutral_site: bool = False


@dataclass
class PlayerDTO:
    ref: str
    name: str
    position: str | None = None
    headshot: str | None = None
    jersey: str | None = None


@dataclass
class PlayerLineDTO:
    player: PlayerDTO
    team_ref: str
    starter: bool
    did_not_play: bool
    dnp_reason: str | None
    minutes: float | None
    nba: dict[str, int | None] = field(default_factory=dict)  # typed NBA columns
    stats: dict[str, float] = field(default_factory=dict)  # sport-agnostic extra stats


@dataclass
class TeamLineDTO:
    team_ref: str
    is_home: bool
    score: int | None
    stats: dict[str, float]
    formation: str | None = None


@dataclass
class OddsDTO:
    bookmaker: str
    market: str  # moneyline | 1x2 | total | spread
    selection: str  # home | away | draw | over | under
    phase: str  # open | latest
    price_american: float | None
    price_decimal: float
    line: float | None = None
    subject_key: str = "m"


@dataclass
class InjuryDTO:
    player: PlayerDTO
    team_ref: str | None
    status: str
    detail: str | None
    reported_at: datetime


@dataclass
class EventDetailDTO:
    event: EventDTO
    team_lines: list[TeamLineDTO]
    player_lines: list[PlayerLineDTO]
    odds: list[OddsDTO]
    injuries: list[InjuryDTO]
    referee: str | None = None


class SportsDataProvider(ABC):
    key: str
    name: str
    requires_key: bool = False

    @abstractmethod
    def is_configured(self) -> bool: ...

    @abstractmethod
    def supports(self, competition_key: str) -> bool: ...

    @abstractmethod
    async def list_events(self, competition_key: str, provider_ref: str, year: int, month: int) -> list[EventDTO]: ...

    @abstractmethod
    async def event_detail(self, competition_key: str, provider_ref: str, event_ref: str, immutable: bool) -> EventDetailDTO: ...

    async def current_injuries(self, competition_key: str, provider_ref: str) -> list[InjuryDTO]:
        raise ProviderUnavailable(f"{self.key} has no injury feed for {competition_key}")


class MarketDataProvider(ABC):
    key: str
    name: str
    requires_key: bool = True

    @abstractmethod
    def is_configured(self) -> bool: ...

    @abstractmethod
    async def event_odds(self, sport: str, competition_key: str, home: str, away: str, start: datetime) -> list[OddsDTO]: ...


def american_to_decimal(a: float) -> float:
    return 1 + (a / 100.0 if a > 0 else 100.0 / abs(a))


def parse_american(v) -> float | None:
    if v is None:
        return None
    s = str(v).strip().upper()
    if s in ("EVEN", "EV"):
        return 100.0
    try:
        f = float(s.replace("+", ""))
    except ValueError:
        return None
    if f == 0 or abs(f) < 100:
        return None  # not a valid American price
    return f
