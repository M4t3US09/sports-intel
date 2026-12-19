"""HTTP API. All routes live under /api. Read endpoints are public (configurable); writes need auth; jobs need admin."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..analytics import insights as I
from ..cache import cached
from ..competitions import COMPETITIONS, as_dict
from ..config import get_settings
from ..db import get_db
from ..ingestion import jobs
from ..ml import evaluation
from ..models import (Competition, Injury, IngestionRun, MarketObservation, Match, ModelVersion, Player, PlayerGameStat, Prediction,
                      SavedAnalysis, Sport, Team, AssistantSession, User)
from ..providers.registry import PROVIDER_INFO, configured
from ..security import ROLES, create_token, current_user, hash_password, optional_user, require_role, verify_password
from ..services import assistant, combo, market
from ..services.match_projection import match_dict, project_match, team_dict
from ..services.nba_projection import next_match_for_team, nba_freshness, player_profile, project_players

api = APIRouter(prefix="/api")


def _match_or_404(db: Session, mid: int) -> Match:
    m = db.get(Match, mid)
    if not m:
        raise HTTPException(404, "match not found")
    return m


# ------------------------------------------------------------------ auth
class Creds(BaseModel):
    email: str = Field(min_length=3, max_length=200, pattern=r"^[^@\s]+@[^@\s]+$")
    password: str = Field(min_length=8, max_length=200)


@api.post("/auth/register")
def register(c: Creds, db: Session = Depends(get_db)):
    if db.scalar(select(User).where(User.email == c.email.lower())):
        raise HTTPException(409, "email already registered")
    first = db.query(User).count() == 0
    u = User(email=c.email.lower(), password_hash=hash_password(c.password), role="admin" if first else "analyst", preferences={})
    db.add(u)
    db.commit()
    return {"token": create_token(u), "user": _user(u)}


@api.post("/auth/login")
def login(c: Creds, db: Session = Depends(get_db)):
    u = db.scalar(select(User).where(User.email == c.email.lower()))
    if not u or not verify_password(c.password, u.password_hash):
        raise HTTPException(401, "invalid credentials")
    return {"token": create_token(u), "user": _user(u)}


def _user(u: User) -> dict:
    return {"id": u.id, "email": u.email, "role": u.role, "preferences": u.preferences or {}}


@api.get("/auth/me")
def me(u: User = Depends(current_user)):
    return _user(u)


@api.put("/auth/preferences")
def prefs(body: dict, u: User = Depends(current_user), db: Session = Depends(get_db)):
    u.preferences = {**(u.preferences or {}), **body}
    db.commit()
    return _user(u)


# ------------------------------------------------------------------ meta / settings
@api.get("/health")
def health():
    return {"status": "ok", "time": datetime.utcnow().isoformat() + "Z"}


@api.get("/meta/competitions")
def competitions(db: Session = Depends(get_db)):
    counts = dict(db.execute(select(Competition.key, func.count(Match.id)).join(Match, isouter=True).group_by(Competition.key)).all())
    return [as_dict(c) | {"matches": counts.get(c.key, 0)} for c in COMPETITIONS]


@api.get("/meta/providers")
def providers(db: Session = Depends(get_db)):
    last = {}
    for r in db.scalars(select(IngestionRun).order_by(IngestionRun.started_at.desc()).limit(200)):
        last.setdefault(r.competition_key, r)
    return {"providers": [{k: v for k, v in p.items()} | {"configured": configured(p["key"])} for p in PROVIDER_INFO],
            "freshness": [{"competition": k, "status": r.status, "finished_at": r.finished_at, "records": r.records_written, "rejected": r.rejected}
                          for k, r in last.items()],
            "settings": {"database": get_settings().database_url.split(":")[0], "cache": "redis" if get_settings().redis_url else "memory",
                         "scheduler_enabled": get_settings().scheduler_enabled, "llm_model": get_settings().anthropic_model}}


@api.get("/meta/ingestion")
def ingestion_runs(limit: int = 50, db: Session = Depends(get_db)):
    rows = db.scalars(select(IngestionRun).order_by(IngestionRun.started_at.desc()).limit(min(limit, 500)))
    return [{"id": r.id, "provider": r.provider, "competition": r.competition_key, "job": r.job, "status": r.status, "started_at": r.started_at,
             "finished_at": r.finished_at, "records_in": r.records_in, "written": r.records_written, "rejected": r.rejected,
             "errors": (r.errors or [])[:5]} for r in rows]


@api.get("/meta/jobs")
def job_status():
    return jobs.job_state()


@api.post("/meta/jobs/{name}")
def run_job(name: str, _: User = Depends(require_role("admin"))):
    from ..ml import backtest, nba_player
    from ..services import predictions
    fns = {"sync": jobs.full_cycle, "predict": predictions.predict_upcoming, "resolve": predictions.resolve_all,
           "train": nba_player.train_and_register,
           "backtest": lambda: {"nba": backtest.backtest_nba(), "football": backtest.backtest_football()}}
    if name not in fns:
        raise HTTPException(404, f"unknown job; choose from {sorted(fns)}")
    if not jobs.run_in_background(name, fns[name]):
        raise HTTPException(409, f"job already running: {jobs.job_state()['running']}")
    return {"started": name}


@api.get("/meta/models")
def models(db: Session = Depends(get_db)):
    return [{"id": m.id, "key": m.key, "version": m.version, "sport": m.sport, "description": m.description, "is_baseline": m.is_baseline,
             "trained_at": m.trained_at, "training_rows": m.training_rows, "metrics": m.metrics} for m in db.scalars(select(ModelVersion))]


# ------------------------------------------------------------------ overview
@api.get("/overview")
def overview(db: Session = Depends(get_db)):
    def build():
        now = datetime.utcnow()
        upcoming = db.scalars(select(Match).where(Match.status == "scheduled", Match.start_time.between(now, now + timedelta(hours=48)))
                              .order_by(Match.start_time).limit(40)).all()
        preds = defaultdict(dict)
        for p in db.scalars(select(Prediction).where(Prediction.match_id.in_([m.id for m in upcoming]), Prediction.source == "live",
                                                     Prediction.subject_key == "m", Prediction.target.in_(["home_win", "result_1x2", "total_points", "total_goals"]))):
            if not p.model_version.is_baseline:
                preds[p.match_id][p.target] = {"expected": p.expected_value, "probabilities": p.probabilities, "confidence": p.confidence}
        counts = dict(db.execute(select(Sport.key, func.count(Match.id)).select_from(Match).join(Competition).join(Sport)
                                 .where(Match.status == "final").group_by(Sport.key)).all())
        acc = evaluation.summary(db, source="live")
        return {"generated_at": now.isoformat() + "Z", "data_freshness": {"nba": nba_freshness(db)},
                "counts": {"final_matches": counts, "player_games": db.query(PlayerGameStat).count(),
                           "live_predictions": db.query(Prediction).filter(Prediction.source == "live").count(),
                           "resolved_live": db.query(Prediction).filter(Prediction.source == "live", Prediction.resolved_at.isnot(None)).count(),
                           "current_injuries": db.query(Injury).filter(Injury.is_current).count()},
                "upcoming": [match_dict(m) | {"predictions": preds.get(m.id, {})} for m in upcoming],
                "accuracy": acc.get("groups", [])[:8], "discoveries": I.discover(db)[:4]}
    return cached(f"an:overview:{db.query(Match).count()}", 300, build)


# ------------------------------------------------------------------ matches
@api.get("/matches")
def matches(sport: str | None = None, competition: str | None = None, status: str | None = None, team_id: int | None = None,
            date_from: datetime | None = None, date_to: datetime | None = None, limit: int = Query(100, le=500), db: Session = Depends(get_db)):
    q = select(Match).join(Competition).join(Sport)
    if sport:
        q = q.where(Sport.key == sport)
    if competition:
        q = q.where(Competition.key == competition)
    if status:
        q = q.where(Match.status == status)
    if team_id:
        q = q.where(or_(Match.home_team_id == team_id, Match.away_team_id == team_id))
    if date_from:
        q = q.where(Match.start_time >= date_from)
    if date_to:
        q = q.where(Match.start_time <= date_to)
    order = Match.start_time.asc() if status == "scheduled" else Match.start_time.desc()
    return [match_dict(m) for m in db.scalars(q.order_by(order).limit(limit))]


@api.get("/matches/{mid}")
def match_detail(mid: int, players: bool = True, db: Session = Depends(get_db)):
    _match_or_404(db, mid)
    return cached(f"an:match:{mid}:{players}:{db.query(Match).count()}", 600, lambda: project_match(db, mid, with_players=players))


@api.get("/matches/{mid}/players")
def match_players(mid: int, db: Session = Depends(get_db)):
    m = _match_or_404(db, mid)
    if m.competition.key != "nba":
        raise HTTPException(400, "player projections are available for NBA matches")
    def build():
        out = project_players(db, m)
        names = dict(db.execute(select(Player.id, Player.name).where(Player.id.in_(list(out)))).all())
        return {"match": match_dict(m), "players": [v | {"name": names.get(k)} for k, v in out.items()]}
    return cached(f"an:mplayers:{mid}:{db.query(Match).count()}", 600, build)


# ------------------------------------------------------------------ teams / players
@api.get("/teams")
def teams(sport: str | None = None, competition: str | None = None, db: Session = Depends(get_db)):
    q = select(Team).join(Sport)
    if sport:
        q = q.where(Sport.key == sport)
    if competition:
        ids = select(Match.home_team_id).join(Competition).where(Competition.key == competition)
        q = q.where(Team.id.in_(ids))
    return [team_dict(t) for t in db.scalars(q.order_by(Team.name))]


@api.get("/teams/{tid}")
def team(tid: int, db: Session = Depends(get_db)):
    if not db.get(Team, tid):
        raise HTTPException(404, "team not found")
    return cached(f"an:team:{tid}:{db.query(Match).count()}", 600, lambda: I.team_profile(db, tid))


@api.get("/players/search")
def player_search(q: str = Query(min_length=2), sport: str | None = None, limit: int = 20, db: Session = Depends(get_db)):
    s = select(Player, Sport.key).join(Sport).where(Player.name.ilike(f"%{q}%"))
    if sport:
        s = s.where(Sport.key == sport)
    return [{"id": p.id, "name": p.name, "sport": k, "position": p.position, "team_id": p.team_id, "headshot": p.headshot}
            for p, k in db.execute(s.order_by(Player.name).limit(min(limit, 100)))]


@api.get("/players/{pid}")
def player(pid: int, db: Session = Depends(get_db)):
    p = db.get(Player, pid)
    if not p:
        raise HTTPException(404, "player not found")
    nba = db.scalar(select(Sport.key).where(Sport.id == p.sport_id)) == "nba"
    return cached(f"an:player:{pid}:{db.query(Match).count()}", 600,
                  lambda: (player_profile(db, pid) if nba else I.football_player_profile(db, pid)) | {"sport": "nba" if nba else "football"})


@api.get("/players/{pid}/projection")
def player_projection(pid: int, db: Session = Depends(get_db)):
    p = db.get(Player, pid)
    if not p or not p.team_id:
        raise HTTPException(404, "player not found")
    m = next_match_for_team(db, p.team_id)
    if not m:
        return {"match": None, "projection": None, "message": "No scheduled NBA game in the ingested schedule."}
    def build():
        out = project_players(db, m, player_ids=[pid], min_minutes=0)
        return {"match": match_dict(m), "projection": out.get(pid),
                "message": None if out.get(pid) else "Not projected: listed out or insufficient recent minutes."}
    return cached(f"an:pproj:{pid}:{m.id}:{db.query(Match).count()}", 600, build)


@api.get("/nba/injuries")
def injuries(db: Session = Depends(get_db)):
    rows = db.execute(select(Injury, Player.name, Team.abbreviation).join(Player, Player.id == Injury.player_id)
                      .join(Team, Team.id == Injury.team_id, isouter=True).where(Injury.is_current)).all()
    return [{"player_id": i.player_id, "name": n, "team": a, "status": i.status, "detail": i.detail, "reported_at": i.reported_at,
             "source": i.source} for i, n, a in rows]


@api.get("/football/standings")
def standings(competition: str, db: Session = Depends(get_db)):
    ms = db.scalars(select(Match).join(Competition).where(Competition.key == competition, Match.status == "final")).all()
    t = defaultdict(lambda: dict(p=0, w=0, d=0, l=0, gf=0, ga=0, pts=0))
    for m in ms:
        for tid, gf, ga in ((m.home_team_id, m.home_score, m.away_score), (m.away_team_id, m.away_score, m.home_score)):
            if gf is None:
                continue
            r = t[tid]
            r["p"] += 1; r["gf"] += gf; r["ga"] += ga
            k = "w" if gf > ga else "d" if gf == ga else "l"
            r[k] += 1; r["pts"] += {"w": 3, "d": 1, "l": 0}[k]
    names = {x.id: team_dict(x) for x in db.scalars(select(Team).where(Team.id.in_(list(t))))}
    rows = sorted(({"team": names[k], **v, "gd": v["gf"] - v["ga"]} for k, v in t.items()), key=lambda r: (-r["pts"], -r["gd"], -r["gf"]))
    return {"competition": competition, "note": "Computed from ingested final results (cup competitions: all phases combined).", "rows": rows}


# ------------------------------------------------------------------ explorer / discovery / compare
@api.get("/explorer/screener")
def screener(stat: str = "points", threshold: float = 20, last_n: int = 10, min_hits: int | None = None, db: Session = Depends(get_db)):
    return I.nba_screener(db, stat, threshold, last_n=last_n, min_hits=min_hits)


@api.get("/explorer/consistency")
def consistency(stat: str = "points", last_n: int = 15, db: Session = Depends(get_db)):
    return I.nba_consistency(db, stat, last_n=last_n)


@api.get("/explorer/trends")
def trends(stat: str = "points", last_n: int = 10, direction: str = "up", db: Session = Depends(get_db)):
    return I.nba_trends(db, stat, last_n=last_n, direction=direction)


@api.get("/explorer/home-away")
def home_away(stat: str = "points", db: Session = Depends(get_db)):
    return I.nba_home_away(db, stat)


@api.get("/explorer/team-trends")
def team_trends(sport: str = "football", stat: str = "corners", side: str = "for", last_n: int = 5, competition: str | None = None,
                db: Session = Depends(get_db)):
    try:
        return I.team_trends(db, sport, stat, side=side, last_n=last_n, competition=competition)
    except ValueError as e:
        raise HTTPException(400, str(e))


@api.get("/explorer/discover")
def discover(db: Session = Depends(get_db)):
    return cached(f"an:discover:{db.query(Match).count()}", 900, lambda: I.discover(db))


@api.get("/compare/players")
def compare_players(ids: str, last_n: int = 10, db: Session = Depends(get_db)):
    return I.compare_players(db, [int(x) for x in ids.split(",") if x][:4], last_n=last_n)


@api.get("/compare/teams")
def compare_teams(ids: str, focus: str | None = None, db: Session = Depends(get_db)):
    return I.compare_teams(db, [int(x) for x in ids.split(",") if x][:4], focus=focus)


# ------------------------------------------------------------------ market intelligence (informational only)
@api.get("/market/match/{mid}")
def market_match(mid: int, db: Session = Depends(get_db)):
    m = _match_or_404(db, mid)
    return project_match(db, mid, with_players=False).get("market") or market.market_view(db, m)


class CalcIn(BaseModel):
    prices: list[float] = Field(min_length=2, max_length=10)
    format: str = "decimal"


@api.post("/market/calculator")
def calculator(body: CalcIn):
    try:
        return market.calculator(body.prices, body.format) | {"source": "user input", "disclaimer": market.DISCLAIMER}
    except (ValueError, ZeroDivisionError) as e:
        raise HTTPException(400, str(e))


@api.get("/market/movement")
def movement(sport: str | None = None, db: Session = Depends(get_db)):
    """Largest open→latest implied-probability moves for upcoming matches."""
    now = datetime.utcnow()
    q = (select(MarketObservation, Match).join(Match).join(Competition).join(Sport)
         .where(Match.status == "scheduled", Match.start_time > now, MarketObservation.phase.in_(["open", "latest"]),
                MarketObservation.market.in_(["moneyline", "1x2"])))
    if sport:
        q = q.where(Sport.key == sport)
    g: dict = defaultdict(dict)
    ms = {}
    for o, m in db.execute(q):
        g[(m.id, o.selection)][o.phase] = o.price_decimal
        ms[m.id] = m
    rows = []
    for (mid, sel), ph in g.items():
        if "open" in ph and "latest" in ph:
            a, b = 1 / ph["open"], 1 / ph["latest"]
            rows.append({"match": match_dict(ms[mid]), "selection": sel, "open_decimal": ph["open"], "latest_decimal": ph["latest"],
                         "open_implied": round(a, 4), "latest_implied": round(b, 4), "change": round(b - a, 4)})
    return {"disclaimer": market.DISCLAIMER, "rows": sorted(rows, key=lambda r: -abs(r["change"]))[:50]}


# ------------------------------------------------------------------ assistant / search
class AskIn(BaseModel):
    question: str = Field(min_length=2, max_length=500)
    session_id: str | None = None


class ComboIn(BaseModel):
    legs: list[dict] = Field(min_length=1, max_length=10)


@api.post("/combo/evaluate")
def combo_evaluate(body: ComboIn, db: Session = Depends(get_db)):
    try:
        return combo.evaluate(db, body.legs)
    except combo.LegError as e:
        raise HTTPException(400, str(e))


@api.post("/assistant/ask")
def ask(body: AskIn, db: Session = Depends(get_db), u: User | None = Depends(optional_user)):
    return assistant.ask(db, body.question, body.session_id, u.id if u else None)


@api.get("/assistant/sessions/{sid}")
def assistant_session(sid: str, db: Session = Depends(get_db)):
    s = db.get(AssistantSession, sid)
    if not s:
        raise HTTPException(404, "session not found")
    return {"id": s.id, "messages": s.messages, "context": s.context}


@api.get("/search")
def search(q: str = Query(min_length=2), db: Session = Depends(get_db)):
    """Quick entity search for the command bar."""
    return {"entities": assistant.find_entities(db, q)[:10],
            "players": player_search(q=q, sport=None, limit=8, db=db),
            "teams": [team_dict(t) for t in db.scalars(select(Team).where(Team.name.ilike(f"%{q}%")).limit(8))]}


# ------------------------------------------------------------------ predictions history / accuracy
@api.get("/predictions")
def predictions(source: str = "live", sport: str | None = None, status: str | None = None, target: str | None = None,
                include_baselines: bool = False, limit: int = Query(200, le=1000), db: Session = Depends(get_db)):
    q = select(Prediction, ModelVersion, Match).join(ModelVersion).join(Match).where(Prediction.source == source)
    if sport:
        q = q.where(Prediction.sport == sport)
    if target:
        q = q.where(Prediction.target == target)
    if not include_baselines:
        q = q.where(ModelVersion.is_baseline.is_(False))
    if status == "resolved":
        q = q.where(Prediction.resolved_at.isnot(None))
    elif status == "pending":
        q = q.where(Prediction.resolved_at.is_(None))
    rows = db.execute(q.order_by(Match.start_time.desc()).limit(limit)).all()
    pnames = dict(db.execute(select(Player.id, Player.name).where(Player.id.in_({p.player_id for p, _, _ in rows if p.player_id}))).all())
    return [{"id": p.id, "match": match_dict(m), "target": p.target, "subject": pnames.get(p.player_id) if p.player_id else p.subject_key,
             "expected": p.expected_value, "interval": [p.interval_low, p.interval_high], "probabilities": p.probabilities,
             "confidence": p.confidence, "model": f"{mv.key} v{mv.version}", "created_at": p.created_at, "as_of": p.as_of,
             "actual": p.actual_value, "outcome": p.actual_outcome, "resolved_at": p.resolved_at} for p, mv, m in rows]


@api.get("/accuracy/summary")
def accuracy(source: str | None = None, sport: str | None = None, db: Session = Depends(get_db)):
    return cached(f"an:acc:{source}:{sport}:{db.query(Prediction).filter(Prediction.resolved_at.isnot(None)).count()}", 900,
                  lambda: evaluation.summary(db, source=source, sport=sport))


@api.get("/accuracy/timeline")
def accuracy_timeline(target: str, source: str = "backtest", model_key: str | None = None, db: Session = Depends(get_db)):
    return evaluation.timeline(db, target, source=source, model_key=model_key)


# ------------------------------------------------------------------ saved analyses
class SaveIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    kind: str = Field(max_length=40)
    payload: dict = {}
    notes: str | None = None


@api.get("/saved")
def saved(u: User = Depends(current_user), db: Session = Depends(get_db)):
    return [{"id": s.id, "title": s.title, "kind": s.kind, "payload": s.payload, "notes": s.notes, "created_at": s.created_at}
            for s in db.scalars(select(SavedAnalysis).where(SavedAnalysis.user_id == u.id).order_by(SavedAnalysis.created_at.desc()))]


@api.post("/saved")
def save(body: SaveIn, u: User = Depends(current_user), db: Session = Depends(get_db)):
    s = SavedAnalysis(user_id=u.id, **body.model_dump())
    db.add(s)
    db.commit()
    return {"id": s.id}


@api.delete("/saved/{sid}")
def unsave(sid: int, u: User = Depends(current_user), db: Session = Depends(get_db)):
    s = db.get(SavedAnalysis, sid)
    if not s or s.user_id != u.id:
        raise HTTPException(404, "not found")
    db.delete(s)
    db.commit()
    return {"deleted": sid}
