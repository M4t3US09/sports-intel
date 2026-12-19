"""Player projection service: model output -> probabilities, evidence, factors, confidence."""
from __future__ import annotations

from datetime import datetime, timedelta

import numpy as np
import pandas as pd
from scipy import stats as sps
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..analytics.frames import NBA_COMBOS, NBA_STAT_LABELS, NBA_STATS
from ..ml import distributions as D
from ..ml import nba_features as F
from ..ml import nba_player as NP
from ..models import Competition, Injury, Match, Player, Team

PROJECTED = NBA_STATS + list(NBA_COMBOS)
INJ_OUT = {"Out", "Doubtful"}


def nba_freshness(db: Session) -> datetime | None:
    return db.scalar(select(func.max(Match.detail_fetched_at)).join(Competition).where(Competition.key == "nba"))


def next_match_for_team(db: Session, team_id: int, after: datetime | None = None) -> Match | None:
    after = after or datetime.utcnow()
    return db.scalar(select(Match).join(Competition).where(Competition.key == "nba", Match.status == "scheduled", Match.start_time > after,
                                                            or_(Match.home_team_id == team_id, Match.away_team_id == team_id))
                     .order_by(Match.start_time).limit(1))


def _pseudo_rows(pg: pd.DataFrame, players: list[tuple[int, int, int, bool]], match: Match) -> tuple[pd.DataFrame, pd.DataFrame]:
    rows = []
    for pid, tid, oid, home in players:
        r = {c: np.nan for c in NBA_STATS + ["minutes"]}
        r.update(match_id=match.id, player_id=pid, team_id=tid, opponent_id=oid, is_home=home, starter=np.nan,
                 date=pd.Timestamp(match.start_time), season_id=match.season_id, did_not_play=False)
        rows.append(r)
    um = pd.DataFrame([{"match_id": match.id, "home_team_id": match.home_team_id, "away_team_id": match.away_team_id,
                        "date": pd.Timestamp(match.start_time)}])
    return pd.DataFrame(rows), um


_ctx_cache: dict = {}


def _team_ctx(tg: pd.DataFrame, db: Session) -> pd.DataFrame:
    """Team context for history + every scheduled NBA match, cached per data snapshot."""
    ups = db.execute(select(Match.id, Match.home_team_id, Match.away_team_id, Match.start_time).join(Competition)
                     .where(Competition.key == "nba", Match.status == "scheduled")).all()
    key = (len(tg), tg["date"].max(), tuple(sorted(u[0] for u in ups)))
    if _ctx_cache.get("key") != key:
        um = pd.DataFrame([{"match_id": u[0], "home_team_id": u[1], "away_team_id": u[2], "date": pd.Timestamp(u[3])} for u in ups])
        _ctx_cache.update(key=key, ctx=F.team_context(tg, um if len(um) else None))
    return _ctx_cache["ctx"]


def _teammate_adjustments(pg: pd.DataFrame, player_id: int, team_id: int, out_ids: set[int]) -> dict[str, tuple[float, list[dict]]]:
    """Per-minute production ratio in games the absent teammate missed vs played (this season), shrunk by sample size."""
    mine = pg[(pg["player_id"] == player_id) & pg["played"] & (pg["team_id"] == team_id)]
    if mine.empty or not out_ids:
        return {s: (1.0, []) for s in NBA_STATS}
    season = mine["season_id"].iloc[-1]
    mine = mine[mine["season_id"] == season]
    team_games = pg[(pg["team_id"] == team_id) & (pg["season_id"] == season) & pg["player_id"].isin(out_ids)]
    return {s: _teammate_adjustment(mine, team_games, out_ids, s) for s in NBA_STATS}


