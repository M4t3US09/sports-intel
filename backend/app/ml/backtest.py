"""Walk-forward backtests. Models are re-fitted at each window start using ONLY data before it; features are
lagged by construction. Results are stored as predictions with source='backtest' and resolved immediately.
They are labelled retrospective everywhere in the UI, separate from live predictions stored before events."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
from scipy import stats as sps
from sqlalchemy import delete, insert, select

from ..analytics.frames import NBA_COMBOS, nba_player_games, team_games
from ..db import session_scope
from ..models import Competition, Match, Prediction, utcnow
from ..services import model_store
from ..services.predictions import FOOTBALL_TOTALS, PLAYER_TARGETS, football_base_rates
from . import distributions as D
from . import football as FB
from . import nba_features as F
from . import nba_player as NP
from . import nba_team as NT

log = logging.getLogger(__name__)


def _windows(start: pd.Timestamp, end: pd.Timestamp, step_days: int) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    out, w = [], start
    while w < end:
        out.append((w, min(w + pd.Timedelta(days=step_days), end)))
        w += pd.Timedelta(days=step_days)
    return out


def _base_row(match_id, start_time, comp, sport, source="backtest"):
    as_of = (pd.Timestamp(start_time) - pd.Timedelta(hours=1)).to_pydatetime()
    return {"match_id": int(match_id), "source": source, "sport": sport, "competition_key": comp, "as_of": as_of,
            "horizon_hours": 1.0, "created_at": utcnow(), "resolved_at": utcnow(), "factors": [], "evidence": {}}


def _bulk(rows: list[dict], mv_ids: list[int], match_ids: list[int]) -> None:
    with session_scope() as db:
        for i in range(0, len(match_ids), 500):
            db.execute(delete(Prediction).where(Prediction.source == "backtest", Prediction.model_version_id.in_(mv_ids),
                                                Prediction.match_id.in_(match_ids[i:i + 500])))
        for i in range(0, len(rows), 2000):
            db.execute(insert(Prediction), rows[i:i + 2000])


def backtest_nba(days: int = 35, step_days: int = 14) -> dict:
    with session_scope() as db:
        pg = nba_player_games(db)
        tg = team_games(db, "nba")
    feats = F.player_features(pg, tg)
    end = feats["date"].max() + pd.Timedelta(days=1)
    start = end - pd.Timedelta(days=days)
    mv_model = model_store.register(NP.MODEL_KEY, NP.VERSION, "nba", NP.__doc__.strip())
    mv_team = model_store.register(NT.MODEL_KEY, NT.VERSION, "nba", NT.__doc__.strip())
    b_season, b_l10 = model_store.baseline_id("baseline_season_avg"), model_store.baseline_id("baseline_last10")
    rows, match_ids = [], set()
    for w0, w1 in _windows(start, end, step_days):
        model = NP.NBAPlayerModel().fit(feats, cutoff=w0)
        win = feats[(feats["date"] >= w0) & (feats["date"] < w1) & (feats["n_prev"] >= 5) & (~feats["pseudo"])]
        if win.empty:
            continue
        pr = model.predict(win.copy())
        for _, r in pr.iterrows():
            match_ids.add(int(r["match_id"]))
            base = _base_row(r["match_id"], r["date"], "nba", "nba")
            mus, vars_ = {}, {}
            for t in PLAYER_TARGETS:
                actual = r.get(t)
                if t in NBA_COMBOS:
                    parts = NBA_COMBOS[t]
                    mu = float(sum(r[f"mu_{p}"] for p in parts))
                    cov = model.combo_corr(parts) * np.sqrt(np.outer([r[f"varp_{p}"] for p in parts], [r[f"varp_{p}"] for p in parts]))
                    var = float(cov.sum())
                    actual = float(sum(r[p] for p in parts))
                    season_v = float(sum(r[f"season_{p}"] for p in parts))
                    l10_v = float(sum(r[f"l10_{p}"] for p in parts))
                else:
                    mu, var = float(r[f"mu_{t}"]), float(r[f"varp_{t}"])
                    season_v, l10_v = float(r[f"season_{t}"]), float(r[f"l10_{t}"])
                if pd.isna(actual):
                    continue
                for mv, m_, v_ in ((mv_model, mu, var), (b_season, season_v, None), (b_l10, l10_v, None)):
                    if not np.isfinite(m_):
                        continue
                    dist = D.count_dist(m_, v_ if v_ is not None else m_)
                    lo, hi = D.interval(dist)
                    rows.append({**base, "subject_type": "player", "subject_key": f"p:{int(r['player_id'])}", "player_id": int(r["player_id"]),
                                 "team_id": int(r["team_id"]), "target": t, "kind": "count", "expected_value": m_,
                                 "std": float(np.sqrt(v_ if v_ is not None else max(m_, 1e-6))), "interval_low": lo, "interval_high": hi,
                                 "interval_level": 0.8, "probabilities": D.threshold_table(dist, t, m_), "model_version_id": mv,
                                 "actual_value": float(actual)})
    # team model: refit per day (cheap ridge)
    games = tg[(tg["date"] >= start) & (tg["is_home"])].sort_values("date")
    for day, grp in games.groupby(games["date"].dt.floor("D")):
        try:
            tm = NT.NBATeamModel().fit(tg, cutoff=day)
        except ValueError:
            continue
        for _, g in grp.iterrows():
            p = tm.predict(int(g["team_id"]), int(g["opponent_id"]))
            hs, as_ = g["points"], g["points_against"]
            if pd.isna(hs) or pd.isna(as_):
                continue
            match_ids.add(int(g["match_id"]))
            base = _base_row(g["match_id"], g["date"], "nba", "nba")
            rows.append({**base, "subject_type": "match", "subject_key": "m", "target": "home_win", "kind": "categorical",
                         "probabilities": p["probabilities"], "expected_value": p["expected_margin"], "std": p["margin_std"],
                         "model_version_id": mv_team, "actual_value": float(hs - as_), "actual_outcome": "home" if hs > as_ else "away"})
            rows.append({**base, "subject_type": "match", "subject_key": "m", "target": "total_points", "kind": "continuous",
                         "expected_value": p["expected_total"], "std": p["total_std"], "interval_low": p["total_interval_80"][0],
                         "interval_high": p["total_interval_80"][1], "interval_level": 0.8, "probabilities": p["total_over"],
                         "model_version_id": mv_team, "actual_value": float(hs + as_)})
    _bulk(rows, [mv_model, mv_team, b_season, b_l10], sorted(match_ids))
    return {"rows": len(rows), "matches": len(match_ids), "window": [str(start.date()), str(end.date())], "step_days": step_days}


def backtest_football(days: int = 70, step_days: int = 7) -> dict:
    with session_scope() as db:
        tg = team_games(db, "football")
    end = tg["date"].max() + pd.Timedelta(days=1)
    start = end - pd.Timedelta(days=days)
    mv = model_store.register(FB.MODEL_KEY, FB.VERSION, "football", FB.__doc__.strip())
    bid = model_store.baseline_id("baseline_football_avg")
    rows, match_ids = [], set()
    alphas = None
    for w0, w1 in _windows(start, end, step_days):
        model = FB.FootballModel().fit(tg, cutoff=w0, fixed_alpha=alphas)  # prior strength chosen once (on pre-window data)
        alphas = model.alpha
        rates = football_base_rates(tg, w0)
        home_rows = tg[(tg["date"] >= w0) & (tg["date"] < w1) & (tg["is_home"])]
        for _, g in home_rows.iterrows():
            h, a = int(g["team_id"]), int(g["opponent_id"])
            if h not in model.design.ti or a not in model.design.ti or pd.isna(g["goals"]):
                continue
            p = model.predict(h, a, g["competition"], bool(g.get("neutral_site") or False), g["date"])
            gl = p["goals"]
            hs, as_ = g["goals"], g["goals_against"]
            outcome = "home" if hs > as_ else "away" if hs < as_ else "draw"
            btts = "yes" if hs > 0 and as_ > 0 else "no"
            match_ids.add(int(g["match_id"]))
            base = _base_row(g["match_id"], g["date"], g["competition"], "football")
            cr = rates.get(g["competition"]) or rates.get("_all")
            rows.append({**base, "subject_type": "match", "subject_key": "m", "target": "result_1x2", "kind": "categorical", "model_version_id": mv,
                         "probabilities": {"home": gl["home"], "draw": gl["draw"], "away": gl["away"]}, "actual_value": float(hs - as_),
                         "actual_outcome": outcome})
            rows.append({**base, "subject_type": "match", "subject_key": "m", "target": "btts", "kind": "categorical", "model_version_id": mv,
                         "probabilities": {"yes": gl["btts"], "no": 1 - gl["btts"]}, "actual_outcome": btts})
            if cr:
                rows.append({**base, "subject_type": "match", "subject_key": "m", "target": "result_1x2", "kind": "categorical",
                             "model_version_id": bid, "probabilities": cr["1x2"], "actual_value": float(hs - as_), "actual_outcome": outcome})
                rows.append({**base, "subject_type": "match", "subject_key": "m", "target": "btts", "kind": "categorical",
                             "model_version_id": bid, "probabilities": cr["btts"], "actual_outcome": btts})
            for s in FOOTBALL_TOTALS:
                st = p["stats"].get(s)
                act_h, act_a = g.get(s), g.get(f"{s}_against")
                if not st or pd.isna(act_h) or pd.isna(act_a):
                    continue
                tot = st["total"]
                actual = float(act_h + act_a)
                rows.append({**base, "subject_type": "match", "subject_key": "m", "target": f"total_{s}", "kind": "count", "model_version_id": mv,
                             "expected_value": tot["expected"], "std": tot.get("std"), "interval_low": tot["interval"][0],
                             "interval_high": tot["interval"][1], "interval_level": 0.8, "probabilities": tot["probabilities"],
                             "actual_value": actual})
                mu = (cr or {}).get("totals", {}).get(s)
                if mu:
                    dist = sps.poisson(mu)
                    lo, hi = D.interval(dist)
                    rows.append({**base, "subject_type": "match", "subject_key": "m", "target": f"total_{s}", "kind": "count",
                                 "model_version_id": bid, "expected_value": mu, "std": float(np.sqrt(mu)), "interval_low": lo, "interval_high": hi,
                                 "interval_level": 0.8, "probabilities": D.threshold_table(dist, f"total_{s}", mu), "actual_value": actual})
    _bulk(rows, [mv, bid], sorted(match_ids))
    return {"rows": len(rows), "matches": len(match_ids), "window": [str(start.date()), str(end.date())], "step_days": step_days}
