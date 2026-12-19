"""NBA player projection model (ensemble).

  structural_s = minutes_proj × rate_s × defence_factor_s × pace_factor × home/b2b multipliers
      minutes_proj = 0.6·EWMA(min) + 0.4·season(min)
      rate_s       = empirical-Bayes blend of EWMA and season per-minute rates, shrunk to the league rate
      multipliers  = estimated from training data (ratio of actual to structural by group)
  xgb_s          = XGBoost (Poisson objective) on lagged form, role, opponent, pace, rest and structural_s
  mean_s         = w_s·xgb_s + (1 − w_s)·structural_s   (w_s chosen on a chronological validation slice)
  distribution   = negative binomial, variance = shrinkage of player-specific forecast-error variance
                   toward a global var(μ) = a·μ + b·μ² curve fitted on validation residuals
  combos (PRA…)  = Gaussian-copula Monte Carlo over component marginals with league residual correlations
"""
from __future__ import annotations

import hashlib
import logging
import pickle
import threading
from datetime import datetime

import numpy as np
import pandas as pd
from sqlalchemy import select

from ..analytics.frames import NBA_COMBOS, NBA_STATS, data_version, nba_player_games, team_games
from ..config import DATA_DIR
from ..db import session_scope
from ..models import ModelVersion, utcnow
from . import nba_features as F

log = logging.getLogger(__name__)
VERSION = "1.0.0"
MODEL_KEY = "nba_player"
MIN_PRIOR_GAMES = 3

try:
    from xgboost import XGBRegressor
    HAVE_XGB = True
except Exception:  # pragma: no cover
    from sklearn.ensemble import HistGradientBoostingRegressor
    HAVE_XGB = False


def _gbm():
    if HAVE_XGB:
        return XGBRegressor(n_estimators=350, max_depth=4, learning_rate=0.04, subsample=0.8, colsample_bytree=0.8,
                            min_child_weight=5, objective="count:poisson", n_jobs=4, verbosity=0)
    return HistGradientBoostingRegressor(loss="poisson", max_iter=300, learning_rate=0.05, max_depth=4)


