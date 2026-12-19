"""Combination analysis: the model probability that several outcomes ALL happen, plus a statistical evaluation.

Legs
  player: {"type":"player","player_id":..,"stat":"points","threshold":25,"direction":"at_least"|"at_most"}   (NBA, next game)
  match:  {"type":"match","match_id":..,"market":"result","pick":"home"|"draw"|"away"|"home_draw"|"draw_away"|"home_away"}
          {"type":"match","match_id":..,"market":"total","line":2.5,"pick":"over"|"under"}   (goals / NBA points)
          {"type":"match","match_id":..,"market":"btts","pick":"yes"|"no"}                    (football)

Joint probability
  * legs in different games are treated as independent (multiplied);
  * football legs in the same match are computed exactly from the Dixon-Coles score matrix;
  * NBA legs in the same game are simulated together with a Gaussian copula whose correlations are estimated from
    historical games in the database (player stat vs. team margin, game total and other players), shrunk toward 0.
This is statistical research output, not betting advice: no stakes, picks or recommendations to wager.
"""
from __future__ import annotations

from datetime import datetime

import numpy as np
import pandas as pd
from scipy import stats as sps
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..analytics.frames import NBA_COMBOS, NBA_STAT_LABELS
from ..ml import distributions as D
from ..ml import nba_player as NP
from ..models import Match, Player
from . import llm, market, model_store
from .match_projection import match_dict
from .nba_projection import next_match_for_team, project_players

SIMS = 40000
SHRINK = 30  # correlation shrinkage: r * n / (n + SHRINK)
MIN_SHARED = 10
DISCLAIMER = ("Model estimates for statistical research. Not betting advice: the platform does not suggest stakes or "
              "recommend placing bets.")

RESULT_LABEL = {"home": "{h} win", "away": "{a} win", "draw": "Draw", "home_draw": "{h} win or draw",
                "draw_away": "{a} win or draw", "home_away": "{h} or {a} win (no draw)"}


class LegError(ValueError):
    pass


# ----------------------------------------------------------------------------------------------- leg resolution
def _resolve(db: Session, legs: list[dict]) -> list[dict]:
    if not legs:
        raise LegError("Add at least one outcome.")
    if len(legs) > 10:
        raise LegError("At most 10 outcomes per combination.")
    specs: list[dict] = []
    proj_cache: dict[int, dict] = {}
    want: dict[int, set[int]] = {}
    player_match: dict[int, Match] = {}
    for leg in legs:  # first pass: which players are needed in which game
        if leg.get("type") == "player":
            p = db.get(Player, int(leg.get("player_id", 0)))
            if not p or not p.team_id:
                raise LegError("Player not found.")
            m = next_match_for_team(db, p.team_id)
            if not m:
                raise LegError(f"{p.name}: no scheduled game in the ingested schedule.")
            player_match[p.id] = m
            want.setdefault(m.id, set()).add(p.id)
    for mid, pids in want.items():
        m = db.get(Match, mid)
        proj_cache.update(project_players(db, m, player_ids=sorted(pids), min_minutes=0))
    for i, leg in enumerate(legs):
        t = leg.get("type")
        if t == "player":
            specs.append(_player_spec(db, i, leg, player_match, proj_cache))
        elif t == "match":
            specs.append(_match_spec(db, i, leg))
        else:
            raise LegError(f"Unknown outcome type: {t}")
    return specs


def _player_spec(db: Session, i: int, leg: dict, pm: dict, cache: dict) -> dict:
    pid = int(leg["player_id"])
    p = db.get(Player, pid)
    stat = leg.get("stat", "points")
    if stat not in NBA_STAT_LABELS:
        raise LegError(f"Unknown stat {stat}.")
    proj = cache.get(pid)
    if not proj:
        raise LegError(f"{p.name}: not projected (listed out, or not enough recent minutes).")
    sp = proj["projections"][stat]
    pmf = {int(k): float(v) for k, v in sp["pmf"]}
    m = pm[pid]
    direction = leg.get("direction", "at_least")
    thr = float(leg.get("threshold", 0))
    return {"i": i, "kind": "player", "match": m, "sport": "nba", "player_id": pid, "player": p.name, "stat": stat,
            "direction": direction, "threshold": thr, "pmf": pmf, "expected": sp["expected"], "interval": sp["interval"],
            "season_avg": sp.get("season_avg"), "last10_avg": sp.get("last10_avg"), "hit_rates": sp.get("hit_rates"),
            "confidence": sp.get("confidence"), "team_id": proj["team_id"], "is_home": proj["is_home"],
            "injury": proj.get("injury"), "quantity": ("player", pid, stat)}


