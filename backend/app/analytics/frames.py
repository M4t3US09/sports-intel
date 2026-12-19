"""Load normalised tables into pandas frames (memoised per data version)."""
from __future__ import annotations

import threading

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Competition, Match, Player, PlayerGameStat, Sport, Team, TeamGameStat

_memo: dict[str, tuple[tuple, pd.DataFrame]] = {}
_lock = threading.Lock()

NBA_STATS = ["points", "rebounds", "assists", "threes_made", "steals", "blocks", "turnovers", "fgm", "ftm"]
NBA_COMBOS = {"pra": ["points", "rebounds", "assists"], "pr": ["points", "rebounds"], "pa": ["points", "assists"],
              "ra": ["rebounds", "assists"], "stocks": ["steals", "blocks"]}
NBA_STAT_LABELS = {"points": "Points", "rebounds": "Rebounds", "assists": "Assists", "threes_made": "3-pointers made",
                   "steals": "Steals", "blocks": "Blocks", "turnovers": "Turnovers", "fgm": "Field goals made", "ftm": "Free throws made",
                   "pra": "Points + Rebounds + Assists", "pr": "Points + Rebounds", "pa": "Points + Assists", "ra": "Rebounds + Assists",
                   "stocks": "Steals + Blocks", "minutes": "Minutes"}
FOOTBALL_STATS = ["goals", "corners", "cards", "yellow_cards", "red_cards", "shots", "shots_on_target", "fouls", "offsides",
                  "possession", "passes", "saves", "tackles"]
FOOTBALL_STAT_LABELS = {"goals": "Goals", "corners": "Corners", "cards": "Cards (yellow + red)", "yellow_cards": "Yellow cards",
                        "red_cards": "Red cards", "shots": "Shots", "shots_on_target": "Shots on target", "fouls": "Fouls",
                        "offsides": "Offsides", "possession": "Possession %", "passes": "Passes", "saves": "Saves", "tackles": "Tackles"}


def data_version(db: Session) -> tuple:
    return (db.scalar(select(func.count(Match.id))), db.scalar(select(func.max(Match.detail_fetched_at))),
            db.scalar(select(func.max(Match.fetched_at))))


def _memoised(name: str, db: Session, build) -> pd.DataFrame:
    v = data_version(db)
    with _lock:
        hit = _memo.get(name)
        if hit and hit[0] == v:
            return hit[1]
    df = build()
    with _lock:
        _memo[name] = (v, df)
    return df


def _sport_id(db: Session, key: str) -> int | None:
    return db.scalar(select(Sport.id).where(Sport.key == key))


def nba_player_games(db: Session) -> pd.DataFrame:
    def build():
        q = (select(PlayerGameStat.match_id, PlayerGameStat.player_id, PlayerGameStat.team_id, PlayerGameStat.opponent_id,
                    PlayerGameStat.is_home, PlayerGameStat.starter, PlayerGameStat.did_not_play, PlayerGameStat.minutes,
                    *[getattr(PlayerGameStat, c) for c in NBA_STATS + ["threes_att", "fga", "fta", "oreb", "dreb", "plus_minus"]],
                    Match.start_time, Match.season_id, Match.season_type, Player.name.label("player_name"))
             .join(Match, Match.id == PlayerGameStat.match_id).join(Competition, Competition.id == Match.competition_id)
             .join(Player, Player.id == PlayerGameStat.player_id)
             .where(Competition.key == "nba", Match.status == "final"))
        df = pd.DataFrame(db.execute(q).all())
        if df.empty:
            return df
        df["date"] = pd.to_datetime(df["start_time"])
        for k, parts in NBA_COMBOS.items():
            df[k] = df[parts].sum(axis=1, min_count=len(parts))
        df["played"] = (~df["did_not_play"]) & (df["minutes"].fillna(0) > 0)
        return df.sort_values(["date", "match_id"]).reset_index(drop=True)
    return _memoised("nba_pg", db, build)


def team_games(db: Session, sport: str) -> pd.DataFrame:
    def build():
        q = (select(TeamGameStat.match_id, TeamGameStat.team_id, TeamGameStat.opponent_id, TeamGameStat.is_home, TeamGameStat.score,
                    TeamGameStat.stats, Match.start_time, Match.season_type, Match.neutral_site, Competition.key.label("competition"),
                    Team.name.label("team_name"))
             .join(Match, Match.id == TeamGameStat.match_id).join(Competition, Competition.id == Match.competition_id)
             .join(Team, Team.id == TeamGameStat.team_id)
             .where(Match.status == "final", Team.sport_id == _sport_id(db, sport)))
        rows = db.execute(q).all()
        if not rows:
            return pd.DataFrame()
        df = pd.DataFrame(rows)
        st = pd.json_normalize(df.pop("stats").tolist())
        df = pd.concat([df.reset_index(drop=True), st.reset_index(drop=True)], axis=1)
        df["date"] = pd.to_datetime(df["start_time"])
        # attach opponent's line as "<stat>_against"
        own_cols = [c for c in st.columns]
        opp = df[["match_id", "team_id"] + own_cols].rename(columns={"team_id": "opponent_id", **{c: f"{c}_against" for c in own_cols}})
        df = df.merge(opp, on=["match_id", "opponent_id"], how="left")
        if sport == "nba":
            df["points"] = df["score"]
            df["points_against"] = df.get("pts_against")
        return df.sort_values(["date", "match_id"]).reset_index(drop=True)
    return _memoised(f"tg_{sport}", db, build)


def football_player_games(db: Session) -> pd.DataFrame:
    def build():
        q = (select(PlayerGameStat.match_id, PlayerGameStat.player_id, PlayerGameStat.team_id, PlayerGameStat.opponent_id,
                    PlayerGameStat.is_home, PlayerGameStat.starter, PlayerGameStat.did_not_play, PlayerGameStat.stats,
                    Match.start_time, Competition.key.label("competition"), Player.name.label("player_name"))
             .join(Match, Match.id == PlayerGameStat.match_id).join(Competition, Competition.id == Match.competition_id)
             .join(Player, Player.id == PlayerGameStat.player_id)
             .where(Competition.key != "nba", Match.status == "final"))
        rows = db.execute(q).all()
        if not rows:
            return pd.DataFrame()
        df = pd.DataFrame(rows)
        st = pd.json_normalize(df.pop("stats").tolist())
        df = pd.concat([df.reset_index(drop=True), st.reset_index(drop=True)], axis=1)
        df["date"] = pd.to_datetime(df["start_time"])
        return df.sort_values("date").reset_index(drop=True)
    return _memoised("fb_pg", db, build)