def _teammate_adjustment(mine: pd.DataFrame, team_games: pd.DataFrame, out_ids: set[int], stat: str) -> tuple[float, list[dict]]:
    total, notes = 1.0, []
    for tm in out_ids:
        tm_rows = team_games[team_games["player_id"] == tm]
        tm_played = set(tm_rows[tm_rows["played"]]["match_id"])
        recent_min = tm_rows[tm_rows["played"]]["minutes"].tail(10).mean() if len(tm_rows) else 0
        if not recent_min or recent_min < 18:
            continue
        with_ = mine[mine["match_id"].isin(tm_played)]
        without = mine[~mine["match_id"].isin(tm_played)]
        if len(without) < 2 or len(with_) < 3:
            continue
        r_with = with_[stat].sum() / max(with_["minutes"].sum(), 1)
        r_without = without[stat].sum() / max(without["minutes"].sum(), 1)
        m_ratio = without["minutes"].mean() / max(with_["minutes"].mean(), 1)
        raw = (r_without / max(r_with, 1e-6)) * m_ratio
        w = len(without) / (len(without) + 6)
        adj = 1 + w * (raw - 1)
        total *= adj
        notes.append({"teammate_id": int(tm), "games_without": int(len(without)), "games_with": int(len(with_)),
                      "raw_ratio": round(float(raw), 3), "applied": round(float(adj), 3)})
    return float(np.clip(total, 0.85, 1.25)), notes


def _confidence(n_prev: int, min_std: float, ewm_min: float, agree: float, questionable: bool) -> tuple[str, float]:
    if n_prev < 5:
        return "Insufficient", 0.0
    sample = min(1.0, n_prev / 20)
    stab = 1 - min(1.0, 2 * (min_std or 0) / max(ewm_min or 1, 1))
    agreement = 1 - min(1.0, agree)
    score = 0.4 * sample + 0.3 * stab + 0.3 * agreement
    if questionable:
        score *= 0.7
    return ("High" if score >= 0.7 else "Medium" if score >= 0.45 else "Low"), round(float(score), 3)


def _hit_rates(hist: pd.DataFrame, stat: str, mean: float) -> dict:
    out = {}
    for label, n in (("last5", 5), ("last10", 10), ("last20", 20), ("season", None)):
        h = hist if n is None else hist.tail(n)
        out[label] = D.empirical_hit_rates(h[stat].to_numpy(float), stat, mean)
    return out


def _min_proj(model: NP.NBAPlayerModel, row: pd.Series) -> float:
    a = model.blend.get("minutes", 0.6)
    v = a * row["ewm_min"] + (1 - a) * row["season_min"]
    return float(v if pd.notna(v) else row["l5_min"])