def _match_spec(db: Session, i: int, leg: dict) -> dict:
    m = db.get(Match, int(leg.get("match_id", 0)))
    if not m:
        raise LegError("Match not found.")
    if m.status != "scheduled":
        raise LegError(f"{m.home_team.name} vs {m.away_team.name} is not an upcoming match.")
    sport = "nba" if m.competition.key == "nba" else "football"
    mk, pick = leg.get("market"), leg.get("pick")
    s = {"i": i, "kind": "match", "match": m, "sport": sport, "market": mk, "pick": pick, "line": leg.get("line")}
    if sport == "nba":
        if mk == "btts" or pick in ("draw", "home_draw", "draw_away", "home_away"):
            raise LegError("NBA games have no draw / both-teams-to-score outcomes.")
        model, _, _ = model_store.nba_team_model()
        pr = model.predict(m.home_team_id, m.away_team_id, m.neutral_site)
        s.update(margin=(pr["expected_margin"], pr["margin_std"]), total=(pr["expected_total"], pr["total_std"]))
        if mk == "result":
            s["quantity"] = ("margin", m.id)
        elif mk == "total":
            if s["line"] is None:
                raise LegError("Total needs a line, e.g. 224.5.")
            s["quantity"] = ("total", m.id)
        else:
            raise LegError(f"Unknown market {mk}.")
    else:
        model, _, _ = model_store.football_model()
        if m.home_team_id not in model.design.ti or m.away_team_id not in model.design.ti:
            raise LegError(f"{m.home_team.name} vs {m.away_team.name}: a team has no matches in the training data.")
        g = model.predict(m.home_team_id, m.away_team_id, m.competition.key, m.neutral_site, pd.Timestamp(m.start_time))["goals"]
        s["matrix"] = D.dixon_coles_matrix(g["home_expected"], g["away_expected"], g["rho"])
        s["goals"] = (g["home_expected"], g["away_expected"])
        if mk == "total" and s["line"] is None:
            raise LegError("Total goals needs a line, e.g. 2.5.")
        if mk not in ("result", "total", "btts"):
            raise LegError(f"Unknown market {mk}.")
    return s


# ----------------------------------------------------------------------------------------------- probabilities
def _player_p(s: dict) -> float:
    thr = s["threshold"]
    if s["direction"] == "at_most":
        return float(sum(v for k, v in s["pmf"].items() if k <= thr))
    return float(sum(v for k, v in s["pmf"].items() if k >= thr))


def _football_mask(s: dict) -> np.ndarray:
    n = s["matrix"].shape[0]
    h, a = np.meshgrid(np.arange(n), np.arange(n), indexing="ij")
    mk, pick = s["market"], s["pick"]
    if mk == "result":
        return {"home": h > a, "away": h < a, "draw": h == a, "home_draw": h >= a, "draw_away": h <= a, "home_away": h != a}[pick]
    if mk == "total":
        return (h + a > float(s["line"])) if pick == "over" else (h + a < float(s["line"]))
    return ((h > 0) & (a > 0)) if pick == "yes" else ~((h > 0) & (a > 0))


def _nba_team_event(s: dict) -> tuple[float, bool]:
    """(marginal probability, True if the event is 'quantity high')."""
    if s["market"] == "result":
        mu, sd = s["margin"]
        p_home = float(sps.norm.sf(0, mu, sd))
        return (p_home, True) if s["pick"] == "home" else (1 - p_home, False)
    mu, sd = s["total"]
    p_over = float(sps.norm.sf(float(s["line"]), mu, sd))
    return (p_over, True) if s["pick"] == "over" else (1 - p_over, False)


def leg_probability(s: dict) -> float:
    if s["kind"] == "player":
        return _player_p(s)
    if s["sport"] == "football":
        return float(s["matrix"][_football_mask(s)].sum())
    return _nba_team_event(s)[0]


