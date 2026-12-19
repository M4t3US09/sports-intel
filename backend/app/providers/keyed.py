"""Adapters for providers that require credentials. They are complete against the providers' published
API shapes but have NOT been exercised end-to-end here because no keys are configured. Each one reports
`is_configured() == False` until its key is present, and the platform shows it as "awaiting credentials".
"""
from __future__ import annotations

from datetime import datetime

from ..config import get_settings
from .base import (EventDetailDTO, EventDTO, MarketDataProvider, OddsDTO, PlayerDTO, PlayerLineDTO, ProviderUnavailable,
                   SportsDataProvider, TeamDTO, american_to_decimal)
from .http import ResilientClient


class BallDontLieProvider(SportsDataProvider):
    """https://api.balldontlie.io/v1 — NBA games and box scores. Header: Authorization: <key>."""
    key = "balldontlie"
    name = "BALLDONTLIE"
    requires_key = True
    BASE = "https://api.balldontlie.io/v1"

    def __init__(self, client: ResilientClient | None = None):
        self.client = client

    def is_configured(self) -> bool:
        return bool(get_settings().balldontlie_api_key)

    def supports(self, competition_key: str) -> bool:
        return competition_key == "nba"

    def _check(self):
        if not self.is_configured():
            raise ProviderUnavailable("BALLDONTLIE_API_KEY not set")

    async def list_events(self, competition_key, provider_ref, year, month, **_) -> list[EventDTO]:
        self._check()
        start, end = f"{year}-{month:02d}-01", f"{year}-{month:02d}-31"
        out, cursor = [], None
        while True:
            params = {"start_date": start, "end_date": end, "per_page": 100}
            if cursor:
                params["cursor"] = cursor
            d = await self.client.get_json(f"{self.BASE}/games", params=params)
            for g in d.get("data", []):
                st = "final" if g.get("status") == "Final" else ("live" if g.get("period", 0) > 0 else "scheduled")
                ht, vt = g["home_team"], g["visitor_team"]
                out.append(EventDTO(
                    ref=str(g["id"]), start_time=datetime.fromisoformat((g.get("datetime") or g["date"]).replace("Z", "+00:00")).replace(tzinfo=None),
                    status=st, status_detail=g.get("status"), season_year=g.get("season"), season_label=None,
                    season_type="playoffs" if g.get("postseason") else "regular",
                    home=TeamDTO(str(ht["id"]), ht["full_name"], ht.get("name"), ht.get("abbreviation")),
                    away=TeamDTO(str(vt["id"]), vt["full_name"], vt.get("name"), vt.get("abbreviation")),
                    home_score=g.get("home_team_score") if st != "scheduled" else None,
                    away_score=g.get("visitor_team_score") if st != "scheduled" else None))
            cursor = (d.get("meta") or {}).get("next_cursor")
            if not cursor:
                return out

    async def event_detail(self, competition_key, provider_ref, event_ref, immutable, **_) -> EventDetailDTO:
        self._check()
        d = await self.client.get_json(f"{self.BASE}/stats", params={"game_ids[]": event_ref, "per_page": 100}, immutable=immutable)
        rows = d.get("data", [])
        if not rows:
            raise ProviderUnavailable(f"no stats for game {event_ref}")
        g = rows[0]["game"]
        lines = []
        for r in rows:
            p = r["player"]
            mins = r.get("min")
            m = float(str(mins).split(":")[0]) if mins not in (None, "", "0", "00") else None
            lines.append(PlayerLineDTO(
                player=PlayerDTO(str(p["id"]), f"{p['first_name']} {p['last_name']}", p.get("position")),
                team_ref=str(r["team"]["id"]), starter=False, did_not_play=m is None, dnp_reason=None, minutes=m,
                nba={"points": r.get("pts"), "rebounds": r.get("reb"), "assists": r.get("ast"), "steals": r.get("stl"),
                     "blocks": r.get("blk"), "turnovers": r.get("turnover"), "fgm": r.get("fgm"), "fga": r.get("fga"),
                     "threes_made": r.get("fg3m"), "threes_att": r.get("fg3a"), "ftm": r.get("ftm"), "fta": r.get("fta"),
                     "oreb": r.get("oreb"), "dreb": r.get("dreb"), "fouls": r.get("pf")}))
        ev = EventDTO(ref=str(g["id"]), start_time=datetime.fromisoformat(g["date"][:10]), status="final", status_detail=g.get("status"),
                      season_year=g.get("season"), season_label=None, season_type="playoffs" if g.get("postseason") else "regular",
                      home=TeamDTO(str(g["home_team_id"]), str(g["home_team_id"])), away=TeamDTO(str(g["visitor_team_id"]), str(g["visitor_team_id"])),
                      home_score=g.get("home_team_score"), away_score=g.get("visitor_team_score"))
        return EventDetailDTO(event=ev, team_lines=[], player_lines=lines, odds=[], injuries=[])