def _factors(row: pd.Series, model: NP.NBAPlayerModel, s: str, mu: float, team_adj: float, tm_notes: list, names: dict) -> list[dict]:
    season_avg = float(row.get(f"season_{s}") or 0)
    base = season_avg if season_avg > 0 else mu
    out = []

    def add(key, label, pct, detail):
        if pct is None or not np.isfinite(pct):
            return
        out.append({"factor": key, "label": label, "pct": round(float(pct) * 100, 1), "effect": round(float(base * pct), 2), "detail": detail})

    min_proj = _min_proj(model, row)
    if row["season_min"] and row["season_min"] > 0:
        add("minutes", "Expected minutes", min_proj / row["season_min"] - 1,
            f"Projected {min_proj:.1f} min (recency-weighted) vs season {row['season_min']:.1f} min")
    rs, re = row.get(f"rate_season_{s}"), row.get(f"rate_ewm_{s}")
    a = model.blend.get(s, 0.6)
    if rs and re and rs > 0:
        add("form", "Recent per-minute form", (a * re + (1 - a) * rs) / rs - 1,
            f"Recent rate {re * 36:.1f} per 36 min vs season {rs * 36:.1f} (recency weight {a:.0%}, learned)")
    add("opponent", "Opponent defence", row[f"def_factor_{s}"] - 1,
        f"Opponent allows {abs(row[f'def_factor_{s}'] - 1) * 100:.0f}% {'more' if row[f'def_factor_{s}'] >= 1 else 'fewer'} {NBA_STAT_LABELS.get(s, s).lower()} "
        f"per possession than league average (recency-weighted, shrunk)")
    add("pace", "Expected pace", row["pace_factor"] - 1, f"Combined team pace {row['pace_factor']:.3f}× league average")
    m = model.mult.get(s, {})
    venue = m.get("home", 1) if row["is_home_f"] > 0.5 else m.get("away", 1)
    add("venue", "Home" if row["is_home_f"] > 0.5 else "Away", venue - 1, "League-wide venue effect estimated from training data")
    if row["b2b"] > 0.5:
        add("rest", "Back-to-back", m.get("b2b", 1) - 1, "Second game in two days (league-wide effect from training data)")
    struct = row[f"struct_{s}"]
    if struct > 0:
        add("ml", "Gradient-boosting adjustment", (row[f"mu_{s}"] / struct) - 1,
            f"XGBoost ({model.weights.get(s, 0):.0%} ensemble weight) vs structural estimate {struct:.1f}")
    if team_adj != 1.0:
        who = ", ".join(f"{names.get(n['teammate_id'], n['teammate_id'])} ({n['games_without']} games without)" for n in tm_notes)
        add("teammates", "Teammate availability", team_adj - 1, f"Production when currently-out teammates missed games: {who}")
    return sorted(out, key=lambda x: -abs(x["effect"]))