def _event(s: dict) -> tuple[float, bool]:
    if s["kind"] == "player":
        return _player_p(s), s["direction"] != "at_most"
    return _nba_team_event(s)


# ----------------------------------------------------------------------------------------------- correlations
def _corr(x: pd.Series, y: pd.Series) -> tuple[float, int]:
    d = pd.concat([x, y], axis=1).dropna()
    n = len(d)
    if n < MIN_SHARED or d.iloc[:, 0].std() == 0 or d.iloc[:, 1].std() == 0:
        return 0.0, n
    r = float(np.corrcoef(d.iloc[:, 0], d.iloc[:, 1])[0, 1])
    return r * n / (n + SHRINK), n


def _stat_series(pg: pd.DataFrame, pid: int, stat: str) -> pd.DataFrame:
    rows = pg[(pg["player_id"] == pid) & pg["played"]]
    val = rows[NBA_COMBOS[stat]].sum(axis=1) if stat in NBA_COMBOS else rows[stat]
    return pd.DataFrame({"match_id": rows["match_id"].to_numpy(), "team_id": rows["team_id"].to_numpy(), "v": val.to_numpy()})


def _nba_correlation(quantities: list[tuple], specs_by_q: dict, frames) -> tuple[np.ndarray, list[dict]]:
    pg, tg = frames
    games = tg[["match_id", "team_id", "points", "points_against"]].copy()
    games["margin"] = games["points"] - games["points_against"]
    games["total"] = games["points"] + games["points_against"]
    k = len(quantities)
    R = np.eye(k)
    notes = []
    series = {}
    for q in quantities:
        if q[0] == "player":
            df = _stat_series(pg, q[1], q[2]).merge(games, on=["match_id", "team_id"], how="left")
            series[q] = df.set_index("match_id")
    for a in range(k):
        for b in range(a + 1, k):
            qa, qb = quantities[a], quantities[b]
            r, n = 0.0, 0
            if qa[0] == "player" or qb[0] == "player":
                if qa[0] != "player":
                    qa, qb = qb, qa
                sa = series[qa]
                if qb[0] == "player":
                    r, n = _corr(sa["v"], series[qb]["v"])
                elif qb[0] == "margin":
                    sign = 1 if specs_by_q[qa]["is_home"] else -1  # the game's quantity is the HOME margin
                    r, n = _corr(sa["v"], sa["margin"] * sign)
                else:
                    r, n = _corr(sa["v"], sa["total"])
            else:
                home = tg[tg["is_home"]]
                r, n = _corr(home["points"] - home["points_against"], home["points"] + home["points_against"])
            R[a, b] = R[b, a] = r
            notes.append({"between": [_qlabel(quantities[a], specs_by_q), _qlabel(quantities[b], specs_by_q)],
                          "correlation": round(r, 3), "shared_games": n})
    w, v = np.linalg.eigh(R)  # nearest positive-definite
    R = v @ np.diag(np.clip(w, 1e-6, None)) @ v.T
    dd = np.sqrt(np.diag(R))
    return R / np.outer(dd, dd), notes


def _qlabel(q: tuple, specs_by_q: dict) -> str:
    s = specs_by_q[q]
    if q[0] == "player":
        return f"{s['player']} {NBA_STAT_LABELS[q[2]]}"
    m = s["match"]
    return f"{m.home_team.abbreviation or m.home_team.name} margin" if q[0] == "margin" else "Game total points"


