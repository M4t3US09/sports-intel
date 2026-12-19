"""Match-level projections (NBA and football) with explanations, form, head-to-head and market comparison."""
from __future__ import annotations

from datetime import datetime

import numpy as np
import pandas as pd
from scipy import stats as sps
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..analytics.frames import FOOTBALL_STAT_LABELS
from ..ml import distributions as D
from ..models import Competition, Match, PlayerGameStat, Prediction, Team, TeamGameStat
from . import market, model_store


def team_dict(t: Team) -> dict:
    return {"id": t.id, "name": t.name, "short_name": t.short_name, "abbreviation": t.abbreviation, "logo": t.logo, "color": t.color}


def match_dict(m: Match) -> dict:
    return {"id": m.id, "competition": {"key": m.competition.key, "name": m.competition.name}, "sport": "nba" if m.competition.key == "nba" else "football",
            "start_time": m.start_time.isoformat() + "Z", "status": m.status, "status_detail": m.status_detail, "season_type": m.season_type,
            "home": team_dict(m.home_team), "away": team_dict(m.away_team), "home_score": m.home_score, "away_score": m.away_score,
            "venue": m.venue, "referee": m.referee, "source": m.source, "fetched_at": m.fetched_at.isoformat() if m.fetched_at else None}


def form(tg: pd.DataFrame, team_id: int, before: pd.Timestamp, n: int = 5, sport: str = "football") -> dict:
    h = tg[(tg["team_id"] == team_id) & (tg["date"] < before)].sort_values("date").tail(n)
    if h.empty:
        return {"games": 0, "results": []}
    sf = "goals" if sport == "football" else "points"
    res = []
    for _, r in h.iterrows():
        f, a = r.get(sf), r.get(f"{sf}_against")
        res.append({"date": r["date"].isoformat(), "match_id": int(r["match_id"]), "home": bool(r["is_home"]), "for": f, "against": a,
                    "result": "W" if f > a else "L" if f < a else "D", "competition": r["competition"]})
    pts = sum(3 if x["result"] == "W" else 1 if x["result"] == "D" else 0 for x in res)
    return {"games": len(res), "results": res, "points": pts if sport == "football" else None,
            "avg_for": round(float(np.mean([x["for"] for x in res])), 2), "avg_against": round(float(np.mean([x["against"] for x in res])), 2)}


def head_to_head(tg: pd.DataFrame, a: int, b: int, before: pd.Timestamp, sport: str) -> dict:
    h = tg[(tg["team_id"] == a) & (tg["opponent_id"] == b) & (tg["date"] < before)].sort_values("date")
    sf = "goals" if sport == "football" else "points"
    rows = [{"date": r["date"].isoformat(), "home": bool(r["is_home"]), "for": r.get(sf), "against": r.get(f"{sf}_against"),
             "competition": r["competition"], **({"corners": r.get("corners"), "corners_against": r.get("corners_against")} if sport == "football" else {})}
            for _, r in h.iterrows()]
    return {"games": len(rows), "matches": rows[-10:], "note": "Limited to seasons ingested in the platform database."}


def team_stat_context(tg: pd.DataFrame, team_id: int, before: pd.Timestamp, stats: list[str]) -> dict:
    h = tg[(tg["team_id"] == team_id) & (tg["date"] < before)].sort_values("date")
    out = {}
    for s in stats:
        if s not in h.columns:
            continue
        col = h[s].astype(float)
        ag = h.get(f"{s}_against")
        out[s] = {"for_season": _r(col.mean()), "for_last5": _r(col.tail(5).mean()), "for_home": _r(h[h["is_home"]][s].mean()),
                  "for_away": _r(h[~h["is_home"]][s].mean()), "against_season": _r(ag.mean()) if ag is not None else None,
                  "against_last5": _r(ag.tail(5).mean()) if ag is not None else None, "games": int(col.notna().sum())}
    return out


def _r(x, n=2):
    return None if x is None or pd.isna(x) else round(float(x), n)


