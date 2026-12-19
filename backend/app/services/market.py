"""Market intelligence: observed prices -> implied and margin-adjusted probabilities, movement, and a
side-by-side with independent model estimates. Research use only: no picks, stakes or wagering advice."""
from __future__ import annotations

import math
from collections import defaultdict

from scipy.optimize import brentq
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import MarketObservation, Match

DISCLAIMER = ("Market prices are observations from a bookmaker, not proof of any outcome. Model estimates are computed independently "
              "from historical data and never from these prices. This comparison is statistical research, not betting advice.")


def implied(decimal: float) -> float:
    return 1.0 / decimal


def devig_proportional(decimals: list[float]) -> list[float]:
    inv = [1 / d for d in decimals]
    s = sum(inv)
    return [x / s for x in inv]


def devig_power(decimals: list[float]) -> list[float]:
    inv = [1 / d for d in decimals]
    if abs(sum(inv) - 1) < 1e-9:
        return inv
    try:
        k = brentq(lambda k: sum(x ** k for x in inv) - 1, 0.2, 5.0)
    except ValueError:
        return devig_proportional(decimals)
    return [x ** k for x in inv]


def overround(decimals: list[float]) -> float:
    return sum(1 / d for d in decimals) - 1


def american_to_decimal(a: float) -> float:
    return 1 + (a / 100 if a > 0 else 100 / abs(a))


def calculator(prices: list[float], fmt: str = "decimal") -> dict:
    """Manual tool: implied probabilities for user-supplied prices (labelled user input, never stored as market data)."""
    dec = [american_to_decimal(p) if fmt == "american" else p for p in prices]
    if any(d <= 1 for d in dec):
        raise ValueError("decimal prices must be > 1")
    return {"decimal": dec, "implied": [implied(d) for d in dec], "overround": overround(dec),
            "devig_proportional": devig_proportional(dec), "devig_power": devig_power(dec) if len(dec) > 1 else [implied(dec[0])],
            "source": "user input"}


def _group(obs: list[MarketObservation]) -> dict:
    g: dict = defaultdict(dict)
    for o in obs:
        g[(o.bookmaker, o.market, o.phase)][o.selection] = o
    return g


def market_view(db: Session, match: Match, model_probs: dict | None = None) -> dict:
    """model_probs: {"moneyline": {"home": p, ...}, "1x2": {...}, "total": callable(line)->P(over), "spread_home": callable(line)->P(cover)}"""
    obs = list(db.scalars(select(MarketObservation).where(MarketObservation.match_id == match.id)))
    if not obs:
        return {"available": False, "reason": "No market observations stored for this match (provider published none, or not yet fetched).",
                "disclaimer": DISCLAIMER}
    g = _group(obs)
    rows = []
    for (book, market, phase), sels in g.items():
        if phase != "latest":
            continue
        open_sels = g.get((book, market, "open"), {})
        order = {"moneyline": ["home", "away"], "1x2": ["home", "draw", "away"], "total": ["over", "under"], "spread": ["home", "away"]}.get(market)
        if not order or any(s not in sels for s in order):
            continue
        dec = [sels[s].price_decimal for s in order]
        prop, pw = devig_proportional(dec), devig_power(dec)
        open_dec = [open_sels[s].price_decimal for s in order] if all(s in open_sels for s in order) else None
        open_prop = devig_proportional(open_dec) if open_dec else None
        for i, s in enumerate(order):
            o = sels[s]
            model_p = None
            if model_probs:
                if market in ("moneyline", "1x2") and market in model_probs:
                    model_p = model_probs[market].get(s)
                elif market == "total" and "total" in model_probs and o.line is not None:
                    p_over = model_probs["total"](o.line)
                    model_p = p_over if s == "over" else (None if p_over is None else 1 - p_over)
                elif market == "spread" and "spread_home" in model_probs and o.line is not None:
                    home_line = sels["home"].line
                    p_home = model_probs["spread_home"](home_line)
                    model_p = p_home if s == "home" else (None if p_home is None else 1 - p_home)
            rows.append({
                "bookmaker": book, "market": market, "selection": s, "line": o.line,
                "open_line": open_sels[s].line if s in open_sels else None,
                "open_price_american": open_sels[s].price_american if s in open_sels else None,
                "price_american": o.price_american, "price_decimal": o.price_decimal,
                "implied": round(implied(o.price_decimal), 4), "devig_proportional": round(prop[i], 4), "devig_power": round(pw[i], 4),
                "overround": round(overround(dec), 4),
                "open_devig": round(open_prop[i], 4) if open_prop else None,
                "movement": round(prop[i] - open_prop[i], 4) if open_prop else None,
                "model_probability": None if model_p is None else round(float(model_p), 4),
                "difference": None if model_p is None else round(float(model_p) - prop[i], 4),
                "observed_at": o.observed_at.isoformat(), "provider": o.provider,
                "phase_label": "closing" if match.status != "scheduled" else "latest",
            })
    history = [{"market": o.market, "selection": o.selection, "line": o.line, "price_american": o.price_american,
                "implied": round(implied(o.price_decimal), 4), "observed_at": o.observed_at.isoformat()}
               for o in sorted(obs, key=lambda x: x.observed_at) if o.phase == "snapshot"]
    return {"available": bool(rows), "rows": rows, "history": history, "disclaimer": DISCLAIMER,
            "note": "Model probability is independent of market prices. 'difference' = model − margin-adjusted market."}


def safe_float(x):
    try:
        f = float(x)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None
