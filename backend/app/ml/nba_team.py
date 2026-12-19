"""NBA game model: time-decayed ridge regression of points on offence/defence ratings + home court.

  points(team, opp) = μ + off_team − def_opp + h·home + ε,   ε ~ N(0, σ²), corr(ε_home, ε_away) = ρ
  margin ~ N(μ_h − μ_a, 2σ²(1 − ρ)),  total ~ N(μ_h + μ_a, 2σ²(1 + ρ))
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import sparse
from scipy import stats as sps
from sklearn.linear_model import Ridge

VERSION = "1.0.0"
MODEL_KEY = "nba_team"
HALF_LIFE_DAYS = 60
ALPHA = 8.0


class NBATeamModel:
    def fit(self, tg: pd.DataFrame, cutoff: pd.Timestamp | None = None) -> "NBATeamModel":
        df = tg[tg["season_type"].isin(["regular", "playoffs", "play-in"])].dropna(subset=["points"])
        if cutoff is not None:
            df = df[df["date"] < cutoff]
        if len(df) < 200:
            raise ValueError("insufficient NBA team games")
        self.teams = sorted(set(df["team_id"]) | set(df["opponent_id"]))
        idx = {t: i for i, t in enumerate(self.teams)}
        n, k = len(df), len(self.teams)
        rows = np.arange(n)
        X = sparse.hstack([
            sparse.csr_matrix((np.ones(n), (rows, df["team_id"].map(idx))), shape=(n, k)),
            sparse.csr_matrix((-np.ones(n), (rows, df["opponent_id"].map(idx))), shape=(n, k)),
            sparse.csr_matrix(df["is_home"].astype(float).to_numpy()[:, None]),
        ]).tocsr()
        ref = cutoff if cutoff is not None else df["date"].max() + pd.Timedelta(days=1)
        age = (ref - df["date"]).dt.total_seconds() / 86400
        w = 0.5 ** (age / HALF_LIFE_DAYS)
        y = df["points"].astype(float).to_numpy()
        m = Ridge(alpha=ALPHA).fit(X, y, sample_weight=w)
        self.mu, self.off, self.defn, self.home = float(m.intercept_), m.coef_[:k], m.coef_[k:2 * k], float(m.coef_[-1])
        res = y - m.predict(X)
        self.sigma = float(np.sqrt(np.average(res ** 2, weights=w)))
        d2 = df.assign(res=res)[["match_id", "is_home", "res"]]
        piv = d2.pivot_table(index="match_id", columns="is_home", values="res")
        self.rho = float(np.clip(piv.corr().iloc[0, 1], -0.2, 0.6)) if piv.shape[1] == 2 and len(piv) > 30 else 0.1
        self.games = df.groupby("team_id").size().to_dict()
        self.idx = idx
        self.cutoff = cutoff
        self.n_rows = n
        return self

    def rating(self, team_id: int) -> dict:
        i = self.idx.get(team_id)
        if i is None:
            return {"off": 0.0, "def": 0.0, "net": 0.0, "games": 0}
        return {"off": round(float(self.off[i]), 2), "def": round(float(self.defn[i]), 2), "net": round(float(self.off[i] + self.defn[i]), 2),
                "games": int(self.games.get(team_id, 0))}

    def predict(self, home_id: int, away_id: int, neutral: bool = False, total_lines: list[float] | None = None) -> dict:
        rh, ra = self.rating(home_id), self.rating(away_id)
        h = 0.0 if neutral else self.home
        mu_h = self.mu + rh["off"] - ra["def"] + h
        mu_a = self.mu + ra["off"] - rh["def"]
        sd_m = self.sigma * np.sqrt(2 * (1 - self.rho))
        sd_t = self.sigma * np.sqrt(2 * (1 + self.rho))
        margin, total = mu_h - mu_a, mu_h + mu_a
        p_home = float(sps.norm.sf(0, loc=margin, scale=sd_m))
        lines = sorted(set((total_lines or []) + [round(total / 5) * 5 + d for d in (-15, -10, -5, 0, 5, 10, 15)]))
        min_games = min(rh["games"], ra["games"])
        conf = "High" if min_games >= 20 else "Medium" if min_games >= 8 else "Low" if min_games >= 3 else "Insufficient"
        factors = [
            {"factor": "home_court", "label": "Home court", "effect": round(h, 2), "detail": f"Fitted home advantage {self.home:.1f} pts per team score"},
            {"factor": "home_offense", "label": "Home offence rating", "effect": rh["off"], "detail": "Points above average scored (time-decayed ridge)"},
            {"factor": "away_offense", "label": "Away offence rating", "effect": ra["off"], "detail": "Points above average scored"},
            {"factor": "home_defense", "label": "Home defence rating", "effect": rh["def"], "detail": "Points below average conceded"},
            {"factor": "away_defense", "label": "Away defence rating", "effect": ra["def"], "detail": "Points below average conceded"},
        ]
        return {
            "home_points": round(mu_h, 1), "away_points": round(mu_a, 1), "expected_margin": round(margin, 1), "expected_total": round(total, 1),
            "margin_std": round(sd_m, 2), "total_std": round(sd_t, 2),
            "probabilities": {"home": round(p_home, 4), "away": round(1 - p_home, 4)},
            "margin_interval_80": [round(float(sps.norm.ppf(0.1, margin, sd_m)), 1), round(float(sps.norm.ppf(0.9, margin, sd_m)), 1)],
            "total_interval_80": [round(float(sps.norm.ppf(0.1, total, sd_t)), 1), round(float(sps.norm.ppf(0.9, total, sd_t)), 1)],
            "total_over": {f"{l:g}": round(float(sps.norm.sf(l, total, sd_t)), 4) for l in lines},
            "ratings": {"home": rh, "away": ra}, "confidence": conf, "factors": factors,
        }
