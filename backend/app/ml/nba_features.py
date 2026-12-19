"""Leakage-safe NBA features.

Every feature for a game is computed from games strictly before it (group-wise shift(1) after sorting by date).
Upcoming games are appended as pseudo-rows with NaN outcomes and go through the *same* code path,
so training and serving features are identical by construction. Group operations are vectorised
(cumsum / GroupBy.ewm / GroupBy.rolling) for speed.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..analytics.frames import NBA_STATS

HL_PLAYER = 6  # EWMA half-life in games
HL_TEAM = 10
SHRINK_TEAM = 5.0  # pseudo-games of league average mixed into team factors

# player stat -> team-game column describing what a defence allows (per opponent possession)
ALLOWED_COL = {"points": "pts_against", "rebounds": "reb_against", "assists": "ast_against", "threes_made": "tpm_against",
               "steals": "stl_against", "blocks": "blk_against", "turnovers": "tov_against", "fgm": "fgm_against", "ftm": "ftm_against"}


def _g_ewm_shift(df: pd.DataFrame, key: str, cols: list[str], hl: float) -> pd.DataFrame:
    e = df.groupby(key, sort=False)[cols].ewm(halflife=hl, ignore_na=True).mean().reset_index(level=0, drop=True).sort_index()
    return e.groupby(df[key], sort=False).shift(1)


def _g_roll_shift(df: pd.DataFrame, key: str, cols: list[str], window: int, func: str, min_periods: int = 1) -> pd.DataFrame:
    r = getattr(df.groupby(key, sort=False)[cols].rolling(window, min_periods=min_periods), func)().reset_index(level=0, drop=True).sort_index()
    return r.groupby(df[key], sort=False).shift(1)


def _g_expanding_mean_shift(df: pd.DataFrame, keys: list[str], cols: list[str]) -> tuple[pd.DataFrame, pd.DataFrame]:
    sums =df[cols].fillna(0).groupby([df[k] for k in keys], sort=False).cumsum()
    cnts = df[cols].notna().astype(float).groupby([df[k] for k in keys], sort=False).cumsum()
    prev_sum = sums.groupby([df[k] for k in keys], sort=False).shift(1)
    prev_cnt = cnts.groupby([df[k] for k in keys], sort=False).shift(1)
    return prev_sum / prev_cnt.replace(0, np.nan), prev_sum


def team_context(tg: pd.DataFrame, upcoming: pd.DataFrame | None = None) -> pd.DataFrame:
    """Per (team_id, match_id): pre-game pace, defensive allowance factors, rest days."""
    cols = ["match_id", "team_id", "opponent_id", "date", "possessions", "possessions_against"] + list(ALLOWED_COL.values())
    t = tg[[c for c in cols if c in tg.columns]].copy()
    if upcoming is not None and len(upcoming):
        ups = pd.concat([
            pd.DataFrame({"match_id": upcoming["match_id"], "team_id": upcoming["home_team_id"], "opponent_id": upcoming["away_team_id"], "date": upcoming["date"]}),
            pd.DataFrame({"match_id": upcoming["match_id"], "team_id": upcoming["away_team_id"], "opponent_id": upcoming["home_team_id"], "date": upcoming["date"]}),
        ])
        t = pd.concat([t, ups], ignore_index=True)
    t = t.sort_values(["date", "match_id"]).reset_index(drop=True)
    t["day"] = t["date"].dt.floor("D")
    rate_cols = {}
    new = {}
    for s, c in ALLOWED_COL.items():
        if c in t.columns:
            new[f"r_{s}"] = t[c] / t["possessions_against"]
            rate_cols[s] = f"r_{s}"
    t = pd.concat([t, pd.DataFrame(new)], axis=1)
    lcols = ["possessions"] + list(rate_cols.values())
    daily_sum = t.groupby("day")[lcols].sum(min_count=1)
    daily_cnt = t.groupby("day")[lcols].count()
    league = (daily_sum.cumsum().shift(1) / daily_cnt.cumsum().shift(1)).ffill()
    t = t.join(league.add_prefix("lg_"), on="day")

    t["n_team"] = t.groupby("team_id").cumcount()
    ew = _g_ewm_shift(t, "team_id", lcols, HL_TEAM)
    w = t["n_team"] / (t["n_team"] + SHRINK_TEAM)
    out = {"match_id": t["match_id"], "team_id": t["team_id"], "opponent_id": t["opponent_id"], "lg_possessions": t["lg_possessions"]}
    out["pace_team"] = w * ew["possessions"].fillna(t["lg_possessions"]) + (1 - w) * t["lg_possessions"]
    for s, rc in rate_cols.items():
        shrunk = w * ew[rc].fillna(t[f"lg_{rc}"]) + (1 - w) * t[f"lg_{rc}"]
        out[f"def_factor_{s}"] = (shrunk / t[f"lg_{rc}"]).clip(0.75, 1.3).fillna(1.0)
    prev = t.groupby("team_id")["date"].shift(1)
    out["team_rest"] = ((t["date"] - prev).dt.total_seconds() / 86400).round().clip(upper=7).fillna(3)
    return pd.DataFrame(out)


def player_features(pg: pd.DataFrame, tg: pd.DataFrame, upcoming_players: pd.DataFrame | None = None,
                    upcoming_matches: pd.DataFrame | None = None, ctx: pd.DataFrame | None = None) -> pd.DataFrame:
    """Rows = played player-games (+ optional pseudo-rows). Returns features + targets."""
    p = pg[pg["played"]].copy()
    p["pseudo"] = False
    if upcoming_players is not None and len(upcoming_players):
        p = pd.concat([p, upcoming_players.assign(played=True, pseudo=True)], ignore_index=True)
    p["pseudo"] = p["pseudo"].astype(bool)
    p["starter"] = p["starter"].astype(float)
    p = p.sort_values(["date", "match_id"]).reset_index(drop=True)
    stats = NBA_STATS
    base_cols = stats + ["minutes"]
    f: dict[str, pd.Series] = {}
    f["n_prev"] = p.groupby("player_id").cumcount()
    f["n_season"] = p.groupby(["player_id", "season_id"], dropna=False).cumcount()
    ew = _g_ewm_shift(p, "player_id", base_cols, HL_PLAYER)
    l5 = _g_roll_shift(p, "player_id", base_cols + ["starter"], 5, "mean")
    l10 = _g_roll_shift(p, "player_id", stats, 10, "mean")
    std10 = _g_roll_shift(p, "player_id", ["minutes"], 10, "std", 3)
    p["season_id_f"] = p["season_id"].fillna(-1)
    season_mean, season_sum = _g_expanding_mean_shift(p, ["player_id", "season_id_f"], base_cols)
    f["ewm_min"], f["season_min"], f["l5_min"] = ew["minutes"], season_mean["minutes"], l5["minutes"]
    f["min_std10"], f["starter_share5"] = std10["minutes"], l5["starter"]
    cum_min = season_sum["minutes"].replace(0, np.nan)
    dev_cols = {}
    for s in stats:
        f[f"ewm_{s}"] = ew[s]
        f[f"l5_{s}"], f[f"l10_{s}"] = l5[s], l10[s]
        f[f"rate_ewm_{s}"] = ew[s] / ew["minutes"].replace(0, np.nan)
        f[f"rate_season_{s}"] = season_sum[s] / cum_min
        f[f"season_{s}"] = season_mean[s].fillna(ew[s])
        f[f"rate_season_{s}"] = f[f"rate_season_{s}"].fillna(f[f"rate_ewm_{s}"])
        dev_cols[f"dev_{s}"] = (p[s] - ew[s]) ** 2
    devs = pd.concat([p[["player_id"]], pd.DataFrame(dev_cols)], axis=1)
    var = _g_roll_shift(devs, "player_id", list(dev_cols), 20, "mean", 5)
    for s in stats:
        f[f"var_{s}"] = var[f"dev_{s}"]
    f["season_min"] = f["season_min"].fillna(f["ewm_min"])
    p = pd.concat([p, pd.DataFrame(f)], axis=1)

    if ctx is None:
        ctx = team_context(tg, upcoming_matches)
    own = ctx[["match_id", "team_id", "pace_team", "lg_possessions", "team_rest"]]
    opp = ctx.drop(columns=["pace_team", "lg_possessions", "team_rest", "opponent_id"]).rename(columns={"team_id": "opponent_id"})
    opp_pace = ctx[["match_id", "team_id", "pace_team"]].rename(columns={"team_id": "opponent_id", "pace_team": "pace_opp"})
    p = p.merge(own, on=["match_id", "team_id"], how="left").merge(opp, on=["match_id", "opponent_id"], how="left") \
         .merge(opp_pace, on=["match_id", "opponent_id"], how="left")
    extra = {"pace_factor": (((p["pace_team"] + p["pace_opp"]) / 2) / p["lg_possessions"]).clip(0.88, 1.12).fillna(1.0),
             "b2b": (p["team_rest"] <= 1).astype(float), "is_home_f": p["is_home"].astype(float)}
    for s in stats:
        col = f"def_factor_{s}"
        extra[col] = p[col].fillna(1.0) if col in p else pd.Series(1.0, index=p.index)
    p = p.drop(columns=[c for c in extra if c in p.columns])
    return pd.concat([p, pd.DataFrame(extra)], axis=1)


def feature_columns(stat: str) -> list[str]:
    return ["n_prev", "n_season", "ewm_min", "season_min", "l5_min", "min_std10", "starter_share5", f"ewm_{stat}", f"season_{stat}",
            f"l5_{stat}", f"l10_{stat}", f"rate_ewm_{stat}", f"rate_season_{stat}", f"def_factor_{stat}", "pace_factor", "is_home_f",
            "team_rest", "b2b", f"struct_{stat}"]