def project_players(db: Session, match: Match, player_ids: list[int] | None = None, min_minutes: float = 12.0,
                    use_injuries: bool = True) -> dict[int, dict]:
    model, _, mv_id = NP.get_model()
    pg, tg = NP.cached_frames()
    teams = {match.home_team_id: (match.away_team_id, True), match.away_team_id: (match.home_team_id, False)}
    recent = pg[pg["played"] & pg["team_id"].isin(teams)]
    last_team = pg[pg["played"]].sort_values("date").groupby("player_id")["team_id"].last()
    cand = []
    for pid, tid in last_team.items():
        if tid not in teams or (player_ids and pid not in player_ids):
            continue
        hist = recent[(recent["player_id"] == pid)].tail(10)
        if not player_ids and (hist.empty or hist["minutes"].mean() < min_minutes):
            continue
        cand.append((int(pid), int(tid), teams[tid][0], teams[tid][1]))
    if not cand:
        return {}
    injuries = {}
    if use_injuries:
        for inj in db.scalars(select(Injury).where(Injury.is_current.is_(True), Injury.team_id.in_(list(teams)))):
            injuries[inj.player_id] = inj
    # players listed Out are not projected (their projection would be meaningless)
    cand = [c for c in cand if not (c[0] in injuries and injuries[c[0]].status in INJ_OUT and not player_ids)]
    ids = [c[0] for c in cand]
    sub = pg[pg["player_id"].isin(ids)]
    up_p, up_m = _pseudo_rows(sub, cand, match)
    feats = F.player_features(sub, tg, up_p, up_m, ctx=_team_ctx(tg, db))
    rows = model.predict(feats[feats["pseudo"]].copy())
    names = dict(db.execute(select(Player.id, Player.name).where(Player.id.in_(list(set(pg[pg["team_id"].isin(teams)]["player_id"])))) ).all())
    freshness = nba_freshness(db)
    out = {}
    for _, row in rows.iterrows():
        pid = int(row["player_id"])
        hist = sub[(sub["player_id"] == pid) & sub["played"]].sort_values("date")
        season_hist = hist[hist["season_id"] == hist["season_id"].iloc[-1]] if len(hist) else hist
        out_ids = {p for p, inj in injuries.items() if inj.status in INJ_OUT and p != pid}
        inj = injuries.get(pid)
        questionable = bool(inj and inj.status not in INJ_OUT)
        projections = {}
        mus, varps = {}, {}
        tm_adj = _teammate_adjustments(pg, pid, int(row["team_id"]), out_ids) if use_injuries else {}
        for s in NBA_STATS:
            adj, notes = tm_adj.get(s, (1.0, []))
            mu = float(row[f"mu_{s}"]) * adj
            var = float(row[f"varp_{s}"]) * adj ** 2
            mus[s], varps[s] = mu, var
            dist = D.count_dist(mu, var)
            lo, hi = D.interval(dist, 0.8)
            agree = abs(row[f"gbm_{s}"] - row[f"struct_{s}"]) / max(mu, 1)
            conf, cscore = _confidence(int(row["n_prev"]), row["min_std10"], row["ewm_min"], agree, questionable)
            projections[s] = {
                "label": NBA_STAT_LABELS[s], "expected": round(mu, 2), "std": round(var ** 0.5, 2), "interval": [lo, hi], "level": 0.8,
                "probabilities": D.threshold_table(dist, s, mu), "distribution": "negative_binomial" if var > mu * 1.02 else "poisson",
                "pmf": [[k, round(float(dist.pmf(k)), 4)] for k in range(0, int(max(hi * 1.6, 8)) + 1)],
                "structural": round(float(row[f"struct_{s}"]), 2), "ml": round(float(row[f"gbm_{s}"]), 2),
                "season_avg": round(float(season_hist[s].mean()), 2) if len(season_hist) else None,
                "last10_avg": round(float(hist[s].tail(10).mean()), 2) if len(hist) else None,
                "hit_rates": _hit_rates(season_hist, s, mu),
                "factors": _factors(row, model, s, mu, adj, notes, names), "confidence": conf, "confidence_score": cscore,
                "teammate_adjustment": notes,
            }
        for combo, parts in NBA_COMBOS.items():
            samples = D.copula_sum([mus[p] for p in parts], [varps[p] for p in parts], model.combo_corr(parts))
            sm = D.sample_summary(samples, combo)
            hist_vals = hist[parts].sum(axis=1)
            sh_vals = season_hist[parts].sum(axis=1) if len(season_hist) else hist_vals
            confs = [projections[p]["confidence_score"] for p in parts]
            cs = float(np.mean(confs))
            projections[combo] = {
                "label": NBA_STAT_LABELS[combo], "expected": round(sm["mean"], 2), "std": round(sm["std"], 2),
                "interval": [round(sm["low"]), round(sm["high"])], "level": 0.8, "probabilities": sm["probabilities"],
                "distribution": "monte_carlo_gaussian_copula", "simulations": len(samples),
                "pmf": [[int(k), round(float((samples == k).mean()), 4)]
                        for k in range(int(np.quantile(samples, 0.005)), int(np.quantile(samples, 0.995)) + 1)],
                "season_avg": round(float(sh_vals.mean()), 2) if len(sh_vals) else None,
                "last10_avg": round(float(hist_vals.tail(10).mean()), 2) if len(hist_vals) else None,
                "hit_rates": {lbl: D.empirical_hit_rates((sh_vals if n is None else hist_vals.tail(n)).to_numpy(float), combo, sm["mean"])
                              for lbl, n in (("last5", 5), ("last10", 10), ("last20", 20), ("season", None))},
                "components": parts, "confidence": projections[parts[0]]["confidence"] if cs else "Insufficient",
                "confidence_score": round(cs, 3),
                "factors": [{"factor": "components", "label": "Sum of component projections",
                             "pct": 0.0, "effect": 0.0,
                             "detail": " + ".join(f"{NBA_STAT_LABELS[p]} {mus[p]:.1f}" for p in parts) + "; correlation from league residuals"}],
            }
        conf_c, _ = _confidence(int(row["n_prev"]), row["min_std10"], row["ewm_min"], 0, questionable)
        for combo in NBA_COMBOS:
            projections[combo]["confidence"] = conf_c if projections[combo]["confidence_score"] else "Insufficient"
        out[pid] = {
            "player_id": pid, "team_id": int(row["team_id"]), "opponent_id": int(row["opponent_id"]), "is_home": bool(row["is_home_f"] > 0.5),
            "games_used": int(row["n_prev"]), "minutes_projection": round(_min_proj(model, row), 1),
            "rest_days": float(row["team_rest"]), "back_to_back": bool(row["b2b"] > 0.5),
            "injury": {"status": inj.status, "detail": inj.detail, "reported_at": inj.reported_at.isoformat()} if inj else None,
            "projections": projections,
            "model": {"key": NP.MODEL_KEY, "version": NP.VERSION, "model_version_id": mv_id, "engine": model.metrics.get("engine"),
                      "trained_at": model.trained_at.isoformat() if model.trained_at else None, "training_rows": model.training_rows,
                      "fingerprint": model.fingerprint},
            "data_freshness": freshness.isoformat() if freshness else None,
            "generated_at": datetime.utcnow().isoformat(),
            "as_of": datetime.utcnow().isoformat(),
        }
    return out


