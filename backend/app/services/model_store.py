"""Trained-model cache keyed by data version + model version registry rows."""
from __future__ import annotations

import threading

from sqlalchemy import select

from ..analytics.frames import data_version, team_games
from ..db import session_scope
from ..ml import football as FB
from ..ml import nba_team as NT
from ..models import ModelVersion, utcnow

_lock = threading.Lock()
_cache: dict[str, tuple] = {}

BASELINES = {
    "baseline_season_avg": ("nba", "Baseline: player's season-to-date average with a Poisson distribution."),
    "baseline_last10": ("nba", "Baseline: player's last-10-game average with a Poisson distribution."),
    "baseline_football_avg": ("football", "Baseline: league-average base rates (home/draw/away frequencies, mean totals) from prior matches."),
    "market_close_devig": ("all", "Benchmark: latest (closing) market price with the margin removed proportionally."),
}


def register(key: str, version: str, sport: str, description: str, params: dict | None = None, metrics: dict | None = None,
             rows: int | None = None, baseline: bool = False) -> int:
    with session_scope() as db:
        mv = db.scalar(select(ModelVersion).where(ModelVersion.key == key, ModelVersion.version == version))
        if mv is None:
            mv = ModelVersion(key=key, version=version, sport=sport, description=description, is_baseline=baseline)
            db.add(mv)
        if params is not None:
            mv.params = params
        if metrics is not None:
            mv.metrics = metrics
        if rows is not None:
            mv.training_rows, mv.trained_at = rows, utcnow()
        db.flush()
        return mv.id


def baseline_id(key: str) -> int:
    sport, desc = BASELINES[key]
    return register(key, "1.0.0", sport, desc, baseline=True)


def _get(name: str, sport: str, builder):
    with session_scope() as db:
        ver = data_version(db)
        tg = team_games(db, sport)
    with _lock:
        hit = _cache.get(name)
        if hit and hit[0] == ver:
            return hit[1], hit[2], tg
    model = builder(tg)
    with _lock:
        _cache[name] = (ver, model, getattr(model, "_mv_id", None))
    return model, model._mv_id, tg


def football_model():
    def build(tg):
        m = FB.FootballModel().fit(tg)
        m._mv_id = register(FB.MODEL_KEY, FB.VERSION, "football", FB.__doc__.strip(),
                            params={"half_life_days": FB.HALF_LIFE_DAYS, "alpha": m.alpha, "dispersion": m.phi, "rho": m.rho},
                            rows=m.n_rows)
        return m
    return _get("football", "football", build)


def nba_team_model():
    def build(tg):
        m = NT.NBATeamModel().fit(tg)
        m._mv_id = register(NT.MODEL_KEY, NT.VERSION, "nba", NT.__doc__.strip(),
                            params={"half_life_days": NT.HALF_LIFE_DAYS, "alpha": NT.ALPHA, "home": m.home, "sigma": m.sigma, "rho": m.rho},
                            rows=m.n_rows)
        return m
    return _get("nba_team", "nba", build)
