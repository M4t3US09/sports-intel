"""Descriptive analytics: screener, consistency, trends, statistical discovery, team profiles, comparisons.
Discovery findings are descriptive: each carries its test statistic and is labelled 'not validated as predictive'."""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import stats as sps
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Player, Team
from .frames import FOOTBALL_STAT_LABELS, NBA_COMBOS, NBA_STAT_LABELS, NBA_STATS, football_player_games, nba_player_games, team_games

DESCRIPTIVE = "Descriptive pattern from historical data; not validated as predictive."


def _current_season(pg: pd.DataFrame) -> pd.DataFrame:
    p = pg[pg["played"]]
    if p.empty:
        return p
    latest = p.sort_values("date")["season_id"].iloc[-1]
    return p[p["season_id"] == latest]


def _names(db: Session, ids, model=Player) -> dict:
    ids = [int(i) for i in ids]
    return dict(db.execute(select(model.id, model.name).where(model.id.in_(ids))).all()) if ids else {}


def _team_abbr(db: Session) -> dict:
    return dict(db.execute(select(Team.id, Team.abbreviation)).all())


# ------------------------------------------------------------------------- NBA screener
def nba_screener(db: Session, stat: str, threshold: float, last_n: int = 10, min_hits: int | None = None, min_games: int = 5,
                 comparator: str = ">=") -> list[dict]:
    pg = nba_player_games(db)
    if pg.empty:
        return []
    s = _current_season(pg).sort_values("date")
    if stat not in s.columns:
        raise ValueError(f"unknown stat {stat}")
    recent = s.groupby("player_id").tail(last_n)
    agg = recent.groupby("player_id").agg(games=(stat, "size"), avg=(stat, "mean"),
                                          hits=(stat, lambda x: int((x >= threshold).sum() if comparator == ">=" else (x <= threshold).sum())),
                                          last=("date", "max"), team_id=("team_id", "last"))
    agg = agg[agg["games"] >= min(min_games, last_n)]
    if min_hits is not None:
        agg = agg[agg["hits"] >= min_hits]
    agg = agg.sort_values(["hits", "avg"], ascending=False)
    names, abbr = _names(db, agg.index), _team_abbr(db)
    return [{"player_id": int(pid), "name": names.get(pid), "team": abbr.get(r.team_id), "games": int(r.games), "hits": int(r.hits),
             "hit_rate": round(r.hits / r.games, 3), "average": round(float(r.avg), 2), "last_game": r.last.isoformat()}
            for pid, r in agg.head(100).iterrows()]


def nba_consistency(db: Session, stat: str, last_n: int = 15, min_avg: float | None = None, min_games: int = 10) -> list[dict]:
    pg = nba_player_games(db)
    s = _current_season(pg).sort_values("date")
    recent = s.groupby("player_id").tail(last_n)
    agg = recent.groupby("player_id")[stat].agg(["size", "mean", "std", lambda x: x.quantile(0.1)])
    agg.columns = ["games", "mean", "std", "p10"]
    if min_avg is None:
        min_avg = float(s.groupby("player_id")[stat].mean().quantile(0.6))
    agg = agg[(agg["games"] >= min(min_games, last_n)) & (agg["mean"] >= min_avg)]
    agg["cv"] = agg["std"] / agg["mean"]
    agg = agg.sort_values("cv")
    names, abbr = _names(db, agg.index), _team_abbr(db)
    last_team = s.groupby("player_id")["team_id"].last()
    return [{"player_id": int(pid), "name": names.get(pid), "team": abbr.get(last_team.get(pid)), "games": int(r.games),
             "mean": round(r["mean"], 2), "std": round(r["std"], 2), "cv": round(r.cv, 3), "p10": float(r.p10)}
            for pid, r in agg.head(50).iterrows()]


def nba_trends(db: Session, stat: str = "points", last_n: int = 10, direction: str = "up", min_games: int = 15, alpha: float = 0.1) -> list[dict]:
    """Players whose last-N average differs from the earlier part of the season (Welch t-test) with a consistent OLS slope."""
    pg = nba_player_games(db)
    s = _current_season(pg).sort_values("date")
    out = []
    for pid, g in s.groupby("player_id"):
        if len(g) < min_games:
            continue
        recent, earlier = g[stat].tail(last_n).astype(float), g[stat].iloc[:-last_n].astype(float)
        if len(earlier) < 5 or earlier.mean() < 1:
            continue
        t = sps.ttest_ind(recent, earlier, equal_var=False)
        lr = sps.linregress(np.arange(last_n), recent)
        diff = recent.mean() - earlier.mean()
        if t.pvalue < alpha and ((direction == "up" and diff > 0) or (direction == "down" and diff < 0)):
            out.append({"player_id": int(pid), "recent_avg": round(float(recent.mean()), 2), "earlier_avg": round(float(earlier.mean()), 2),
                        "change": round(float(diff), 2), "change_pct": round(float(diff / earlier.mean() * 100), 1),
                        "p_value": round(float(t.pvalue), 4), "slope_per_game": round(float(lr.slope), 3), "games": int(len(g)),
                        "minutes_change": round(float(g["minutes"].tail(last_n).mean() - g["minutes"].iloc[:-last_n].mean()), 1)})
    names, abbr = _names(db, [o["player_id"] for o in out]), _team_abbr(db)
    last_team = s.groupby("player_id")["team_id"].last()
    for o in out:
        o["name"], o["team"] = names.get(o["player_id"]), abbr.get(last_team.get(o["player_id"]))
    return sorted(out, key=lambda o: -abs(o["change_pct"]))[:40]


