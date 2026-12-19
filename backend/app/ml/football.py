"""Football match model: one Poisson GLM per statistic over all ingested competitions.

  log E[stat_team] = base_competition + home·h + attack_team − defence_opponent + γ·short_rest_team + δ·short_rest_opp

* Ratings are shared across domestic leagues and UEFA competitions (UEFA matches link the leagues).
* L2 penalty (alpha chosen on a chronological hold-out) acts as a Gaussian prior that shrinks low-sample teams to 0.
* Observations are time-decayed (half-life 120 days).
* Goals: Dixon-Coles corrected score matrix -> 1X2, totals, BTTS, clean sheets.
* Other counts: over-dispersion φ (Pearson χ²/df) -> negative binomial marginals; match totals by Monte Carlo.
* Possession: ridge regression on the same design (Gaussian, residual σ).
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import sparse
from scipy import stats as sps
from sklearn.linear_model import PoissonRegressor, Ridge

from . import distributions as D

VERSION = "1.0.0"
MODEL_KEY = "football_match"
HALF_LIFE_DAYS = 120
COUNT_STATS = ["goals", "corners", "shots", "shots_on_target", "cards", "yellow_cards", "fouls", "offsides", "saves", "tackles", "passes"]
ALPHAS = [0.0005, 0.002, 0.008, 0.03]
SIMS = 20000


class _Design:
    def __init__(self, df: pd.DataFrame):
        self.teams = sorted(set(df["team_id"]) | set(df["opponent_id"]))
        self.comps = sorted(df["competition"].unique())
        self.ti = {t: i for i, t in enumerate(self.teams)}
        self.ci = {c: i for i, c in enumerate(self.comps)}

    def matrix(self, team, opp, comp, home, rest_t, rest_o) -> sparse.csr_matrix:
        n, k, c = len(team), len(self.teams), len(self.comps)
        rows = np.arange(n)
        t_idx = np.array([self.ti.get(x, -1) for x in team])
        o_idx = np.array([self.ti.get(x, -1) for x in opp])
        c_idx = np.array([self.ci.get(x, 0) for x in comp])
        mt, mo = t_idx >= 0, o_idx >= 0
        A = sparse.csr_matrix((np.ones(mt.sum()), (rows[mt], t_idx[mt])), shape=(n, k))
        B = sparse.csr_matrix((-np.ones(mo.sum()), (rows[mo], o_idx[mo])), shape=(n, k))
        C = sparse.csr_matrix((np.ones(n), (rows, c_idx)), shape=(n, c))
        X = np.column_stack([np.asarray(home, float), (np.asarray(rest_t, float) <= 3).astype(float), (np.asarray(rest_o, float) <= 3).astype(float)])
        return sparse.hstack([A, B, C, sparse.csr_matrix(X)]).tocsr()


def _prepare(tg: pd.DataFrame) -> pd.DataFrame:
    df = tg.copy()
    df = df.sort_values("date")
    df["prev"] = df.groupby("team_id")["date"].shift(1)
    df["rest"] = ((df["date"] - df["prev"]).dt.total_seconds() / 86400).fillna(7).clip(upper=14)
    rest = df[["match_id", "team_id", "rest"]].rename(columns={"team_id": "opponent_id", "rest": "rest_opp"})
    df = df.merge(rest, on=["match_id", "opponent_id"], how="left")
    df["rest_opp"] = df["rest_opp"].fillna(7)
    df["home"] = np.where(df.get("neutral_site", False).fillna(False), 0.5, df["is_home"].astype(float))
    return df


class FootballModel:
    def fit(self, tg: pd.DataFrame, cutoff: pd.Timestamp | None = None, fixed_alpha: dict | None = None) -> "FootballModel":
        df = _prepare(tg)
        if cutoff is not None:
            df = df[df["date"] < cutoff]
        if len(df) < 300:
            raise ValueError("insufficient football matches")
        self.cutoff = cutoff
        self.design = _Design(df)
        self.team_games = df.groupby("team_id").size().to_dict()
        self.last_date = df.groupby("team_id")["date"].max().to_dict()
        ref = cutoff if cutoff is not None else df["date"].max() + pd.Timedelta(days=1)
        w_all = 0.5 ** (((ref - df["date"]).dt.total_seconds() / 86400) / HALF_LIFE_DAYS)
        X_all = self.design.matrix(df["team_id"], df["opponent_id"], df["competition"], df["home"], df["rest"], df["rest_opp"])
        self.models, self.phi, self.alpha, self.n_obs = {}, {}, {}, {}
        dates = np.sort(df["date"].unique())
        split = dates[int(len(dates) * 0.85)]
        tr_mask = (df["date"] < split).to_numpy()
        for s in COUNT_STATS:
            if s not in df.columns:
                continue
            ok = df[s].notna().to_numpy()
            if ok.sum() < 200:
                continue
            y = df[s].to_numpy(float)
            best = (np.inf, (fixed_alpha or {}).get(s, ALPHAS[1]))
            for a in ([] if fixed_alpha and s in fixed_alpha else ALPHAS):  # chronological hold-out deviance picks the prior strength
                m = PoissonRegressor(alpha=a, max_iter=400)
                mtr, mva = ok & tr_mask, ok & ~tr_mask
                if mva.sum() < 50:
                    break
                m.fit(X_all[mtr], y[mtr], sample_weight=w_all[mtr])
                mu = np.clip(m.predict(X_all[mva]), 1e-6, None)
                dev = float(np.mean(2 * (np.where(y[mva] > 0, y[mva] * np.log(y[mva] / mu), 0) - (y[mva] - mu))))
                best = min(best, (dev, a))
            m = PoissonRegressor(alpha=best[1], max_iter=400).fit(X_all[ok], y[ok], sample_weight=w_all[ok])
            mu = np.clip(m.predict(X_all[ok]), 1e-6, None)
            dof = max(ok.sum() - X_all.shape[1], 1)
            self.phi[s] = float(max(1.0, np.sum((y[ok] - mu) ** 2 / mu) / dof))
            self.models[s], self.alpha[s], self.n_obs[s] = m, best[1], int(ok.sum())
        if "possession" in df.columns:
            ok = df["possession"].notna().to_numpy()
            r = Ridge(alpha=5.0).fit(X_all[ok], df["possession"].to_numpy(float)[ok], sample_weight=w_all[ok])
            res = df["possession"].to_numpy(float)[ok] - r.predict(X_all[ok])
            self.poss, self.poss_sigma = r, float(np.sqrt(np.average(res ** 2, weights=w_all[ok])))
        else:
            self.poss = None
        # Dixon-Coles rho: profile likelihood on the training scores
        self.rho = self._fit_rho(df)
        self.n_rows = int(len(df))
        return self

    def _fit_rho(self, df: pd.DataFrame) -> float:
        if "goals" not in self.models:
            return -0.05
        h = df[df["is_home"]].merge(df[~df["is_home"]][["match_id", "goals"]].rename(columns={"goals": "goals_away"}), on="match_id")
        if len(h) < 100:
            return -0.05
        Xh = self.design.matrix(h["team_id"], h["opponent_id"], h["competition"], h["home"], h["rest"], h["rest_opp"])
        Xa = self.design.matrix(h["opponent_id"], h["team_id"], h["competition"], 1 - h["home"], h["rest_opp"], h["rest"])
        lh, la = self.models["goals"].predict(Xh), self.models["goals"].predict(Xa)
        gh, ga = h["goals"].to_numpy(int), h["goals_away"].to_numpy(int)
        best = (-np.inf, -0.05)
        for rho in np.linspace(-0.2, 0.1, 31):
            tau = np.ones(len(h))
            tau[(gh == 0) & (ga == 0)] = 1 - lh[(gh == 0) & (ga == 0)] * la[(gh == 0) & (ga == 0)] * rho
            tau[(gh == 0) & (ga == 1)] = 1 + lh[(gh == 0) & (ga == 1)] * rho
            tau[(gh == 1) & (ga == 0)] = 1 + la[(gh == 1) & (ga == 0)] * rho
            tau[(gh == 1) & (ga == 1)] = 1 - rho
            if (tau <= 0).any():
                continue
            ll = float(np.sum(np.log(tau)))
            best = max(best, (ll, rho))
        return float(best[1])

    # ------------------------------------------------------------------ prediction
    def _rates(self, s: str, home_id: int, away_id: int, comp: str, neutral: bool, rest_h: float, rest_a: float) -> tuple[float, float]:
        hv = 0.5 if neutral else 1.0
        X = self.design.matrix([home_id, away_id], [away_id, home_id], [comp, comp], [hv, 1 - hv if neutral else 0.0],
                               [rest_h, rest_a], [rest_a, rest_h])
        lh, la = self.models[s].predict(X)
        return float(lh), float(la)

    def team_rating(self, s: str, team_id: int) -> dict:
        m = self.models.get(s)
        i = self.design.ti.get(team_id)
        if m is None or i is None:
            return {"attack": 0.0, "defence": 0.0, "games": 0}
        k = len(self.design.teams)
        return {"attack": float(m.coef_[i]), "defence": float(m.coef_[k + i]), "games": int(self.team_games.get(team_id, 0))}

    def predict(self, home_id: int, away_id: int, comp: str, neutral: bool = False, when: pd.Timestamp | None = None) -> dict:
        when = when or pd.Timestamp.utcnow().tz_localize(None)
        rest_h = (when - self.last_date[home_id]).days if home_id in self.last_date else 7
        rest_a = (when - self.last_date[away_id]).days if away_id in self.last_date else 7
        out: dict = {"stats": {}, "rest_days": {"home": rest_h, "away": rest_a}}
        rng = np.random.default_rng(11)
        for s, m in self.models.items():
            lh, la = self._rates(s, home_id, away_id, comp, neutral, rest_h, rest_a)
            phi = self.phi.get(s, 1.0)
            dh, da = D.count_dist(lh, lh * phi), D.count_dist(la, la * phi)
            if s == "goals":
                mat = D.dixon_coles_matrix(lh, la, self.rho)
                summ = D.score_matrix_summary(mat)
                out["goals"] = {"home_expected": lh, "away_expected": la, **summ, "rho": self.rho}
                tot_probs = summ["total_goals"]
                out["stats"]["goals"] = {
                    "home": {"expected": lh, "interval": list(D.interval(dh)), "probabilities": D.threshold_table(dh, "home_goals", lh)},
                    "away": {"expected": la, "interval": list(D.interval(da)), "probabilities": D.threshold_table(da, "away_goals", la)},
                    "total": {"expected": summ["expected_total"], "interval": summ["total_interval_80"], "probabilities": tot_probs,
                              "std": float(np.sqrt(lh + la))},
                    "dispersion": phi,
                }
                continue
            sh = dh.rvs(size=SIMS, random_state=rng)
            sa = da.rvs(size=SIMS, random_state=rng)
            tot = D.sample_summary(sh + sa, f"total_{s}")
            out["stats"][s] = {
                "home": {"expected": lh, "interval": list(D.interval(dh)), "probabilities": D.threshold_table(dh, f"home_{s}", lh)},
                "away": {"expected": la, "interval": list(D.interval(da)), "probabilities": D.threshold_table(da, f"away_{s}", la)},
                "total": {"expected": tot["mean"], "interval": [tot["low"], tot["high"]], "probabilities": tot["probabilities"], "std": tot["std"],
                          "simulations": SIMS},
                "dispersion": phi,
            }
        if self.poss is not None:
            hv = 0.5 if neutral else 1.0
            X = self.design.matrix([home_id], [away_id], [comp], [hv], [rest_h], [rest_a])
            ph = float(np.clip(self.poss.predict(X)[0], 20, 80))
            out["stats"]["possession"] = {"home": {"expected": ph, "interval": [ph - 1.2816 * self.poss_sigma, ph + 1.2816 * self.poss_sigma]},
                                          "away": {"expected": 100 - ph}, "sigma": self.poss_sigma}
        gh, ga = self.team_games.get(home_id, 0), self.team_games.get(away_id, 0)
        mg = min(gh, ga)
        out["confidence"] = "High" if mg >= 15 else "Medium" if mg >= 8 else "Low" if mg >= 3 else "Insufficient"
        out["sample"] = {"home_games": gh, "away_games": ga}
        return out
