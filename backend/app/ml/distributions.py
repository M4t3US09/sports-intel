"""Count distributions, threshold probabilities, intervals and Monte Carlo helpers."""
from __future__ import annotations

import numpy as np
from scipy import stats

THRESHOLDS = {
    "points": [5, 10, 15, 20, 25, 30, 35, 40], "rebounds": [2, 4, 6, 8, 10, 12, 15], "assists": [2, 4, 6, 8, 10, 12],
    "threes_made": [1, 2, 3, 4, 5, 6], "steals": [1, 2, 3, 4], "blocks": [1, 2, 3, 4], "turnovers": [1, 2, 3, 4, 5],
    "fgm": [2, 4, 6, 8, 10, 12, 14], "ftm": [1, 2, 4, 6, 8, 10], "pra": [10, 15, 20, 25, 30, 35, 40, 45, 50],
    "pr": [10, 15, 20, 25, 30, 35, 40], "pa": [10, 15, 20, 25, 30, 35, 40], "ra": [4, 6, 8, 10, 12, 15, 18], "stocks": [1, 2, 3, 4, 5],
    "minutes": [10, 20, 25, 30, 35, 40],
    # football match totals
    "total_goals": [1, 2, 3, 4, 5], "total_corners": [5, 7, 9, 11, 13], "total_cards": [2, 3, 4, 5, 6, 7],
    "total_yellow_cards": [2, 3, 4, 5, 6], "total_red_cards": [1], "total_shots": [15, 20, 25, 30, 35],
    "total_shots_on_target": [5, 7, 9, 11, 13], "total_fouls": [15, 20, 25, 30], "total_offsides": [2, 3, 4, 5, 6],
    "total_saves": [3, 5, 7, 9], "total_tackles": [20, 25, 30, 35, 40], "total_passes": [700, 800, 900, 1000, 1100],
    "home_goals": [1, 2, 3], "away_goals": [1, 2, 3], "home_corners": [3, 4, 5, 6, 7], "away_corners": [3, 4, 5, 6, 7],
    "home_cards": [1, 2, 3], "away_cards": [1, 2, 3], "home_shots": [8, 10, 12, 15, 18], "away_shots": [8, 10, 12, 15, 18],
    "home_shots_on_target": [3, 4, 5, 6, 7], "away_shots_on_target": [3, 4, 5, 6, 7],
    "nba_total_points": [200, 210, 220, 230, 240, 250],
}


def thresholds_for(target: str, mean: float | None = None) -> list[float]:
    base = THRESHOLDS.get(target)
    if base:
        return base
    m = mean or 1.0
    step = max(1, round(m / 4))
    return [max(1, round(m + i * step)) for i in range(-2, 3)]


def count_dist(mean: float, var: float):
    """Negative binomial when over-dispersed, Poisson otherwise."""
    mean = max(mean, 1e-6)
    if var <= mean * 1.02:
        return stats.poisson(mean)
    r = mean ** 2 / (var - mean)
    p = r / (r + mean)
    return stats.nbinom(r, p)


def prob_at_least(dist, k: float) -> float:
    """P(X >= k) for integer k; for half lines (24.5) P(X > 24.5) = P(X >= 25)."""
    kk = int(np.ceil(k))
    return float(dist.sf(kk - 1))


def interval(dist, level: float = 0.8) -> tuple[float, float]:
    a = (1 - level) / 2
    return float(dist.ppf(a)), float(dist.ppf(1 - a))


def threshold_table(dist, target: str, mean: float) -> dict[str, float]:
    return {f"{t:g}+": round(prob_at_least(dist, t), 4) for t in thresholds_for(target, mean)}


def empirical_hit_rates(values: np.ndarray, target: str, mean: float | None = None) -> dict[str, dict]:
    out = {}
    v = np.asarray(values, dtype=float)
    v = v[~np.isnan(v)]
    for t in thresholds_for(target, mean):
        out[f"{t:g}+"] = {"hits": int((v >= t).sum()), "n": int(len(v)), "rate": round(float((v >= t).mean()), 4) if len(v) else None}
    return out