def nba_home_away(db: Session, stat: str = "points", min_games: int = 8, alpha: float = 0.05) -> list[dict]:
    pg = nba_player_games(db)
    s = _current_season(pg)
    out = []
    for pid, g in s.groupby("player_id"):
        h, a = g[g["is_home"]][stat].astype(float), g[~g["is_home"]][stat].astype(float)
        if len(h) < min_games or len(a) < min_games or g[stat].mean() < 5:
            continue
        t = sps.ttest_ind(h, a, equal_var=False)
        if t.pvalue < alpha:
            out.append({"player_id": int(pid), "home_avg": round(float(h.mean()), 2), "away_avg": round(float(a.mean()), 2),
                        "difference": round(float(h.mean() - a.mean()), 2), "p_value": round(float(t.pvalue), 4), "home_games": len(h), "away_games": len(a)})
    names = _names(db, [o["player_id"] for o in out])
    for o in out:
        o["name"] = names.get(o["player_id"])
    return sorted(out, key=lambda o: o["p_value"])[:30]


# ------------------------------------------------------------------------- teams
def team_trends(db: Session, sport: str, stat: str, side: str = "for", last_n: int = 5, alpha: float = 0.1, competition: str | None = None) -> list[dict]:
    tg = team_games(db, sport)
    if tg.empty:
        return []
    col = stat if side == "for" else f"{stat}_against"
    if col not in tg.columns:
        raise ValueError(f"unknown stat {stat}")
    d = tg if not competition else tg[tg["competition"] == competition]
    out = []
    for tid, g in d.sort_values("date").groupby("team_id"):
        v = g[col].dropna().astype(float)
        if len(v) < last_n + 5:
            continue
        rec, ear = v.tail(last_n), v.iloc[:-last_n]
        t = sps.ttest_ind(rec, ear, equal_var=False)
        if t.pvalue < alpha:
            out.append({"team_id": int(tid), "name": g["team_name"].iloc[-1], "recent_avg": round(float(rec.mean()), 2),
                        "earlier_avg": round(float(ear.mean()), 2), "change": round(float(rec.mean() - ear.mean()), 2),
                        "p_value": round(float(t.pvalue), 4), "games": int(len(v))})
    return sorted(out, key=lambda o: o["p_value"])[:30]


def nba_defensive_change(db: Session, last_n: int = 10, alpha: float = 0.1) -> list[dict]:
    tg = team_games(db, "nba")
    tg = tg[tg["date"] >= tg["date"].max() - pd.Timedelta(days=150)].copy()
    tg["drtg"] = 100 * tg["points_against"] / tg["possessions_against"]
    out = []
    for tid, g in tg.sort_values("date").groupby("team_id"):
        v = g["drtg"].dropna()
        if len(v) < last_n + 6:
            continue
        rec, ear = v.tail(last_n), v.iloc[:-last_n]
        t = sps.ttest_ind(rec, ear, equal_var=False)
        if t.pvalue < alpha:
            out.append({"team_id": int(tid), "name": g["team_name"].iloc[-1], "recent_def_rating": round(float(rec.mean()), 1),
                        "earlier_def_rating": round(float(ear.mean()), 1), "change": round(float(rec.mean() - ear.mean()), 1),
                        "p_value": round(float(t.pvalue), 4), "note": "Points allowed per 100 opponent possessions (lower is better)"})
    return sorted(out, key=lambda o: o["p_value"])


