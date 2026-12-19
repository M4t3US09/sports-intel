"""Model evaluation over stored, resolved predictions.

Count/continuous targets: MAE, RMSE, interval coverage vs nominal, Brier + log loss over every stored threshold
probability ("k+" -> 1[actual >= k]), calibration bins.
Categorical targets: multi-class Brier, log loss, ranked probability score (1X2), accuracy (reported but never alone),
calibration bins on each class probability.
Every model is compared with baselines on the *same* (match, subject, target) rows.
"""
from __future__ import annotations

from collections import defaultdict

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import MarketObservation, ModelVersion, Prediction

MIN_EVIDENCE = 30
CLASS_ORDER = {"result_1x2": ["home", "draw", "away"], "home_win": ["home", "away"], "btts": ["yes", "no"]}


def _load(db: Session, source: str | None, sport: str | None) -> pd.DataFrame:
    q = select(Prediction.id, Prediction.match_id, Prediction.subject_key, Prediction.sport, Prediction.competition_key, Prediction.target,
               Prediction.kind, Prediction.expected_value, Prediction.interval_low, Prediction.interval_high, Prediction.interval_level,
               Prediction.probabilities, Prediction.actual_value, Prediction.actual_outcome, Prediction.source, Prediction.horizon_hours,
               Prediction.model_version_id, Prediction.as_of, ModelVersion.key.label("model_key"), ModelVersion.version.label("model_version"),
               ModelVersion.is_baseline).join(ModelVersion, ModelVersion.id == Prediction.model_version_id).where(Prediction.resolved_at.is_not(None))
    if source:
        q = q.where(Prediction.source == source)
    if sport:
        q = q.where(Prediction.sport == sport)
    return pd.DataFrame(db.execute(q).all())