def _football_factors(model, stat: str, home_id: int, away_id: int, comp: str, rest: dict) -> list[dict]:
    m = model.models.get(stat)
    if m is None:
        return []
    k, c = len(model.design.teams), len(model.design.comps)
    hi, ai = model.design.ti.get(home_id), model.design.ti.get(away_id)
    ci = model.design.ci.get(comp, 0)
    coef = m.coef_
    lab = FOOTBALL_STAT_LABELS.get(stat, stat).lower()
    f = []

    def add(key, label, logv, detail):
        f.append({"factor": key, "label": label, "pct": round((np.exp(logv) - 1) * 100, 1), "detail": detail})
    add("home", "Home advantage", coef[2 * k + c], f"Fitted home effect on {lab} across all competitions")
    if hi is not None:
        add("home_attack", "Home team production", coef[hi], f"Home side generates {lab} vs average team (shrunk rating, {model.team_games.get(home_id, 0)} matches)")
        add("home_defence", "Home team prevention", -coef[k + hi], f"Effect of home side's defence on opponent {lab}")
    if ai is not None:
        add("away_attack", "Away team production", coef[ai], f"Away side generates {lab} vs average team ({model.team_games.get(away_id, 0)} matches)")
        add("away_defence", "Away team prevention", -coef[k + ai], f"Effect of away side's defence on opponent {lab}")
    if rest.get("home", 7) <= 3:
        add("home_rest", "Home short rest", coef[2 * k + c + 1], f"Home side played {rest['home']} days ago")
    if rest.get("away", 7) <= 3:
        add("away_rest", "Away short rest", coef[2 * k + c + 1], f"Away side played {rest['away']} days ago")
    f.append({"factor": "competition", "label": "Competition baseline", "pct": None,
              "detail": f"{comp}: baseline {np.exp(m.intercept_ + coef[2 * k + ci]):.2f} {lab} per team (before team effects)"})
    return sorted(f, key=lambda x: -abs(x["pct"] or 0))


def stored_predictions(db: Session, match_id: int) -> list[dict]:
    rows = db.scalars(select(Prediction).where(Prediction.match_id == match_id, Prediction.subject_type != "player")).all()
    return [{"target": p.target, "source": p.source, "expected_value": p.expected_value, "probabilities": p.probabilities,
             "actual_value": p.actual_value, "actual_outcome": p.actual_outcome, "created_at": p.created_at.isoformat(),
             "as_of": p.as_of.isoformat(), "model": f"{p.model_version.key} v{p.model_version.version}"} for p in rows]