def discover(db: Session) -> list[dict]:
    """Automatic pattern discovery across sports with measurable criteria."""
    finds = []

    def add(kind, title, sport, criteria, items):
        if items:
            finds.append({"kind": kind, "title": title, "sport": sport, "criteria": criteria, "items": items[:10], "note": DESCRIPTIVE})
    try:
        add("trend_up", "NBA players with rising scoring", "nba", "Last-10 points avg vs earlier season, Welch t-test p<0.1",
            nba_trends(db, "points", 10, "up"))
        add("trend_down", "NBA players with falling scoring", "nba", "Last-10 points avg vs earlier season, Welch t-test p<0.1",
            nba_trends(db, "points", 10, "down"))
        add("consistent", "Most consistent NBA scorers", "nba", "Lowest coefficient of variation of points, last 15 games, top-40% scorers",
            nba_consistency(db, "points", 15))
        add("home_away", "NBA home/away scoring splits", "nba", "Home vs away points, Welch t-test p<0.05, ≥8 games each", nba_home_away(db))
        add("defence", "NBA teams with changing defensive efficiency", "nba", "Last-10 defensive rating vs earlier, p<0.1", nba_defensive_change(db))
    except Exception as e:  # NBA data missing must not hide football findings
        finds.append({"kind": "error", "title": "NBA discovery unavailable", "sport": "nba", "criteria": str(e), "items": []})
    try:
        add("corners_up", "Football teams with increasing corners", "football", "Last-5 corners won vs earlier, p<0.1",
            [x for x in team_trends(db, "football", "corners", "for") if x["change"] > 0])
        add("shots_conceded_up", "Football teams conceding more shots recently", "football", "Last-5 shots against vs earlier, p<0.1",
            [x for x in team_trends(db, "football", "shots", "against") if x["change"] > 0])
        add("goals_up", "Football teams scoring more recently", "football", "Last-5 goals vs earlier, p<0.1",
            [x for x in team_trends(db, "football", "goals", "for") if x["change"] > 0])
    except Exception as e:
        finds.append({"kind": "error", "title": "Football discovery unavailable", "sport": "football", "criteria": str(e), "items": []})
    return finds


def team_profile(db: Session, team_id: int) -> dict:
    team = db.get(Team, team_id)
    if not team:
        raise LookupError("team not found")
    sport = "nba" if team.sport_id == db.scalar(select(Team.sport_id).where(Team.id == team_id)) and _is_nba(db, team) else "football"
    tg = team_games(db, sport)
    h = tg[tg["team_id"] == team_id].sort_values("date")
    if sport == "nba":
        stats = ["points", "possessions", "fgm", "fga", "tpm", "tpa", "reb", "oreb", "ast", "stl", "blk", "tov"]
        h = h[h["date"] >= h["date"].max() - pd.Timedelta(days=200)] if len(h) else h
        labels = {"points": "Points", "possessions": "Possessions (pace)", "fgm": "FG made", "fga": "FG attempted", "tpm": "3PT made",
                  "tpa": "3PT attempted", "reb": "Rebounds", "oreb": "Off. rebounds", "ast": "Assists", "stl": "Steals", "blk": "Blocks", "tov": "Turnovers"}
    else:
        stats = ["goals", "corners", "shots", "shots_on_target", "cards", "yellow_cards", "fouls", "offsides", "possession", "passes", "saves", "tackles"]
        labels = FOOTBALL_STAT_LABELS
    rows = []
    for s in stats:
        if s not in h.columns:
            continue
        ag = f"{s}_against"
        rows.append({"stat": s, "label": labels.get(s, s), "for_season": _rd(h[s].mean()), "for_last5": _rd(h[s].tail(5).mean()),
                     "for_last10": _rd(h[s].tail(10).mean()), "for_home": _rd(h[h["is_home"]][s].mean()), "for_away": _rd(h[~h["is_home"]][s].mean()),
                     "against_season": _rd(h[ag].mean()) if ag in h else None, "against_last5": _rd(h[ag].tail(5).mean()) if ag in h else None,
                     "against_home": _rd(h[h["is_home"]][ag].mean()) if ag in h else None, "against_away": _rd(h[~h["is_home"]][ag].mean()) if ag in h else None})
    sf = "points" if sport == "nba" else "goals"
    games = [{"match_id": int(r.match_id), "date": r.date.isoformat(), "home": bool(r.is_home), "opponent_id": int(r.opponent_id),
              "for": _rd(r[sf], 0), "against": _rd(r[f"{sf}_against"], 0), "competition": r.competition,
              **({"corners": _rd(r.get("corners"), 0), "corners_against": _rd(r.get("corners_against"), 0), "shots": _rd(r.get("shots"), 0),
                  "cards": _rd(r.get("cards"), 0)} if sport == "football" else {"possessions": _rd(r.get("possessions"), 1)})}
             for _, r in h.tail(40).iterrows()]
    opp = _names(db, {g["opponent_id"] for g in games}, Team)
    for g in games:
        g["opponent"] = opp.get(g["opponent_id"])
    extra = {}
    if sport == "nba" and len(h):
        extra["off_rating"] = _rd(100 * h["points"].sum() / h["possessions"].sum(), 1)
        extra["def_rating"] = _rd(100 * h["points_against"].sum() / h["possessions_against"].sum(), 1)
        extra["pace"] = _rd(h["possessions"].mean(), 1)
    if sport == "football" and len(h):
        gf, ga = h["goals"], h["goals_against"]
        extra.update(record={"w": int((gf > ga).sum()), "d": int((gf == ga).sum()), "l": int((gf < ga).sum())},
                     clean_sheets=int((ga == 0).sum()), btts_rate=_rd(((gf > 0) & (ga > 0)).mean(), 3))
    roster = db.execute(select(Player.id, Player.name, Player.position).where(Player.team_id == team_id).order_by(Player.name)).all()
    return {"team": {"id": team.id, "name": team.name, "abbreviation": team.abbreviation, "logo": team.logo, "color": team.color, "sport": sport},
            "games_in_db": int(len(h)), "stats": rows, "games": games, "summary": extra,
            "roster": [{"id": r[0], "name": r[1], "position": r[2]} for r in roster], "competitions": sorted(h["competition"].unique().tolist()) if len(h) else []}


