"""Validation rules for incoming provider data. Rows failing a rule are rejected and counted, never 'fixed'."""
from __future__ import annotations

from datetime import datetime, timedelta

from ..providers.base import EventDTO, PlayerLineDTO, TeamLineDTO

NBA_BOUNDS = {"points": (0, 110), "rebounds": (0, 40), "assists": (0, 35), "steals": (0, 15), "blocks": (0, 20), "turnovers": (0, 20),
              "threes_made": (0, 20), "fgm": (0, 40), "ftm": (0, 35), "fouls": (0, 6)}
FOOTBALL_TEAM_BOUNDS = {"corners": (0, 30), "shots": (0, 60), "shots_on_target": (0, 35), "fouls": (0, 45), "yellow_cards": (0, 12),
                        "red_cards": (0, 5), "possession": (0, 100), "offsides": (0, 20), "saves": (0, 25), "passes": (0, 1400)}


class ValidationError(ValueError):
    pass


def event(e: EventDTO) -> None:
    if not e.ref or not e.home.ref or not e.away.ref:
        raise ValidationError("missing identifiers")
    if e.home.ref == e.away.ref:
        raise ValidationError("home and away team are identical")
    now = datetime.utcnow()
    if not (datetime(2000, 1, 1) < e.start_time < now + timedelta(days=400)):
        raise ValidationError(f"implausible start time {e.start_time}")
    for s in (e.home_score, e.away_score):
        if s is not None and not (0 <= s <= 250):
            raise ValidationError(f"implausible score {s}")
    if e.status == "final" and (e.home_score is None or e.away_score is None):
        raise ValidationError("final event without score")


def player_line(p: PlayerLineDTO, sport: str) -> None:
    if not p.player.ref or p.player.ref == "None":
        raise ValidationError("player without id")
    if sport == "nba" and not p.did_not_play:
        if p.minutes is not None and not (0 <= p.minutes <= 70):
            raise ValidationError(f"minutes out of range: {p.minutes}")
        for k, (lo, hi) in NBA_BOUNDS.items():
            v = p.nba.get(k)
            if v is not None and not (lo <= v <= hi):
                raise ValidationError(f"{k}={v} out of range")
        if p.nba.get("fgm") is not None and p.nba.get("fga") is not None and p.nba["fgm"] > p.nba["fga"]:
            raise ValidationError("fgm > fga")


def team_line(t: TeamLineDTO, sport: str) -> None:
    if sport == "football":
        for k, (lo, hi) in FOOTBALL_TEAM_BOUNDS.items():
            v = t.stats.get(k)
            if v is not None and not (lo <= v <= hi):
                raise ValidationError(f"{k}={v} out of range")
        sot, sh = t.stats.get("shots_on_target"), t.stats.get("shots")
        if sot is not None and sh is not None and sot > sh:
            raise ValidationError("shots on target exceed shots")