def copula_sum(means: list[float], variances: list[float], corr: np.ndarray, n: int = 20000, seed: int = 7) -> np.ndarray:
    """Monte Carlo of a sum of correlated count variables: Gaussian copula with NB/Poisson marginals."""
    rng = np.random.default_rng(seed)
    k = len(means)
    corr = np.asarray(corr, dtype=float)
    # repair to nearest PSD correlation matrix
    w, v = np.linalg.eigh(corr)
    corr = v @ np.diag(np.clip(w, 1e-6, None)) @ v.T
    d = np.sqrt(np.diag(corr))
    corr = corr / np.outer(d, d)
    z = rng.multivariate_normal(np.zeros(k), corr, size=n)
    u = stats.norm.cdf(z)
    total = np.zeros(n)
    for i in range(k):
        total += fast_ppf(count_dist(means[i], variances[i]), u[:, i])
    return total


def fast_ppf(dist, u: np.ndarray) -> np.ndarray:
    """Discrete inverse CDF via a CDF lookup table (exact for integer support, ~100x faster than scipy ppf)."""
    top = int(dist.ppf(1 - 1e-7)) + 1
    cdf = dist.cdf(np.arange(top + 1))
    return np.minimum(np.searchsorted(cdf, u, side="left"), top).astype(float)


def sample_summary(samples: np.ndarray, target: str, level: float = 0.8) -> dict:
    a = (1 - level) / 2
    mean = float(samples.mean())
    return {"mean": mean, "std": float(samples.std()), "low": float(np.quantile(samples, a)), "high": float(np.quantile(samples, 1 - a)),
            "probabilities": {f"{t:g}+": round(float((samples >= t).mean()), 4) for t in thresholds_for(target, mean)}}


def dixon_coles_matrix(lam_h: float, lam_a: float, rho: float = -0.05, max_goals: int = 10) -> np.ndarray:
    """Joint score probabilities with the Dixon-Coles low-score adjustment."""
    h = stats.poisson.pmf(np.arange(max_goals + 1), lam_h)
    a = stats.poisson.pmf(np.arange(max_goals + 1), lam_a)
    m = np.outer(h, a)
    m[0, 0] *= 1 - lam_h * lam_a * rho
    m[0, 1] *= 1 + lam_h * rho
    m[1, 0] *= 1 + lam_a * rho
    m[1, 1] *= 1 - rho
    m = np.clip(m, 0, None)
    return m / m.sum()


def score_matrix_summary(m: np.ndarray) -> dict:
    n = m.shape[0]
    hg, ag = np.meshgrid(np.arange(n), np.arange(n), indexing="ij")
    tot = hg + ag
    out = {
        "home": float(np.tril(m, -1).sum()), "draw": float(np.trace(m)), "away": float(np.triu(m, 1).sum()),
        "btts": float(m[1:, 1:].sum()), "home_clean_sheet": float(m[:, 0].sum()), "away_clean_sheet": float(m[0, :].sum()),
        "total_goals": {f"{t}+": float(m[tot >= t].sum()) for t in THRESHOLDS["total_goals"]},
        "expected_total": float((m * tot).sum()),
    }
    flat = [((i, j), float(m[i, j])) for i in range(min(n, 6)) for j in range(min(n, 6))]
    out["top_scores"] = [{"score": f"{i}-{j}", "p": round(p, 4)} for (i, j), p in sorted(flat, key=lambda x: -x[1])[:6]]
    cdf = np.cumsum(np.bincount(tot.ravel(), weights=m.ravel()))
    out["total_interval_80"] = [int(np.searchsorted(cdf, 0.1)), int(np.searchsorted(cdf, 0.9))]
    return out


def brier_binary(p: np.ndarray, y: np.ndarray) -> float:
    return float(np.mean((np.asarray(p) - np.asarray(y)) ** 2))


def log_loss_binary(p: np.ndarray, y: np.ndarray, eps: float = 1e-6) -> float:
    p = np.clip(np.asarray(p, dtype=float), eps, 1 - eps)
    y = np.asarray(y, dtype=float)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))