# ----------------------------------------------------------------------------------------------- joint
def joint_probability(specs: list[dict], frames=None, with_notes: bool = False):
    groups: dict[int, list[dict]] = {}
    for s in specs:
        groups.setdefault(s["match"].id, []).append(s)
    total = 1.0
    notes = []
    for mid, ss in groups.items():
        if len(ss) == 1:
            total *= leg_probability(ss[0])
            continue
        if ss[0]["sport"] == "football":
            mask = np.ones_like(ss[0]["matrix"], dtype=bool)
            for s in ss:
                mask &= _football_mask(s)
            total *= float(ss[0]["matrix"][mask].sum())
            notes.append({"match_id": mid, "method": "exact score-matrix calculation (Dixon-Coles)"})
            continue
        quantities, specs_by_q = [], {}
        for s in ss:
            if s["quantity"] not in specs_by_q:
                quantities.append(s["quantity"])
                specs_by_q[s["quantity"]] = s
        frames = frames or NP.cached_frames()
        R, corr_notes = _nba_correlation(quantities, specs_by_q, frames)
        z = np.random.default_rng(7).multivariate_normal(np.zeros(len(quantities)), R, size=SIMS)
        ok = np.ones(SIMS, dtype=bool)
        for s in ss:
            p, high = _event(s)
            col = z[:, quantities.index(s["quantity"])]
            ok &= (col > sps.norm.ppf(1 - p)) if high else (col < sps.norm.ppf(p))
        total *= float(ok.mean())
        notes.append({"match_id": mid, "method": f"Gaussian-copula simulation ({SIMS:,} runs)", "correlations": corr_notes})
    return (total, notes) if with_notes else total


# ----------------------------------------------------------------------------------------------- presentation
def leg_label(s: dict) -> str:
    m = s["match"]
    h, a = m.home_team.short_name or m.home_team.name, m.away_team.short_name or m.away_team.name
    if s["kind"] == "player":
        thr = f"{s['threshold']:g}"
        return f"{s['player']} {thr}+ {NBA_STAT_LABELS[s['stat']].lower()}" if s["direction"] != "at_most" \
            else f"{s['player']} {thr} or fewer {NBA_STAT_LABELS[s['stat']].lower()}"
    if s["market"] == "result":
        return RESULT_LABEL[s["pick"]].format(h=h, a=a)
    if s["market"] == "total":
        unit = "points" if s["sport"] == "nba" else "goals"
        return f"{h} vs {a}: {s['pick']} {float(s['line']):g} {unit}"
    return f"{h} vs {a}: both teams score" if s["pick"] == "yes" else f"{h} vs {a}: not both teams score"


def _market_p(db: Session, s: dict, mv_cache: dict) -> dict | None:
    if s["kind"] == "player":
        return None
    m = s["match"]
    if m.id not in mv_cache:
        mv_cache[m.id] = market.market_view(db, m)
    rows = mv_cache[m.id].get("rows") or []
    if s["market"] == "result":
        mk = "moneyline" if s["sport"] == "nba" else "1x2"
        sel = {"home": ["home"], "away": ["away"], "draw": ["draw"], "home_draw": ["home", "draw"],
               "draw_away": ["draw", "away"], "home_away": ["home", "away"]}[s["pick"]]
        found = [r for r in rows if r["market"] == mk and r["selection"] in sel]
        books = {r["bookmaker"] for r in found}
        if not books:
            return None
        book = sorted(books)[0]
        ps = [r["devig_proportional"] for r in found if r["bookmaker"] == book]
        return {"probability": round(sum(ps), 4), "bookmaker": book} if len(ps) == len(sel) else None
    if s["market"] == "total":
        for r in rows:
            if r["market"] == "total" and r["selection"] == s["pick"] and r["line"] is not None and abs(r["line"] - float(s["line"])) < 1e-9:
                return {"probability": r["devig_proportional"], "bookmaker": r["bookmaker"]}
    return None


def _alternatives(s: dict) -> list[tuple[str, dict]]:
    out = []
    if s["kind"] == "player":
        step = [1, 2, 3] if s["stat"] in ("threes_made", "steals", "blocks", "turnovers", "stocks") else [2, 3, 5]
        for d in step:
            t = s["threshold"] - d if s["direction"] != "at_most" else s["threshold"] + d
            if t > 0:
                out.append(({**s, "threshold": t}))
    elif s["market"] == "result" and s["sport"] == "football":
        alt = {"home": "home_draw", "away": "draw_away", "draw": None}.get(s["pick"])
        if alt:
            out.append({**s, "pick": alt})
    elif s["market"] == "total":
        step = 1.0 if s["sport"] == "football" else 5.0
        line = float(s["line"])
        out.append({**s, "line": line - step if s["pick"] == "over" else line + step})
    return [(leg_label(a), a) for a in out]