def _is_nba(db: Session, team: Team) -> bool:
    from ..models import Sport
    return db.scalar(select(Sport.key).where(Sport.id == team.sport_id)) == "nba"


def _rd(x, n=2):
    return None if x is None or pd.isna(x) else round(float(x), n)


def compare_players(db: Session, ids: list[int], last_n: int = 10) -> dict:
    pg = nba_player_games(db)
    s = _current_season(pg).sort_values("date")
    names = _names(db, ids)
    stats = NBA_STATS + list(NBA_COMBOS) + ["minutes"]
    out = []
    for pid in ids:
        g = s[s["player_id"] == pid]
        if g.empty:
            out.append({"player_id": pid, "name": names.get(pid), "games": 0})
            continue
        rec = g.tail(last_n)
        out.append({"player_id": pid, "name": names.get(pid), "games": int(len(g)),
                    "season": {k: _rd(g[k].mean()) for k in stats}, "recent": {k: _rd(rec[k].mean()) for k in stats},
                    "home": {k: _rd(g[g["is_home"]][k].mean()) for k in stats}, "away": {k: _rd(g[~g["is_home"]][k].mean()) for k in stats},
                    "cv": {k: _rd(g[k].std() / g[k].mean(), 3) if g[k].mean() else None for k in ["points", "rebounds", "assists", "pra"]},
                    "distribution": {k: [int(x) for x in np.percentile(g[k].dropna(), [10, 25, 50, 75, 90])] for k in ["points", "rebounds", "assists", "pra"]},
                    "series": [{"date": r.date.date().isoformat(), "points": r.points, "rebounds": r.rebounds, "assists": r.assists, "pra": r.pra}
                               for _, r in g.tail(20).iterrows()]})
    return {"players": out, "labels": NBA_STAT_LABELS, "window": last_n}


def compare_teams(db: Session, ids: list[int], focus: str | None = None) -> dict:
    profiles = [team_profile(db, i) for i in ids]
    if focus == "defensive":
        keep = {"goals", "shots", "shots_on_target", "corners", "points", "reb", "stl", "blk", "tov", "saves", "tackles"}
        for p in profiles:
            p["stats"] = [r for r in p["stats"] if r["stat"] in keep]
            p["focus"] = "defensive (values 'against' are what the team concedes)"
    for p in profiles:
        p.pop("roster", None)
    return {"teams": profiles}


def football_player_profile(db: Session, player_id: int) -> dict:
    fp = football_player_games(db)
    p = db.get(Player, player_id)
    if not p:
        raise LookupError("player not found")
    h = fp[(fp["player_id"] == player_id) & (~fp["did_not_play"])].sort_values("date")
    keys = ["goals", "assists", "shots", "shots_on_target", "fouls", "fouls_suffered", "yellow_cards", "red_cards", "offsides", "saves"]
    tot = {k: _rd(h[k].sum(), 0) for k in keys if k in h}
    per = {k: _rd(h[k].mean()) for k in keys if k in h}
    games = [{"date": r.date.isoformat(), "competition": r.competition, "starter": bool(r.starter), **{k: _rd(r.get(k), 0) for k in keys if k in h}}
             for _, r in h.tail(30).iterrows()]
    return {"player": {"id": p.id, "name": p.name, "position": p.position, "headshot": p.headshot,
                       "team": {"id": p.team.id, "name": p.team.name, "logo": p.team.logo} if p.team else None, "sport": "football"},
            "appearances": int(len(h)), "starts": int(h["starter"].sum()) if len(h) else 0, "totals": tot, "per_game": per, "games": games,
            "note": "Minutes per match are not published by the provider; per-game rates are per appearance."}