def project_match(db: Session, match_id: int, with_players: bool = True) -> dict:
    m = db.get(Match, match_id)
    if m is None:
        raise LookupError("match not found")
    sport = "nba" if m.competition.key == "nba" else "football"
    when = pd.Timestamp(m.start_time)
    out: dict = {"match": match_dict(m), "generated_at": datetime.utcnow().isoformat() + "Z"}
    fresh = db.scalar(select(func.max(Match.detail_fetched_at)).where(Match.competition_id == m.competition_id))
    out["data_freshness"] = fresh.isoformat() + "Z" if fresh else None
    if m.status == "final":
        out["box"] = {str(t.team_id): {"is_home": t.is_home, "score": t.score, "stats": t.stats, "formation": t.formation}
                      for t in db.scalars(select(TeamGameStat).where(TeamGameStat.match_id == m.id))}
        out["stored_predictions"] = stored_predictions(db, m.id)
    if sport == "nba":
        model, mv_id, tg = model_store.nba_team_model()
        pred = model.predict(m.home_team_id, m.away_team_id, m.neutral_site)
        out["projection"] = {**pred, "model": {"key": "nba_team", "version": "1.0.0", "model_version_id": mv_id}}
        sd_m, sd_t, margin, total = pred["margin_std"], pred["total_std"], pred["expected_margin"], pred["expected_total"]
        model_probs = {"moneyline": pred["probabilities"], "total": lambda L: float(sps.norm.sf(L, total, sd_t)),
                       "spread_home": lambda L: None if L is None else float(sps.norm.sf(-L, margin, sd_m))}
        out["form"] = {"home": form(tg, m.home_team_id, when, 10, "nba"), "away": form(tg, m.away_team_id, when, 10, "nba")}
        out["h2h"] = head_to_head(tg, m.home_team_id, m.away_team_id, when, "nba")
        out["team_context"] = {"home": team_stat_context(tg, m.home_team_id, when, ["points", "possessions", "reb", "ast", "tpm", "tov"]),
                               "away": team_stat_context(tg, m.away_team_id, when, ["points", "possessions", "reb", "ast", "tpm", "tov"])}
        if with_players and m.status == "scheduled":
            from .nba_projection import project_players
            try:
                pp = project_players(db, m)
                out["players"] = _player_summaries(db, pp)
            except Exception as e:  # player model failure must not hide the match projection
                out["players_error"] = str(e)
        elif m.status == "final":
            out["player_box"] = _nba_box(db, m.id)
    else:
        model, mv_id, tg = model_store.football_model()
        if m.home_team_id not in model.design.ti or m.away_team_id not in model.design.ti:
            out["projection"] = None
            out["projection_unavailable"] = "One of the teams has no matches in the training data."
        else:
            pred = model.predict(m.home_team_id, m.away_team_id, m.competition.key, m.neutral_site, when)
            g = pred["goals"]
            factors = {s: _football_factors(model, s, m.home_team_id, m.away_team_id, m.competition.key, pred["rest_days"])
                       for s in ["goals", "corners", "cards", "shots"]}
            out["projection"] = {**pred, "factors": factors, "model": {"key": "football_match", "version": "1.0.0", "model_version_id": mv_id},
                                 "xg_note": "Shot-based xG/xA are not available from the configured provider; 'expected goals' here are the "
                                            "model's Poisson scoring rates.",
                                 "referee_note": "Referee assignments are not published by the configured provider; card projections exclude referee effects."}
            lh, la, rho = g["home_expected"], g["away_expected"], g["rho"]

            def p_over_goals(L):
                mat = D.dixon_coles_matrix(lh, la, rho)
                n = mat.shape[0]
                tot = np.add.outer(np.arange(n), np.arange(n))
                return float(mat[tot > L].sum())
            model_probs = {"1x2": {"home": g["home"], "draw": g["draw"], "away": g["away"]}, "total": p_over_goals}
        out["form"] = {"home": form(tg, m.home_team_id, when), "away": form(tg, m.away_team_id, when)}
        out["h2h"] = head_to_head(tg, m.home_team_id, m.away_team_id, when, "football")
        keys = ["goals", "corners", "shots", "shots_on_target", "cards", "fouls", "offsides", "possession"]
        out["team_context"] = {"home": team_stat_context(tg, m.home_team_id, when, keys), "away": team_stat_context(tg, m.away_team_id, when, keys)}
        if out.get("projection") is None:
            model_probs = None
    out["market"] = market.market_view(db, m, model_probs)
    return out


def _player_summaries(db: Session, pp: dict) -> list[dict]:
    from ..models import Player
    names = dict(db.execute(select(Player.id, Player.name).where(Player.id.in_(list(pp)))).all())
    rows = []
    for pid, p in pp.items():
        pr = p["projections"]
        rows.append({"player_id": pid, "name": names.get(pid), "team_id": p["team_id"], "minutes": p["minutes_projection"],
                     "injury": p["injury"], "points": pr["points"]["expected"], "rebounds": pr["rebounds"]["expected"],
                     "assists": pr["assists"]["expected"], "threes_made": pr["threes_made"]["expected"], "pra": pr["pra"]["expected"],
                     "points_interval": pr["points"]["interval"], "confidence": pr["points"]["confidence"]})
    return sorted(rows, key=lambda r: -r["pra"])


def _nba_box(db: Session, match_id: int) -> list[dict]:
    from ..models import Player
    q = (select(PlayerGameStat, Player.name).join(Player, Player.id == PlayerGameStat.player_id)
         .where(PlayerGameStat.match_id == match_id).order_by(PlayerGameStat.team_id, PlayerGameStat.minutes.desc()))
    return [{"player_id": s.player_id, "name": n, "team_id": s.team_id, "starter": s.starter, "dnp": s.did_not_play, "minutes": s.minutes,
             "points": s.points, "rebounds": s.rebounds, "assists": s.assists, "threes_made": s.threes_made, "steals": s.steals,
             "blocks": s.blocks, "turnovers": s.turnovers, "plus_minus": s.plus_minus} for s, n in db.execute(q).all()]