def _threshold_pairs(df: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    ps, ys = [], []
    for probs, actual in zip(df["probabilities"], df["actual_value"]):
        if not probs or actual is None or pd.isna(actual):
            continue
        for k, p in probs.items():
            try:
                thr = float(str(k).rstrip("+"))
            except ValueError:
                continue
            ys.append(1.0 if (actual >= thr if str(k).endswith("+") else actual > thr) else 0.0)
            ps.append(float(p))
    return np.array(ps), np.array(ys)


def _calibration(p: np.ndarray, y: np.ndarray, bins: int = 10) -> list[dict]:
    if len(p) == 0:
        return []
    edges = np.linspace(0, 1, bins + 1)
    idx = np.clip(np.digitize(p, edges) - 1, 0, bins - 1)
    out = []
    for b in range(bins):
        m = idx == b
        if m.sum() == 0:
            continue
        out.append({"bin": f"{edges[b]:.1f}-{edges[b + 1]:.1f}", "mean_predicted": round(float(p[m].mean()), 4),
                    "observed": round(float(y[m].mean()), 4), "n": int(m.sum())})
    return out


def _brier_ll(p, y):
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return float(np.mean((p - y) ** 2)), float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def count_metrics(df: pd.DataFrame) -> dict:
    d = df[df["actual_value"].notna() & df["expected_value"].notna()]
    if d.empty:
        return {"n": 0}
    err = d["expected_value"].astype(float) - d["actual_value"].astype(float)
    cov_rows = d[d["interval_low"].notna()]
    cover = ((cov_rows["actual_value"] >= cov_rows["interval_low"]) & (cov_rows["actual_value"] <= cov_rows["interval_high"])).mean()
    p, y = _threshold_pairs(d)
    brier, ll = _brier_ll(p, y) if len(p) else (None, None)
    return {"n": int(len(d)), "mae": round(float(err.abs().mean()), 4), "rmse": round(float(np.sqrt((err ** 2).mean())), 4),
            "bias": round(float(err.mean()), 4), "interval_coverage": round(float(cover), 4) if len(cov_rows) else None,
            "interval_nominal": float(cov_rows["interval_level"].iloc[0]) if len(cov_rows) else None,
            "threshold_brier": None if brier is None else round(brier, 5), "threshold_log_loss": None if ll is None else round(ll, 5),
            "threshold_pairs": int(len(p)), "calibration": _calibration(p, y), "sufficient": bool(len(d) >= MIN_EVIDENCE)}


def categorical_metrics(df: pd.DataFrame, target: str) -> dict:
    classes = CLASS_ORDER.get(target)
    d = df[df["actual_outcome"].isin(classes or [])] if classes else df.iloc[0:0]
    if d.empty:
        return {"n": 0}
    P = np.array([[float((pr or {}).get(c, 0.0)) for c in classes] for pr in d["probabilities"]])
    P = P / np.clip(P.sum(axis=1, keepdims=True), 1e-9, None)
    Y = np.array([[1.0 if o == c else 0.0 for c in classes] for o in d["actual_outcome"]])
    brier = float(np.mean(np.sum((P - Y) ** 2, axis=1)))
    ll = float(-np.mean(np.log(np.clip((P * Y).sum(axis=1), 1e-6, 1))))
    acc = float(np.mean(P.argmax(axis=1) == Y.argmax(axis=1)))
    rps = None
    if len(classes) == 3:
        cp, cy = np.cumsum(P, axis=1)[:, :-1], np.cumsum(Y, axis=1)[:, :-1]
        rps = float(np.mean(np.sum((cp - cy) ** 2, axis=1) / 2))
    return {"n": int(len(d)), "brier": round(brier, 5), "log_loss": round(ll, 5), "rps": None if rps is None else round(rps, 5),
            "accuracy": round(acc, 4), "calibration": _calibration(P.ravel(), Y.ravel()), "sufficient": bool(len(d) >= MIN_EVIDENCE)}


def _metrics(df: pd.DataFrame, target: str) -> dict:
    return categorical_metrics(df, target) if df["kind"].iloc[0] == "categorical" else count_metrics(df)


def _market_benchmark(db: Session, df: pd.DataFrame, target: str) -> dict | None:
    """Closing-price benchmark on the same matches (1X2 / NBA moneyline only)."""
    market = {"result_1x2": "1x2", "home_win": "moneyline"}.get(target)
    if not market:
        return None
    ids = list(df["match_id"].unique())
    obs = db.execute(select(MarketObservation.match_id, MarketObservation.selection, MarketObservation.price_decimal)
                     .where(MarketObservation.match_id.in_(ids), MarketObservation.market == market, MarketObservation.phase == "latest")).all()
    by = defaultdict(dict)
    for mid, sel, dec in obs:
        by[mid][sel] = dec
    classes = CLASS_ORDER[target]
    rows = []
    for _, r in df.drop_duplicates("match_id").iterrows():
        prices = by.get(r["match_id"], {})
        if all(c in prices for c in classes) and r["actual_outcome"] in classes:
            inv = np.array([1 / prices[c] for c in classes])
            rows.append({"match_id": r["match_id"], "kind": "categorical", "probabilities": dict(zip(classes, inv / inv.sum())),
                         "actual_outcome": r["actual_outcome"]})
    if not rows:
        return None
    mk = categorical_metrics(pd.DataFrame(rows), target)
    model_same = categorical_metrics(df[df["match_id"].isin([x["match_id"] for x in rows])], target)
    return {"market": mk, "model_same_matches": model_same, "n": len(rows)}


def summary(db: Session, source: str | None = None, sport: str | None = None) -> dict:
    df = _load(db, source, sport)
    if df.empty:
        return {"groups": [], "message": "No resolved predictions yet. Run a backtest or wait for live predictions to resolve."}
    groups = []
    for (sp, target, src), g in df.groupby(["sport", "target", "source"]):
        main = g[~g["is_baseline"]]
        if main.empty:
            continue
        main_keys = set(zip(main["match_id"], main["subject_key"]))
        entry = {"sport": sp, "target": target, "source": src, "kind": main["kind"].iloc[0], "models": []}
        for (mk, mvv, base), gm in g.groupby(["model_key", "model_version", "is_baseline"]):
            gm = gm[[k in main_keys for k in zip(gm["match_id"], gm["subject_key"])]] if base else gm
            if gm.empty:
                continue
            entry["models"].append({"model": mk, "version": mvv, "baseline": bool(base), **_metrics(gm, target)})
        bench = _market_benchmark(db, main, target)
        if bench:
            entry["market_benchmark"] = bench
        by_comp = []
        for comp, gc in main.groupby("competition_key"):
            mm = _metrics(gc, target)
            by_comp.append({"competition": comp, **{k: v for k, v in mm.items() if k != "calibration"}})
        entry["by_competition"] = by_comp
        if src == "live":
            hb = pd.cut(main["horizon_hours"].fillna(0), [-1, 6, 24, 72, 1e9], labels=["<6h", "6-24h", "1-3d", ">3d"])
            entry["by_horizon"] = [{"horizon": str(h), **{k: v for k, v in _metrics(gh, target).items() if k != "calibration"}}
                                   for h, gh in main.groupby(hb, observed=True)]
        groups.append(entry)
    return {"groups": sorted(groups, key=lambda e: (e["source"], e["sport"], e["target"])), "min_evidence": MIN_EVIDENCE,
            "counts": {"resolved": int(len(df)), "live": int((df["source"] == "live").sum()), "backtest": int((df["source"] == "backtest").sum())}}


def timeline(db: Session, target: str, source: str = "backtest", model_key: str | None = None) -> list[dict]:
    df = _load(db, source, None)
    if df.empty:
        return []
    df = df[(df["target"] == target)]
    if model_key:
        df = df[df["model_key"] == model_key]
    if df.empty:
        return []
    df["week"] = pd.to_datetime(df["as_of"]).dt.to_period("W").dt.start_time
    out = []
    for (wk, mk), g in df.groupby(["week", "model_key"]):
        m = _metrics(g, target)
        out.append({"week": wk.date().isoformat(), "model": mk, **{k: v for k, v in m.items() if k not in ("calibration",)}})
    return out
