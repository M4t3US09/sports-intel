"""Provider registry: the single place that maps provider keys to adapter classes."""
from __future__ import annotations

from ..config import get_settings
from .espn import ESPNProvider
from .keyed import APIFootballProvider, BallDontLieProvider, OddsAPIProvider

SPORTS_PROVIDERS = {"espn": ESPNProvider, "balldontlie": BallDontLieProvider, "api_football": APIFootballProvider}
MARKET_PROVIDERS = {"odds_api": OddsAPIProvider}

PROVIDER_INFO = [
    {"key": "espn", "name": "ESPN public JSON", "kind": "sports_data", "requires_key": False,
     "notes": "Primary source. NBA + 9 football competitions: fixtures, results, box scores, lineups, injuries (NBA), "
              "DraftKings game lines. Undocumented endpoint: research/development use only."},
    {"key": "espn_odds", "name": "DraftKings lines via ESPN", "kind": "market_data", "requires_key": False,
     "notes": "Moneyline/1X2, totals, spreads with open + latest prices. No player props."},
    {"key": "balldontlie", "name": "BALLDONTLIE", "kind": "sports_data", "requires_key": True, "env": "BALLDONTLIE_API_KEY",
     "notes": "NBA alternative/backup source."},
    {"key": "api_football", "name": "API-SPORTS (API-Football)", "kind": "sports_data", "requires_key": True, "env": "API_FOOTBALL_KEY",
     "notes": "Would add referee assignments and predicted lineups."},
    {"key": "odds_api", "name": "The Odds API", "kind": "market_data", "requires_key": True, "env": "ODDS_API_KEY",
     "notes": "Multi-bookmaker consensus and NBA player-prop markets."},
    {"key": "anthropic", "name": "Anthropic Claude", "kind": "llm", "requires_key": True, "env": "ANTHROPIC_API_KEY",
     "notes": "Optional: richer natural-language parsing and phrasing. The assistant works without it (rule-based, data-grounded)."},
]


def configured(key: str) -> bool:
    s = get_settings()
    env_map = {"balldontlie": s.balldontlie_api_key, "api_football": s.api_football_key, "odds_api": s.odds_api_key,
               "anthropic": s.anthropic_api_key}
    return True if key in ("espn", "espn_odds") else bool(env_map.get(key))