class NBAPlayerModel:
    def __init__(self):
        self.gbm: dict[str, object] = {}
        self.weights: dict[str, float] = {}
        self.lg_rate: dict[str, float] = {}
        self.mult: dict[str, dict[str, float]] = {}
        self.var_coef: dict[str, tuple[float, float]] = {}
        self.corr: np.ndarray | None = None
        self.metrics: dict = {}
        self.trained_at: datetime | None = None
        self.training_rows = 0
        self.cutoff: pd.Timestamp | None = None

    # ------------------------------------------------------------------ structural part
    def minutes_proj(self, f: pd.DataFrame) -> pd.Series:
        a = self.blend.get("minutes", 0.6) if hasattr(self, "blend") else 0.6
        return (a * f["ewm_min"] + (1 - a) * f["season_min"]).fillna(f["l5_min"])

    def _struct_raw(self, f: pd.DataFrame, s: str, a_rate: float | None = None) -> pd.Series:
        min_proj = self.minutes_proj(f)
        a = a_rate if a_rate is not None else (self.blend.get(s, 0.6) if hasattr(self, "blend") else 0.6)
        rate = (a * f[f"rate_ewm_{s}"] + (1 - a) * f[f"rate_season_{s}"])
        n = f["n_prev"].clip(lower=0)
        lg = self.lg_rate.get(s, float(np.nanmedian(rate)) if rate.notna().any() else 0.0)
        rate = ((n * rate.fillna(lg)) + 3 * lg) / (n + 3)
        return (min_proj * rate * f[f"def_factor_{s}"] * f["pace_factor"]).clip(lower=0)

    def apply_structural(self, f: pd.DataFrame) -> pd.DataFrame:
        for s in NBA_STATS:
            raw = self._struct_raw(f, s)
            m = self.mult.get(s, {})
            home = np.where(f["is_home_f"] > 0.5, m.get("home", 1.0), m.get("away", 1.0))
            b2b = np.where(f["b2b"] > 0.5, m.get("b2b", 1.0), 1.0)
            f[f"struct_{s}"] = raw * m.get("all", 1.0) * home * b2b
        return f

    # ------------------------------------------------------------------ fit
    def fit(self, feats: pd.DataFrame, cutoff: pd.Timestamp | None = None) -> "NBAPlayerModel":
        tr = feats[(~feats["pseudo"]) & (feats["n_prev"] >= MIN_PRIOR_GAMES)]
        if cutoff is not None:
            tr = tr[tr["date"] < cutoff]
        tr = tr.copy()
        if len(tr) < 400:
            raise ValueError(f"insufficient training rows ({len(tr)})")
        self.cutoff = cutoff
        # recency-vs-season blend weights learned from data (RMSE on all training rows; features are lagged)
        grid = np.linspace(0, 1, 11)
        self.blend = {}
        mt = tr["minutes"].astype(float)
        self.blend["minutes"] = float(min(grid, key=lambda a: np.nanmean(
            ((a * tr["ewm_min"] + (1 - a) * tr["season_min"]).fillna(tr["l5_min"]) - mt) ** 2)))
        for s in NBA_STATS:
            r = (0.5 * tr[f"rate_ewm_{s}"] + 0.5 * tr[f"rate_season_{s}"])
            self.lg_rate[s] = float(np.nanmedian(r))
        for s in NBA_STATS:
            y = tr[s].astype(float)

            def sse(a):
                raw = self._struct_raw(tr, s, a)
                k = np.nansum(y * raw) / max(np.nansum(raw * raw), 1e-9)  # best scale, so blend choice is scale-free
                return float(np.nanmean((k * raw - y) ** 2))
            self.blend[s] = float(min(grid, key=sse))
        for s in NBA_STATS:
            raw = self._struct_raw(tr, s)
            y = tr[s].astype(float)
            ok = raw.notna() & y.notna()
            r_all = y[ok].sum() / max(raw[ok].sum(), 1e-9)
            mh = ok & (tr["is_home_f"] > 0.5)
            ma = ok & (tr["is_home_f"] <= 0.5)
            mb = ok & (tr["b2b"] > 0.5)
            ratio = lambda mask: (y[mask].sum() / max(raw[mask].sum(), 1e-9) / r_all) if mask.sum() > 200 else 1.0
            self.mult[s] = {"all": float(r_all), "home": float(ratio(mh)), "away": float(ratio(ma)), "b2b": float(ratio(mb))}
        tr = self.apply_structural(tr)

        dates = np.sort(tr["date"].unique())
        split = dates[int(len(dates) * 0.8)]
        fit_part, val_part = tr[tr["date"] < split], tr[tr["date"] >= split]
        resid_cols = {}
        metrics = {}
        for s in NBA_STATS:
            cols = F.feature_columns(s)
            ok_fit = fit_part[s].notna()
            ok_val = val_part[s].notna()
            m = _gbm()
            m.fit(fit_part.loc[ok_fit, cols], fit_part.loc[ok_fit, s])
            pv = np.clip(m.predict(val_part.loc[ok_val, cols]), 0, None)
            yv = val_part.loc[ok_val, s].to_numpy(float)
            sv = val_part.loc[ok_val, f"struct_{s}"].to_numpy(float)
            best = (1e9, 0.5)
            for w in np.linspace(0, 1, 11):
                rmse = float(np.sqrt(np.mean((w * pv + (1 - w) * sv - yv) ** 2)))
                best = min(best, (rmse, w))
            self.weights[s] = float(best[1])
            blend = best[1] * pv + (1 - best[1]) * sv
            season_v = val_part.loc[ok_val, f"season_{s}"].to_numpy(float)
            l10_v = val_part.loc[ok_val, f"l10_{s}"].to_numpy(float)
            rm = lambda pred: round(float(np.sqrt(np.nanmean((pred - yv) ** 2))), 3)
            res2 = (yv - blend) ** 2
            X = np.column_stack([blend, blend ** 2])
            coef, *_ = np.linalg.lstsq(X, res2, rcond=None)
            a, b = float(max(coef[0], 1.0)), float(max(coef[1], 0.0))
            self.var_coef[s] = (a, b)
            metrics[s] = {
                "val_rows": int(len(yv)),
                "rmse_ensemble": rm(blend), "rmse_structural": rm(sv), "rmse_gbm": rm(pv), "rmse_season_avg": rm(season_v), "rmse_last10": rm(l10_v),
                "mae_ensemble": round(float(np.mean(np.abs(blend - yv))), 3), "mae_season_avg": round(float(np.nanmean(np.abs(season_v - yv))), 3),
                "mae_last10": round(float(np.nanmean(np.abs(l10_v - yv))), 3),
                "gbm_weight": round(self.weights[s], 2), "recency_weight": self.blend[s], "var_coef": [round(a, 3), round(b, 4)],
            }
            resid_cols[s] = (tr[s] - tr[f"ewm_{s}"])
            full = _gbm()
            okf = tr[s].notna()
            full.fit(tr.loc[okf, cols], tr.loc[okf, s])
            self.gbm[s] = full
        self.corr = pd.DataFrame(resid_cols).corr().reindex(index=NBA_STATS, columns=NBA_STATS).fillna(0).to_numpy().copy()
        np.fill_diagonal(self.corr, 1.0)
        self.metrics = {"validation_split_date": str(pd.Timestamp(split).date()), "per_stat": metrics,
                        "engine": "xgboost" if HAVE_XGB else "sklearn-hgb"}
        self.trained_at = utcnow()
        self.training_rows = int(len(tr))
        return self

    # ------------------------------------------------------------------ predict
    def predict(self, f: pd.DataFrame) -> pd.DataFrame:
        f = self.apply_structural(f.copy())
        for s in NBA_STATS:
            cols = F.feature_columns(s)
            g = np.clip(self.gbm[s].predict(f[cols]), 0, None)
            w = self.weights.get(s, 0.5)
            f[f"gbm_{s}"] = g
            f[f"mu_{s}"] = w * g + (1 - w) * f[f"struct_{s}"].to_numpy(float)
            a, b = self.var_coef.get(s, (1.2, 0.02))
            vg = a * f[f"mu_{s}"] + b * f[f"mu_{s}"] ** 2
            nv = f["n_prev"].clip(upper=20)
            vp = f[f"var_{s}"].fillna(vg)
            f[f"varp_{s}"] = np.maximum((nv * vp + 10 * vg) / (nv + 10), f[f"mu_{s}"] * 1.0)
        return f

    def combo_corr(self, parts: list[str]) -> np.ndarray:
        idx = [NBA_STATS.index(p) for p in parts]
        return self.corr[np.ix_(idx, idx)] if self.corr is not None else np.eye(len(parts))

    @property
    def fingerprint(self) -> str:
        return hashlib.sha1(f"{VERSION}|{self.trained_at}|{self.training_rows}".encode()).hexdigest()[:10]