class APIFootballProvider(SportsDataProvider):
    """https://v3.football.api-sports.io — fixtures, statistics, referees. Header: x-apisports-key."""
    key = "api_football"
    name = "API-SPORTS (API-Football)"
    requires_key = True
    LEAGUE_IDS = {"eng.1": 39, "esp.1": 140, "ger.1": 78, "ita.1": 135, "fra.1": 61, "por.1": 94,
                  "uefa.champions": 2, "uefa.europa": 3, "uefa.europa.conf": 848}

    def __init__(self, client: ResilientClient | None = None):
        self.client = client

    def is_configured(self) -> bool:
        return bool(get_settings().api_football_key)

    def supports(self, competition_key: str) -> bool:
        return competition_key in self.LEAGUE_IDS

    async def list_events(self, *a, **k):
        raise ProviderUnavailable("API_FOOTBALL_KEY not set" if not self.is_configured()
                                  else "API-Football ingestion mapping not enabled; see docs/DATA_SOURCES.md")

    async def event_detail(self, *a, **k):
        raise ProviderUnavailable("API_FOOTBALL_KEY not set" if not self.is_configured()
                                  else "API-Football ingestion mapping not enabled; see docs/DATA_SOURCES.md")


class OddsAPIProvider(MarketDataProvider):
    """https://api.the-odds-api.com/v4 — bookmaker odds incl. NBA player props (player_points, player_rebounds...)."""
    key = "odds_api"
    name = "The Odds API"
    requires_key = True
    BASE = "https://api.the-odds-api.com/v4"
    SPORT_KEYS = {"nba": "basketball_nba", "eng.1": "soccer_epl", "esp.1": "soccer_spain_la_liga", "ger.1": "soccer_germany_bundesliga",
                  "ita.1": "soccer_italy_serie_a", "fra.1": "soccer_france_ligue_one", "por.1": "soccer_portugal_primeira_liga",
                  "uefa.champions": "soccer_uefa_champs_league", "uefa.europa": "soccer_uefa_europa_league",
                  "uefa.europa.conf": "soccer_uefa_europa_conference_league"}
    PROP_MARKETS = "player_points,player_rebounds,player_assists,player_threes,player_points_rebounds_assists"

    def __init__(self, client: ResilientClient | None = None):
        self.client = client

    def is_configured(self) -> bool:
        return bool(get_settings().odds_api_key)

    async def event_odds(self, sport, competition_key, home, away, start) -> list[OddsDTO]:
        if not self.is_configured():
            raise ProviderUnavailable("ODDS_API_KEY not set")
        sk = self.SPORT_KEYS.get(competition_key)
        if not sk:
            raise ProviderUnavailable(f"no Odds API sport key for {competition_key}")
        key = get_settings().odds_api_key
        events = await self.client.get_json(f"{self.BASE}/sports/{sk}/odds",
                                            params={"apiKey": key, "regions": "eu,us", "markets": "h2h,totals", "oddsFormat": "american"})
        ev = next((e for e in events if e.get("home_team", "").lower() == home.lower() and e.get("away_team", "").lower() == away.lower()), None)
        if not ev:
            return []
        out = []
        for bm in ev.get("bookmakers", []):
            for m in bm.get("markets", []):
                market = {"h2h": "moneyline" if sport == "nba" else "1x2", "totals": "total"}.get(m["key"], m["key"])
                for o in m.get("outcomes", []):
                    name = o["name"]
                    sel = "home" if name == ev["home_team"] else "away" if name == ev["away_team"] else name.lower()
                    out.append(OddsDTO(bm["title"], market, sel, "latest", float(o["price"]), round(american_to_decimal(float(o["price"])), 4),
                                       o.get("point")))
        if sport == "nba":
            props = await self.client.get_json(f"{self.BASE}/sports/{sk}/events/{ev['id']}/odds",
                                               params={"apiKey": key, "regions": "us", "markets": self.PROP_MARKETS, "oddsFormat": "american"})
            for bm in props.get("bookmakers", []):
                for m in bm.get("markets", []):
                    for o in m.get("outcomes", []):
                        out.append(OddsDTO(bm["title"], m["key"], o["name"].lower(), "latest", float(o["price"]),
                                           round(american_to_decimal(float(o["price"])), 4), o.get("point"),
                                           subject_key=f"name:{o.get('description', '')}"))
        return out