def _tier(p: float) -> str:
    if p >= 0.7:
        return "likely"
    if p >= 0.55:
        return "more likely than not"
    if p >= 0.45:
        return "close to a coin flip"
    if p >= 0.25:
        return "less likely than not"
    if p >= 0.1:
        return "unlikely"
    return "a long shot"


def evaluate(db: Session, legs: list[dict]) -> dict:
    specs = _resolve(db, legs)
    frames = NP.cached_frames() if any(s["sport"] == "nba" for s in specs) else None
    probs = [leg_probability(s) for s in specs]
    combined, method_notes = joint_probability(specs, frames, with_notes=True)
    independent = float(np.prod(probs))
    mv_cache: dict = {}
    legs_out = []
    for s, p in zip(specs, probs):
        mp = _market_p(db, s, mv_cache)
        row = {"index": s["i"], "label": leg_label(s), "probability": round(p, 4), "match": match_dict(s["match"]),
               "market": mp, "kind": s["kind"]}
        if s["kind"] == "player":
            row.update(expected=s["expected"], interval=s["interval"], season_avg=s["season_avg"], last10_avg=s["last10_avg"],
                       confidence=s["confidence"], injury=s["injury"],
                       history=_empirical(s, frames))
        legs_out.append(row)

    # what-if: drop each leg, and nearby versions of each leg
    alternatives = []
    if len(specs) > 1:
        for k, s in enumerate(specs):
            rest = specs[:k] + specs[k + 1:]
            alternatives.append({"type": "remove", "leg_index": s["i"], "description": f"Without “{leg_label(s)}”",
                                 "combined_probability": round(joint_probability(rest, frames), 4)})
    for k, s in enumerate(specs):
        for label, alt in _alternatives(s):
            new = specs[:k] + [alt] + specs[k + 1:]
            alternatives.append({"type": "replace", "leg_index": s["i"], "description": f"“{leg_label(s)}” → “{label}”",
                                 "leg_probability": round(leg_probability(alt), 4),
                                 "combined_probability": round(joint_probability(new, frames), 4),
                                 "leg": _leg_payload(alt)})
    alternatives.sort(key=lambda a: -a["combined_probability"])

    market_all = None
    if all(l["market"] for l in legs_out) and len({s["match"].id for s in specs}) == len(specs):
        market_all = round(float(np.prod([l["market"]["probability"] for l in legs_out])), 4)

    lo = float(np.prod([max(p - 0.05, 0.0) for p in probs])) * (combined / independent if independent else 1)
    hi = float(np.prod([min(p + 0.05, 1.0) for p in probs])) * (combined / independent if independent else 1)
    weakest = int(np.argmin(probs))
    analysis = _analysis(specs, probs, combined, independent, weakest, alternatives, market_all, legs_out)
    facts = {"legs": [{k: v for k, v in l.items() if k != "match"} for l in legs_out], "combined": combined,
             "independent_product": independent, "alternatives": alternatives[:6], "market_combined": market_all}
    ai_text = llm.analyse_combo(facts, analysis["summary"]) if llm.enabled() else None
    return {
        "legs": legs_out, "combined_probability": round(combined, 4), "independent_product": round(independent, 4),
        "correlation_effect": round(combined - independent, 4), "sensitivity_range": [round(min(lo, 1), 4), round(min(hi, 1), 4)],
        "fair_odds_decimal": round(1 / combined, 2) if combined > 0 else None,
        "market_combined_probability": market_all, "methods": method_notes, "alternatives": alternatives[:8],
        "analysis": analysis, "ai_analysis": ai_text, "ai_enabled": llm.enabled(),
        "generated_at": datetime.utcnow().isoformat() + "Z", "disclaimer": DISCLAIMER,
    }


def _empirical(s: dict, frames) -> dict | None:
    """How often the player actually reached this line this season and in the last 10 games (real box scores)."""
    pg, _ = frames
    rows = pg[(pg["player_id"] == s["player_id"]) & pg["played"]].sort_values("date")
    if rows.empty:
        return None
    rows = rows[rows["season_id"] == rows["season_id"].iloc[-1]]
    val = rows[NBA_COMBOS[s["stat"]]].sum(axis=1) if s["stat"] in NBA_COMBOS else rows[s["stat"]]
    hit = (val <= s["threshold"]) if s["direction"] == "at_most" else (val >= s["threshold"])
    last = hit.tail(10)
    return {"season_hits": int(hit.sum()), "season_games": int(len(hit)), "last10_hits": int(last.sum()), "last10_games": int(len(last))}