# ---------------------------------------------------------------------- serving cache
_cache: dict = {}
_lock = threading.Lock()
MODEL_DIR = DATA_DIR / "models"


def _register(model: NBAPlayerModel) -> int:
    with session_scope() as db:
        mv = db.scalar(select(ModelVersion).where(ModelVersion.key == MODEL_KEY, ModelVersion.version == VERSION))
        if mv is None:
            mv = ModelVersion(key=MODEL_KEY, version=VERSION, sport="nba", description=__doc__.strip())
            db.add(mv)
        mv.params = {"hl_player": F.HL_PLAYER, "hl_team": F.HL_TEAM, "min_prior_games": MIN_PRIOR_GAMES, "fingerprint": model.fingerprint,
                     "weights": model.weights, "multipliers": model.mult}
        mv.trained_at, mv.training_rows, mv.metrics = model.trained_at, model.training_rows, model.metrics
        db.flush()
        return mv.id


def get_model(force: bool = False) -> tuple[NBAPlayerModel, pd.DataFrame, int]:
    """Model trained on all finished games in the DB, plus the feature frame. Retrains when data changes."""
    with session_scope() as db:
        ver = data_version(db)
        pg = nba_player_games(db)
        tg = team_games(db, "nba")
    with _lock:
        if not force and _cache.get("ver") == ver:
            return _cache["model"], _cache["feats"], _cache["mv_id"]
        if pg.empty or tg.empty:
            raise ValueError("no NBA data ingested yet")
        feats = F.player_features(pg, tg)
        MODEL_DIR.mkdir(parents=True, exist_ok=True)
        key = hashlib.sha1(repr(ver).encode()).hexdigest()[:12]
        path = MODEL_DIR / f"nba_player_{VERSION}_{key}.pkl"
        model = None
        if path.exists() and not force:
            try:
                model = pickle.loads(path.read_bytes())
            except Exception:
                model = None
        if model is None:
            model = NBAPlayerModel().fit(feats)
            path.write_bytes(pickle.dumps(model))
            for old in MODEL_DIR.glob("nba_player_*.pkl"):
                if old != path:
                    old.unlink(missing_ok=True)
        mv_id = _register(model)
        _cache.update(ver=ver, model=model, feats=feats, mv_id=mv_id, pg=pg, tg=tg)
        return model, feats, mv_id


def cached_frames() -> tuple[pd.DataFrame, pd.DataFrame]:
    get_model()
    return _cache["pg"], _cache["tg"]


def train_and_register() -> dict:
    model, _, mv_id = get_model(force=True)
    return {"model_version_id": mv_id, "rows": model.training_rows, "metrics": model.metrics}


COMBOS = NBA_COMBOS
