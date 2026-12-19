"""Supported competitions. Adding a competition = adding an entry here (and to competitions.json overrides).

`provider_ref` is the path segment the provider uses. `season_start` is (month, day) of the first
competitive match window for the season that contains today's date; ingestion walks month by month from it.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path


@dataclass(frozen=True)
class CompetitionDef:
    key: str
    sport: str  # nba | football
    name: str
    country: str | None
    kind: str  # league | cup
    provider: str
    provider_ref: str
    season_start: tuple[int, int]
    aliases: tuple[str, ...] = field(default_factory=tuple)


COMPETITIONS: list[CompetitionDef] = [
    CompetitionDef("nba", "nba", "NBA", "USA", "league", "espn", "basketball/nba", (10, 1), ("nba", "basketball")),
    CompetitionDef("por.1", "football", "Liga Portugal Betclic", "Portugal", "league", "espn", "soccer/por.1", (8, 1),
                   ("liga portugal", "primeira liga", "liga betclic", "portuguese league")),
    CompetitionDef("eng.1", "football", "Premier League", "England", "league", "espn", "soccer/eng.1", (8, 1),
                   ("premier league", "epl", "english premier league")),
    CompetitionDef("esp.1", "football", "La Liga", "Spain", "league", "espn", "soccer/esp.1", (8, 1), ("la liga", "laliga", "spanish league")),
    CompetitionDef("ger.1", "football", "Bundesliga", "Germany", "league", "espn", "soccer/ger.1", (8, 1), ("bundesliga",)),
    CompetitionDef("ita.1", "football", "Serie A", "Italy", "league", "espn", "soccer/ita.1", (8, 1), ("serie a", "italian league")),
    CompetitionDef("fra.1", "football", "Ligue 1", "France", "league", "espn", "soccer/fra.1", (8, 1), ("ligue 1", "french league")),
    CompetitionDef("uefa.champions", "football", "UEFA Champions League", None, "cup", "espn", "soccer/uefa.champions", (7, 1),
                   ("champions league", "ucl", "uefa champions league")),
    CompetitionDef("uefa.europa", "football", "UEFA Europa League", None, "cup", "espn", "soccer/uefa.europa", (7, 1),
                   ("europa league", "uel")),
    CompetitionDef("uefa.europa.conf", "football", "UEFA Conference League", None, "cup", "espn", "soccer/uefa.europa.conf", (7, 1),
                   ("conference league", "uecl")),
]

_OVERRIDES = Path(__file__).resolve().parent.parent / "competitions.json"
if _OVERRIDES.exists():  # optional extension point: extra competitions without code changes
    for raw in json.loads(_OVERRIDES.read_text(encoding="utf-8")):
        raw["season_start"] = tuple(raw["season_start"])
        raw["aliases"] = tuple(raw.get("aliases", ()))
        COMPETITIONS.append(CompetitionDef(**raw))

BY_KEY = {c.key: c for c in COMPETITIONS}


def football_keys() -> list[str]:
    return [c.key for c in COMPETITIONS if c.sport == "football"]


def season_start_date(c: CompetitionDef, today: date | None = None) -> date:
    today = today or date.today()
    m, d = c.season_start
    start = date(today.year, m, d)
    return start if start <= today else date(today.year - 1, m, d)


def as_dict(c: CompetitionDef) -> dict:
    return asdict(c)
