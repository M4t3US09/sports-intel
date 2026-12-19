"""Prediction storage (pre-event) and resolution (post-event).

Targets
  player (NBA): points, rebounds, assists, threes_made, pra       kind=count
  match  (NBA): home_win (categorical), total_points (continuous)
  match  (football): result_1x2 (categorical), btts (categorical), total_goals, total_corners, total_cards,
                     total_shots, total_shots_on_target (count)
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
from scipy import stats as sps
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import session_scope
from ..ml import distributions as D
from ..models import Competition, Match, PlayerGameStat, Prediction, TeamGameStat, utcnow
from . import model_store

log = logging.getLogger(__name__)
PLAYER_TARGETS = ["points", "rebounds", "assists", "threes_made", "pra"]
FOOTBALL_TOTALS = ["goals", "corners", "cards", "shots", "shots_on_target"]


def upsert_prediction(db: Session, **kw) -> Prediction:
    key = dict(match_id=kw["match_id"], subject_key=kw["subject_key"], target=kw["target"], model_version_id=kw["model_version_id"],
               source=kw["source"])
    row = db.scalar(select(Prediction).where(*[getattr(Prediction, k) == v for k, v in key.items()]))
    if row is None:
        row = Prediction(**key)
        db.add(row)
    elif row.resolved_at is not None:
        return row  # never overwrite an evaluated prediction
    for k, v in kw.items():
        if k not in key:
            setattr(row, k, v)
    return row


def _common(m: Match, source: str, as_of: datetime, freshness: datetime | None) -> dict:
    return {"match_id": m.id, "source": source, "as_of": as_of, "data_freshness": freshness,
            "sport": "nba" if m.competition.key == "nba" else "football", "competition_key": m.competition.key,
            "horizon_hours": round((m.start_time - as_of).total_seconds() / 3600, 1)}


def store_nba_match(db: Session, m: Match, source: str = "live", as_of: datetime | None = None, team_model=None, mv_id=None) -> int:
    as_of = as_of or datetime.utcnow()
    if team_model is None:
        team_model, mv_id, _ = model_store.nba_team_model()
    p = team_model.predict(m.home_team_id, m.away_team_id, m.neutral_site)
    c = _common(m, source, as_of, None)
    upsert_prediction(db, **c, subject_type="match", subject_key="m", target="home_win", kind="categorical",
                      probabilities=p["probabilities"], expected_value=p["expected_margin"], std=p["margin_std"],
                      confidence=p["confidence"], factors=p["factors"], model_version_id=mv_id)
    upsert_prediction(db, **c, subject_type="match", subject_key="m", target="total_points", kind="continuous",
                      expected_value=p["expected_total"], std=p["total_std"], interval_low=p["total_interval_80"][0],
                      interval_high=p["total_interval_80"][1], interval_level=0.8, probabilities=p["total_over"],
                      confidence=p["confidence"], factors=p["factors"], model_version_id=mv_id)
    return 2


def store_nba_players(db: Session, m: Match, projections: dict, source: str = "live", as_of: datetime | None = None) -> int:
    as_of = as_of or datetime.utcnow()
    n = 0
    base_s, base_l = model_store.baseline_id("baseline_season_avg"), model_store.baseline_id("baseline_last10")
    for pid, pj in projections.items():
        c = _common(m, source, as_of, datetime.fromisoformat(pj["data_freshness"]) if pj.get("data_freshness") else None)
        for t in PLAYER_TARGETS:
            pr = pj["projections"][t]
            upsert_prediction(db, **c, subject_type="player", subject_key=f"p:{pid}", player_id=pid, team_id=pj["team_id"], target=t,
                              kind="count", expected_value=pr["expected"], std=pr["std"], interval_low=pr["interval"][0],
                              interval_high=pr["interval"][1], interval_level=0.8, probabilities=pr["probabilities"],
                              confidence=pr["confidence"], confidence_score=pr["confidence_score"], factors=pr["factors"][:6],
                              evidence={"season_avg": pr.get("season_avg"), "last10_avg": pr.get("last10_avg")},
                              model_version_id=pj["model"]["model_version_id"])
            for bid, val in ((base_s, pr.get("season_avg")), (base_l, pr.get("last10_avg"))):
                if val is None or not np.isfinite(val):
                    continue
                dist = sps.poisson(max(val, 0.01))
                lo, hi = D.interval(dist)
                upsert_prediction(db, **c, subject_type="player", subject_key=f"p:{pid}", player_id=pid, team_id=pj["team_id"], target=t,
                                  kind="count", expected_value=float(val), std=float(np.sqrt(max(val, 0.01))), interval_low=lo, interval_high=hi,
                                  interval_level=0.8, probabilities=D.threshold_table(dist, t, val), model_version_id=bid)
            n += 1
    return n


def store_football_match(db: Session, m: Match, source: str = "live", as_of: datetime | None = None, model=None, mv_id=None,
                         base_rates: dict | None = None) -> int:
    as_of = as_of or datetime.utcnow()
    if model is None:
        model, mv_id, _ = model_store.football_model()
    if m.home_team_id not in model.design.ti or m.away_team_id not in model.design.ti:
        return 0
    p = model.predict(m.home_team_id, m.away_team_id, m.competition.key, m.neutral_site, pd.Timestamp(m.start_time))
    g = p["goals"]
    c = _common(m, source, as_of, None)
    upsert_prediction(db, **c, subject_type="match", subject_key="m", target="result_1x2", kind="categorical",
                      probabilities={"home": g["home"], "draw": g["draw"], "away": g["away"]}, confidence=p["confidence"], model_version_id=mv_id,
                      evidence={"home_expected_goals": g["home_expected"], "away_expected_goals": g["away_expected"]})
    upsert_prediction(db, **c, subject_type="match", subject_key="m", target="btts", kind="categorical",
                      probabilities={"yes": g["btts"], "no": 1 - g["btts"]}, confidence=p["confidence"], model_version_id=mv_id)
    n = 2
    for s in FOOTBALL_TOTALS:
        st = p["stats"].get(s)
        if not st:
            continue
        tot = st["total"]
        upsert_prediction(db, **c, subject_type="match", subject_key="m", target=f"total_{s}", kind="count",
                          expected_value=tot["expected"], std=tot.get("std"), interval_low=tot["interval"][0], interval_high=tot["interval"][1],
                          interval_level=0.8, probabilities=tot["probabilities"], confidence=p["confidence"], model_version_id=mv_id)
        n += 1
    if base_rates:
        bid = model_store.baseline_id("baseline_football_avg")
        comp_rates = base_rates.get(m.competition.key) or base_rates.get("_all")
        upsert_prediction(db, **c, subject_type="match", subject_key="m", target="result_1x2", kind="categorical",
                          probabilities=comp_rates["1x2"], model_version_id=bid)
        upsert_prediction(db, **c, subject_type="match", subject_key="m", target="btts", kind="categorical",
                          probabilities=comp_rates["btts"], model_version_id=bid)
        for s in FOOTBALL_TOTALS:
            mu = comp_rates["totals"].get(s)
            if mu is None:
                continue
            dist = sps.poisson(mu)
            lo, hi = D.interval(dist)
            upsert_prediction(db, **c, subject_type="match", subject_key="m", target=f"total_{s}", kind="count", expected_value=mu,
                              std=float(np.sqrt(mu)), interval_low=lo, interval_high=hi, interval_level=0.8,
                              probabilities=D.threshold_table(dist, f"total_{s}", mu), model_version_id=bid)
    return n


def football_base_rates(tg: pd.DataFrame, before: pd.Timestamp) -> dict:
    h = tg[(tg["date"] < before) & (tg["is_home"])]
    out = {}
    for key, grp in list(h.groupby("competition")) + [("_all", h)]:
        if len(grp) < 10:
            continue
        hg, ag = grp["goals"], grp["goals_against"]
        out[key] = {"1x2": {"home": float((hg > ag).mean()), "draw": float((hg == ag).mean()), "away": float((hg < ag).mean())},
                    "btts": {"yes": float(((hg > 0) & (ag > 0)).mean()), "no": float(1 - ((hg > 0) & (ag > 0)).mean())},
                    "totals": {s: float((grp[s] + grp[f"{s}_against"]).mean()) for s in FOOTBALL_TOTALS
                               if s in grp and f"{s}_against" in grp and grp[s].notna().any()}}
    return out


def predict_upcoming(days: int = 3) -> dict:
    """Store live predictions for every scheduled match in the next `days` days."""
    now = datetime.utcnow()
    counts = {"nba_matches": 0, "nba_players": 0, "football_matches": 0, "errors": []}
    with session_scope() as db:
        matches = db.scalars(select(Match).where(Match.status == "scheduled", Match.start_time > now,
                                                 Match.start_time < now + timedelta(days=days))).all()
        nba_ms = [m for m in matches if m.competition.key == "nba"]
        fb_ms = [m for m in matches if m.competition.key != "nba"]
        if nba_ms:
            try:
                tm, tid, _ = model_store.nba_team_model()
                from .nba_projection import project_players
                for m in nba_ms:
                    store_nba_match(db, m, team_model=tm, mv_id=tid)
                    counts["nba_matches"] += 1
                    counts["nba_players"] += store_nba_players(db, m, project_players(db, m, min_minutes=15))
            except Exception as e:
                log.exception("nba predictions failed")
                counts["errors"].append(f"nba: {e}")
        if fb_ms:
            try:
                fm, fid, tg = model_store.football_model()
                rates = football_base_rates(tg, pd.Timestamp(now))
                for m in fb_ms:
                    if store_football_match(db, m, model=fm, mv_id=fid, base_rates=rates):
                        counts["football_matches"] += 1
            except Exception as e:
                log.exception("football predictions failed")
                counts["errors"].append(f"football: {e}")
    return counts


# --------------------------------------------------------------------------- resolution
def _actual(db: Session, p: Prediction, m: Match, cache: dict) -> tuple[float | None, str | None]:
    if p.subject_type == "player":
        s = cache.get(("pgs", m.id, p.player_id))
        if s is None:
            s = db.scalar(select(PlayerGameStat).where(PlayerGameStat.match_id == m.id, PlayerGameStat.player_id == p.player_id))
            cache[("pgs", m.id, p.player_id)] = s or False
        if not s or s.did_not_play or not s.minutes:
            return None, "dnp"
        if p.target == "pra":
            parts = [s.points, s.rebounds, s.assists]
            return (None, "missing") if None in parts else (float(sum(parts)), None)
        v = getattr(s, p.target, None)
        return (None, "missing") if v is None else (float(v), None)
    tgs = cache.get(("tgs", m.id))
    if tgs is None:
        tgs = {t.is_home: t for t in db.scalars(select(TeamGameStat).where(TeamGameStat.match_id == m.id))}
        cache[("tgs", m.id)] = tgs
    hs, as_ = m.home_score, m.away_score
    if p.target == "home_win":
        return float(hs - as_), "home" if hs > as_ else "away"
    if p.target == "total_points":
        return float(hs + as_), None
    if p.target == "result_1x2":
        return float(hs - as_), "home" if hs > as_ else "away" if hs < as_ else "draw"
    if p.target == "btts":
        return None, "yes" if hs > 0 and as_ > 0 else "no"
    if p.target.startswith("total_"):
        stat = p.target[len("total_"):]
        if stat == "goals":
            return float(hs + as_), None
        if True in tgs and False in tgs:
            a, b = tgs[True].stats.get(stat), tgs[False].stats.get(stat)
            if a is not None and b is not None:
                return float(a + b), None
        return None, "missing"
    return None, "unknown_target"


def resolve_pending(db: Session) -> int:
    rows = db.execute(select(Prediction, Match).join(Match, Match.id == Prediction.match_id)
                      .where(Prediction.resolved_at.is_(None), Match.status.in_(("final", "canceled", "postponed")))).all()
    cache: dict = {}
    now = utcnow()
    for p, m in rows:
        if m.status != "final":
            p.actual_outcome, p.resolved_at = m.status, now
            continue
        val, outcome = _actual(db, p, m, cache)
        p.actual_value, p.actual_outcome, p.resolved_at = val, outcome, now
    return len(rows)


def resolve_all() -> int:
    with session_scope() as db:
        return resolve_pending(db)