def _leg_payload(s: dict) -> dict:
    if s["kind"] == "player":
        return {"type": "player", "player_id": s["player_id"], "stat": s["stat"], "threshold": s["threshold"], "direction": s["direction"]}
    out = {"type": "match", "match_id": s["match"].id, "market": s["market"], "pick": s["pick"]}
    if s.get("line") is not None:
        out["line"] = s["line"]
    return out


def _analysis(specs, probs, combined, independent, weakest, alternatives, market_all, legs_out) -> dict:
    pts = []
    tier = _tier(combined)
    pts.append(f"The models put the chance of all {len(specs)} outcome{'s' if len(specs) > 1 else ''} happening at "
               f"{combined:.0%}, which is {tier}. Put another way: in about {round(combined * 10)} of 10 similar situations, all of them would land.")
    if len(specs) > 1:
        ws = specs[weakest]
        pts.append(f"The least likely part is “{leg_label(ws)}” at {probs[weakest]:.0%}; it lowers the combination the most.")
        diff = combined - independent
        if abs(diff) >= 0.01:
            pts.append(f"Outcomes in the same game are linked: that {'raises' if diff > 0 else 'lowers'} the combined chance from "
                       f"{independent:.0%} (if they were unrelated) to {combined:.0%}.")
    for s, l in zip(specs, legs_out):
        if s["kind"] == "player":
            gap = s["threshold"] - s["expected"] if s["direction"] != "at_most" else s["expected"] - s["threshold"]
            avg = f"; season average {s['season_avg']}" if s.get("season_avg") is not None else ""
            pts.append(f"{s['player']}: projected {s['expected']} {NBA_STAT_LABELS[s['stat']].lower()} (80% range "
                       f"{s['interval'][0]:g}–{s['interval'][1]:g}{avg}). The line sits {abs(gap):.1f} "
                       f"{'above' if gap > 0 else 'below'} the projection" + (" — it asks for more than a typical game." if gap > 0 else "."))
            h = l.get("history")
            if h and h["season_games"]:
                pts.append(f"In real games this season {s['player']} reached it {h['season_hits']} of {h['season_games']} times "
                           f"({h['last10_hits']} of the last {h['last10_games']}).")
                rate = h["season_hits"] / h["season_games"]
                if h["season_games"] >= 8 and abs(rate - l["probability"]) >= 0.15:
                    more = l["probability"] > rate
                    pts.append(f"Caution: the model ({l['probability']:.0%}) is {'more optimistic' if more else 'more pessimistic'} than "
                               f"his actual record this season ({rate:.0%}). The model weighs opponent, minutes and longer history; "
                               f"{'if his recent form is the better guide, the real chance is lower' if more else 'recent results suggest it may be higher'}.")
            if s.get("injury"):
                pts.append(f"{s['player']} is on the injury report ({s['injury']['status']}); minutes are uncertain.")
    better = [a for a in alternatives if a["type"] == "replace" and a["combined_probability"] > combined + 0.03]
    if better:
        b = better[0]
        pts.append(f"Statistically stronger alternative: {b['description']} raises the combined chance to {b['combined_probability']:.0%}.")
    elif len(specs) > 1:
        pts.append(f"Leaving out “{leg_label(specs[weakest])}” would raise the combined chance to "
                   f"{joint_probability(specs[:weakest] + specs[weakest + 1:]):.0%}.")
    if market_all is not None:
        pts.append(f"Bookmaker prices (margin removed) imply about {market_all:.0%} for the same outcomes, versus the model's {combined:.0%}. "
                   "Markets also price in late news the model may not have.")
    pts.append("Reliability: player-stat projections perform about as well as a season-average baseline in walk-forward tests, "
               "so treat small differences cautiously (see the Model Accuracy Centre).")
    verdict = ("Statistically solid" if combined >= 0.55 else "Balanced risk" if combined >= 0.35 else
               "Statistically weak" if combined >= 0.15 else "Very unlikely")
    return {"verdict": verdict, "tier": tier, "points": pts, "summary": " ".join(pts[:3])}