def usage_rate(pg: pd.DataFrame, tg: pd.DataFrame, player_id: int, last_n: int | None = None) -> float | None:
    """Basketball-Reference box-score USG% with team minutes approximated as 240 per game."""
    h = pg[(pg["player_id"] == player_id) & pg["played"]].sort_values("date")
    if last_n:
        h = h.tail(last_n)
    if h.empty:
        return None
    t = tg.set_index(["match_id", "team_id"])
    try:
        tt = t.loc[list(zip(h["match_id"], h["team_id"]))]
    except KeyError:
        return None
    p_use = (h["fga"].fillna(0) + 0.44 * h["fta"].fillna(0) + h["turnovers"].fillna(0)).sum()
    t_use = (tt["fga"] + 0.44 * tt["fta"] + tt["tov"]).sum()
    mins = h["minutes"].sum()
    if not mins or not t_use:
        return None
    return round(float(100 * p_use * (240 * len(h) / 5) / (mins * t_use)), 1)


def player_profile(db: Session, player_id: int) -> dict:
    """Descriptive analytics (no model): windows, splits, opponents, consistency, trend, role."""
    player = db.get(Player, player_id)
    if not player:
        raise LookupError("player not found")
    _, feats, _ = NP.get_model()
    pg, tg = NP.cached_frames()
    h = pg[(pg["player_id"] == player_id)].sort_values("date")
    played = h[h["played"]]
    if played.empty:
        return {"player": _player_dict(db, player), "games": [], "message": "No NBA games with minutes recorded for this player."}
    cur_season = played["season_id"].iloc[-1]
    season = played[played["season_id"] == cur_season]
    stats = NBA_STATS + list(NBA_COMBOS) + ["minutes"]

    def summary(df):
        return {s: round(float(df[s].mean()), 2) if len(df) else None for s in stats} | {"games": int(len(df))}

    windows = {f"last{n}": summary(season.tail(n)) for n in (5, 10, 15, 20)}
    windows["season"] = summary(season)
    windows["career_in_db"] = summary(played)
    splits = {"home": summary(season[season["is_home"]]), "away": summary(season[~season["is_home"]])}
    # opponent strength terciles from pre-game defensive factor on points
    pf = feats[(feats["player_id"] == player_id) & (feats["season_id"] == cur_season)][["match_id", "def_factor_points"]]
    s2 = season.merge(pf, on="match_id", how="left")
    if s2["def_factor_points"].notna().sum() >= 6:
        q = s2["def_factor_points"].quantile([1 / 3, 2 / 3]).to_list()
        splits["vs_strong_defences"] = summary(s2[s2["def_factor_points"] <= q[0]])
        splits["vs_average_defences"] = summary(s2[(s2["def_factor_points"] > q[0]) & (s2["def_factor_points"] <= q[1])])
        splits["vs_weak_defences"] = summary(s2[s2["def_factor_points"] > q[1]])
    consistency = {}
    for s in ["points", "rebounds", "assists", "threes_made", "pra", "minutes"]:
        v = season[s].astype(float)
        if len(v) >= 5 and v.mean() > 0:
            consistency[s] = {"mean": round(float(v.mean()), 2), "std": round(float(v.std()), 2), "cv": round(float(v.std() / v.mean()), 3),
                              "p10": float(v.quantile(0.1)), "p90": float(v.quantile(0.9))}
    trend = {}
    last10 = season.tail(10)
    for s in ["points", "rebounds", "assists", "pra", "minutes"]:
        if len(last10) >= 6:
            lr = sps.linregress(np.arange(len(last10)), last10[s].astype(float))
            trend[s] = {"slope_per_game": round(float(lr.slope), 3), "p_value": round(float(lr.pvalue), 4)}
    role = {"starter_share_last5": round(float(season.tail(5)["starter"].mean()), 2), "starter_share_season": round(float(season["starter"].mean()), 2),
            "minutes_last5": round(float(season.tail(5)["minutes"].mean()), 1), "minutes_season": round(float(season["minutes"].mean()), 1),
            "usage_rate_season": usage_rate(pg, tg, player_id), "usage_rate_last10": usage_rate(pg, tg, player_id, 10)}
    team_names = dict(db.execute(select(Team.id, Team.abbreviation)).all())
    games = [{"match_id": int(r.match_id), "date": r.date.isoformat(), "opponent": team_names.get(r.opponent_id), "opponent_id": int(r.opponent_id),
              "home": bool(r.is_home), "starter": bool(r.starter), "minutes": r.minutes, **{s: (None if pd.isna(r[s]) else float(r[s]))
                                                                                             for s in NBA_STATS + list(NBA_COMBOS)},
              "fga": None if pd.isna(r.fga) else int(r.fga), "plus_minus": None if pd.isna(r.plus_minus) else int(r.plus_minus),
              "season_type": r.season_type}
             for _, r in played.tail(82).iterrows()]
    dnp = h[~h["played"]].tail(10)
    inj = db.scalar(select(Injury).where(Injury.player_id == player_id, Injury.is_current.is_(True)).order_by(Injury.reported_at.desc()))
    return {"player": _player_dict(db, player), "windows": windows, "splits": splits, "consistency": consistency, "trend": trend, "role": role,
            "games": games, "recent_dnp": [{"date": r.date.isoformat(), "opponent": team_names.get(r.opponent_id)} for _, r in dnp.iterrows()],
            "injury": {"status": inj.status, "detail": inj.detail, "reported_at": inj.reported_at.isoformat()} if inj else None,
            "data_freshness": (nba_freshness(db) or datetime.utcnow()).isoformat(), "source": "espn"}


def vs_opponent(pg: pd.DataFrame, player_id: int, opponent_id: int) -> dict:
    h = pg[(pg["player_id"] == player_id) & pg["played"] & (pg["opponent_id"] == opponent_id)].sort_values("date")
    if h.empty:
        return {"games": 0}
    return {"games": int(len(h)), **{s: round(float(h[s].mean()), 2) for s in NBA_STATS + list(NBA_COMBOS) + ["minutes"]},
            "log": [{"date": r.date.isoformat(), "points": r.points, "rebounds": r.rebounds, "assists": r.assists, "minutes": r.minutes}
                    for _, r in h.tail(10).iterrows()]}


def _player_dict(db: Session, p: Player) -> dict:
    t = p.team
    return {"id": p.id, "name": p.name, "position": p.position, "headshot": p.headshot, "jersey": p.jersey,
            "team": {"id": t.id, "name": t.name, "abbreviation": t.abbreviation, "logo": t.logo} if t else None, "sport": "nba"}
