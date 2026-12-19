"""Ingestion: provider DTOs -> validated, de-duplicated, normalised rows with source + timestamps.

Flow per competition:
  1. list events month by month (finished months are served from the raw cache)
  2. upsert teams / season / matches (unique on provider + provider_ref -> idempotent)
  3. fetch details for finished matches never detailed, plus live and upcoming (odds/injury refresh)
  4. upsert team lines, player lines, lineups, odds (open/latest + movement snapshots), injury snapshots
  5. record an IngestionRun with counts and errors
"""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from .. import competitions as comps
from ..cache import invalidate_analytics
from ..config import get_settings
from ..db import session_scope
from ..models import (Competition, DataProvider, Injury, IngestionRun, Lineup, MarketObservation, Match, Player, PlayerGameStat, Season,
                      Sport, Team, TeamGameStat, utcnow)
from ..providers.base import EventDetailDTO, EventDTO, InjuryDTO, PlayerDTO, ProviderUnavailable, TeamDTO
from ..providers.espn import ESPNProvider
from ..providers.http import ResilientClient
from ..providers.registry import PROVIDER_INFO
from . import validate

log = logging.getLogger(__name__)
NBA_COLS = ("points", "rebounds", "assists", "threes_made", "threes_att", "steals", "blocks", "turnovers", "fgm", "fga", "ftm", "fta",
            "oreb", "dreb", "fouls", "plus_minus")


# --------------------------------------------------------------------------- reference data
def ensure_reference_data(db: Session) -> None:
    sports = {s.key: s for s in db.scalars(select(Sport))}
    for key, name in (("nba", "Basketball (NBA)"), ("football", "Football")):
        if key not in sports:
            sports[key] = Sport(key=key, name=name)
            db.add(sports[key])
    db.flush()
    existing = {c.key: c for c in db.scalars(select(Competition))}
    for c in comps.COMPETITIONS:
        row = existing.get(c.key) or Competition(key=c.key)
        row.sport_id, row.name, row.country, row.kind = sports[c.sport].id, c.name, c.country, c.kind
        row.provider, row.provider_ref = c.provider, c.provider_ref
        db.add(row)
    provs = {p.key: p for p in db.scalars(select(DataProvider))}
    for info in PROVIDER_INFO:
        p = provs.get(info["key"]) or DataProvider(key=info["key"])
        p.name, p.kind, p.requires_key, p.notes = info["name"], info["kind"], info["requires_key"], info["notes"]
        db.add(p)
    db.flush()


class _Ctx:
    """Per-run identity maps to avoid repeated lookups."""

    def __init__(self, db: Session, sport: Sport, provider: str):
        self.db, self.sport, self.provider = db, sport, provider
        self.teams: dict[str, Team] = {t.provider_ref: t for t in db.scalars(select(Team).where(Team.sport_id == sport.id, Team.provider == provider))}
        self.players: dict[str, Player] = {p.provider_ref: p for p in db.scalars(select(Player).where(Player.sport_id == sport.id,
                                                                                                    Player.provider == provider))}

    def team(self, t: TeamDTO) -> Team:
        row = self.teams.get(t.ref)
        if row is None:
            row = Team(sport_id=self.sport.id, provider=self.provider, provider_ref=t.ref, name=t.name)
            self.db.add(row)
            self.teams[t.ref] = row
        row.name = t.name or row.name
        row.short_name = t.short_name or row.short_name
        row.abbreviation = t.abbreviation or row.abbreviation
        row.logo = t.logo or row.logo
        row.color = t.color or row.color
        return row

    def player(self, p: PlayerDTO, team: Team | None) -> Player:
        row = self.players.get(p.ref)
        if row is None:
            row = Player(sport_id=self.sport.id, provider=self.provider, provider_ref=p.ref, name=p.name)
            self.db.add(row)
            self.players[p.ref] = row
        row.name = p.name or row.name
        row.position = p.position or row.position
        row.headshot = p.headshot or row.headshot
        row.jersey = p.jersey or row.jersey
        if team is not None:
            if row.id is None:
                self.db.flush()
            row.team = team
        return row


def _upsert_match(ctx: _Ctx, comp: Competition, ev: EventDTO, season_cache: dict) -> Match:
    db = ctx.db
    home, away = ctx.team(ev.home), ctx.team(ev.away)
    season_id = None
    if ev.season_year:
        s = season_cache.get(ev.season_year)
        if s is None:
            s = db.scalar(select(Season).where(Season.competition_id == comp.id, Season.year == ev.season_year))
            if s is None:
                s = Season(competition_id=comp.id, year=ev.season_year, label=ev.season_label or str(ev.season_year))
                db.add(s)
                db.flush()
            season_cache[ev.season_year] = s
        season_id = s.id
    m = db.scalar(select(Match).where(Match.provider == ctx.provider, Match.provider_ref == ev.ref))
    if m is None:
        db.flush()
        m = Match(provider=ctx.provider, provider_ref=ev.ref, competition_id=comp.id, home_team_id=home.id, away_team_id=away.id,
                  start_time=ev.start_time, status=ev.status, source=ctx.provider)
        db.add(m)
    was_final_detailed = m.status == "final" and m.detail_fetched_at is not None
    m.competition_id, m.season_id = comp.id, season_id
    m.start_time, m.status, m.status_detail, m.season_type = ev.start_time, ev.status, ev.status_detail, ev.season_type
    m.home_team, m.away_team = home, away
    m.home_score, m.away_score = ev.home_score, ev.away_score
    m.venue, m.neutral_site = ev.venue or m.venue, ev.neutral_site
    m.fetched_at = utcnow()
    if was_final_detailed and ev.status != "final":
        m.detail_fetched_at = None
    return m


def _write_detail(ctx: _Ctx, m: Match, d: EventDetailDTO, run: IngestionRun) -> None:
    db, sport = ctx.db, ctx.sport.key
    now = utcnow()
    team_by_ref = {m.home_team.provider_ref: m.home_team, m.away_team.provider_ref: m.away_team}
    if d.referee:
        m.referee = d.referee
    existing_tl = {t.team_id: t for t in db.scalars(select(TeamGameStat).where(TeamGameStat.match_id == m.id))}
    for tl in d.team_lines:
        team = team_by_ref.get(tl.team_ref)
        if team is None:
            continue
        try:
            validate.team_line(tl, sport)
        except validate.ValidationError as e:
            run.rejected += 1
            run.errors.append(f"match {m.provider_ref} team {tl.team_ref}: {e}")
            continue
        opp = m.away_team if team.id == m.home_team_id else m.home_team
        row = existing_tl.get(team.id) or TeamGameStat(match_id=m.id, team_id=team.id)
        row.opponent_id, row.is_home, row.score = opp.id, team.id == m.home_team_id, tl.score
        row.stats, row.formation, row.source, row.fetched_at = tl.stats, tl.formation, ctx.provider, now
        db.add(row)
        run.records_written += 1

    existing_pl = {p.player_id: p for p in db.scalars(select(PlayerGameStat).where(PlayerGameStat.match_id == m.id))}
    existing_lu = {l.player_id: l for l in db.scalars(select(Lineup).where(Lineup.match_id == m.id))}
    is_recent = m.start_time > datetime.utcnow() - timedelta(days=21)
    for pl in d.player_lines:
        team = team_by_ref.get(pl.team_ref)
        if team is None:
            continue
        try:
            validate.player_line(pl, sport)
        except validate.ValidationError as e:
            run.rejected += 1
            run.errors.append(f"match {m.provider_ref} player {pl.player.ref}: {e}")
            continue
        player = ctx.player(pl.player, team if is_recent else None)
        if player.id is None:
            db.flush()
        if m.status == "final":
            opp = m.away_team if team.id == m.home_team_id else m.home_team
            row = existing_pl.get(player.id) or PlayerGameStat(match_id=m.id, player_id=player.id)
            row.team_id, row.opponent_id, row.is_home = team.id, opp.id, team.id == m.home_team_id
            row.starter, row.did_not_play, row.dnp_reason, row.minutes = pl.starter, pl.did_not_play, pl.dnp_reason, pl.minutes
            for c in NBA_COLS:
                setattr(row, c, pl.nba.get(c))
            row.stats, row.source, row.fetched_at = pl.stats, ctx.provider, now
            db.add(row)
            existing_pl[player.id] = row
            run.records_written += 1
        if sport == "football" and (pl.starter or not pl.did_not_play):
            lu = existing_lu.get(player.id) or Lineup(match_id=m.id, player_id=player.id)
            lu.team_id, lu.starter, lu.position, lu.source = team.id, pl.starter, pl.player.position, ctx.provider
            db.add(lu)
            existing_lu[player.id] = lu

    # market observations: one open row, one latest row, and a snapshot whenever the latest price/line moved
    prev = {(o.bookmaker, o.market, o.selection, o.phase): o for o in db.scalars(
        select(MarketObservation).where(MarketObservation.match_id == m.id, MarketObservation.phase.in_(("open", "latest"))))}
    for o in d.odds:
        key = (o.bookmaker, o.market, o.selection, o.phase)
        row = prev.get(key)
        moved = row is None or row.price_decimal != o.price_decimal or row.line != o.line
        if row is None:
            row = MarketObservation(match_id=m.id, provider=f"{ctx.provider}_odds", bookmaker=o.bookmaker, market=o.market,
                                    selection=o.selection, phase=o.phase, subject_key=o.subject_key)
        if o.phase == "open" and row.id is not None:
            continue  # opening price is immutable
        row.line, row.line_key = o.line, "" if o.line is None else f"{o.line:g}"
        row.price_american, row.price_decimal, row.observed_at = o.price_american, o.price_decimal, now
        db.add(row)
        if o.phase == "latest" and moved and m.status in ("scheduled", "live"):
            db.add(MarketObservation(match_id=m.id, provider=f"{ctx.provider}_odds", bookmaker=o.bookmaker, market=o.market,
                                     selection=o.selection, phase="snapshot", subject_key=o.subject_key, line=o.line,
                                     line_key=row.line_key, price_american=o.price_american, price_decimal=o.price_decimal, observed_at=now))
    if d.injuries:
        _write_injuries(ctx, d.injuries, mark_current=False)
    m.detail_fetched_at = now


def _write_injuries(ctx: _Ctx, injuries: list[InjuryDTO], mark_current: bool) -> int:
    db = ctx.db
    n = 0
    seen: set[tuple] = set()
    for inj in injuries:
        team = ctx.teams.get(inj.team_ref) if inj.team_ref else None
        player = ctx.player(inj.player, None)
        if player.id is None:
            db.flush()
        k = (player.id, inj.reported_at, inj.status)
        if k in seen:
            continue
        seen.add(k)
        row = db.scalar(select(Injury).where(Injury.player_id == player.id, Injury.reported_at == inj.reported_at, Injury.status == inj.status))
        if row is None:
            row = Injury(player_id=player.id, reported_at=inj.reported_at, status=inj.status, source=ctx.provider)
            db.add(row)
        row.team_id = team.id if team else (player.team_id or row.team_id)
        row.detail = inj.detail or row.detail
        row.fetched_at = utcnow()
        if mark_current:
            row.is_current = True
        elif row.id is None:
            row.is_current = False
        n += 1
    return n


def _months(start: date, end: date) -> list[tuple[int, int]]:
    out, y, m = [], start.year, start.month
    while (y, m) <= (end.year, end.month):
        out.append((y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


# --------------------------------------------------------------------------- jobs
async def _ingest_competition_async(comp_key: str, start: date | None, end: date | None, refresh_upcoming: bool) -> dict:
    cdef = comps.BY_KEY[comp_key]
    s = get_settings()
    start = start or comps.season_start_date(cdef)
    end = end or (date.today() + timedelta(days=s.upcoming_days))
    with session_scope() as db:
        ensure_reference_data(db)
        comp = db.scalar(select(Competition).where(Competition.key == comp_key))
        sport = db.get(Sport, comp.sport_id)
        run = IngestionRun(provider=cdef.provider, competition_key=comp_key, job="competition_sync", errors=[])
        db.add(run)
        db.flush()
        run_id = run.id
    async with ResilientClient() as client:
        prov = ESPNProvider(client)
        results = await asyncio.gather(*[prov.list_events(comp_key, cdef.provider_ref, y, mo, sport=cdef.sport, comp_kind=cdef.kind)
                                         for y, mo in _months(start, end)], return_exceptions=True)
        events: dict[str, EventDTO] = {}
        errors: list[str] = []
        for r in results:
            if isinstance(r, Exception):
                errors.append(f"list_events: {r}")
                continue
            for ev in r:
                if start <= ev.start_time.date() <= end:
                    events[ev.ref] = ev  # dedupe across month boundaries
        stats = {"events_seen": len(events), "rejected": 0, "details": 0, "detail_errors": 0}
        to_detail: list[tuple[int, str, bool]] = []
        with session_scope() as db:
            run = db.get(IngestionRun, run_id)
            run.errors = errors[:]
            comp = db.scalar(select(Competition).where(Competition.key == comp_key))
            ctx = _Ctx(db, db.get(Sport, comp.sport_id), cdef.provider)
            season_cache: dict = {}
            horizon = datetime.utcnow() + timedelta(days=3)
            for ev in events.values():
                run.records_in += 1
                if cdef.sport == "nba" and ev.season_type == "preseason":
                    continue
                try:
                    validate.event(ev)
                except validate.ValidationError as e:
                    run.rejected += 1
                    run.errors.append(f"event {ev.ref}: {e}")
                    continue
                m = _upsert_match(ctx, comp, ev, season_cache)
                db.flush()
                run.records_written += 1
                flag_modified(run, "errors")
                if m.status == "final" and m.detail_fetched_at is None:
                    to_detail.append((m.id, ev.ref, True))
                elif refresh_upcoming and (m.status == "live" or (m.status == "scheduled" and m.start_time <= horizon)):
                    to_detail.append((m.id, ev.ref, False))
        # details in chunks; network concurrent, writes sequential
        for i in range(0, len(to_detail), 40):
            chunk = to_detail[i:i + 40]
            dets = await asyncio.gather(*[prov.event_detail(comp_key, cdef.provider_ref, ref, imm, sport=cdef.sport, comp_kind=cdef.kind)
                                          for _, ref, imm in chunk], return_exceptions=True)
            with session_scope() as db:
                run = db.get(IngestionRun, run_id)
                comp = db.scalar(select(Competition).where(Competition.key == comp_key))
                ctx = _Ctx(db, db.get(Sport, comp.sport_id), cdef.provider)
                for (mid, ref, _), det in zip(chunk, dets):
                    if isinstance(det, Exception):
                        stats["detail_errors"] += 1
                        run.errors = run.errors + [f"detail {ref}: {det}"]
                        continue
                    m = db.get(Match, mid)
                    _write_detail(ctx, m, det, run)
                    stats["details"] += 1
                flag_modified(run, "errors")
        if cdef.sport == "nba":
            try:
                inj = await prov.current_injuries(comp_key, cdef.provider_ref)
                with session_scope() as db:
                    comp = db.scalar(select(Competition).where(Competition.key == comp_key))
                    ctx = _Ctx(db, db.get(Sport, comp.sport_id), cdef.provider)
                    db.execute(update(Injury).where(Injury.is_current.is_(True), Injury.source == cdef.provider).values(is_current=False))
                    stats["injuries"] = _write_injuries(ctx, inj, mark_current=True)
            except (ProviderUnavailable, Exception) as e:  # injuries are optional; never fail the run for them
                errors.append(f"injuries: {e}")
        stats["http_requests"], stats["cache_hits"] = client.requests_made, client.cache_hits
    with session_scope() as db:
        run = db.get(IngestionRun, run_id)
        run.finished_at = utcnow()
        stats["rejected"] = run.rejected
        run.status = "ok" if not run.errors and stats["detail_errors"] == 0 else ("failed" if stats["events_seen"] == 0 else "partial")
        run.errors = (run.errors + errors)[:200]
        prov_row = db.scalar(select(DataProvider).where(DataProvider.key == cdef.provider))
        if prov_row:
            if run.status in ("ok", "partial"):
                prov_row.last_success_at = run.finished_at
            if run.errors:
                prov_row.last_error_at, prov_row.last_error = run.finished_at, str(run.errors[-1])[:500]
        odds_row = db.scalar(select(DataProvider).where(DataProvider.key == "espn_odds"))
        if odds_row and run.status != "failed":
            odds_row.last_success_at = run.finished_at
        stats["status"] = run.status
    invalidate_analytics()
    log.info("ingest %s: %s", comp_key, stats)
    return stats


def ingest_competition(comp_key: str, start: date | None = None, end: date | None = None, refresh_upcoming: bool = True) -> dict:
    return asyncio.run(_ingest_competition_async(comp_key, start, end, refresh_upcoming))


def ingest_all(keys: list[str] | None = None, start: date | None = None) -> dict:
    out = {}
    for k in keys or [c.key for c in comps.COMPETITIONS]:
        try:
            out[k] = ingest_competition(k, start=start)
        except Exception as e:  # one competition failing must not stop the others
            log.exception("ingest %s failed", k)
            out[k] = {"status": "failed", "error": str(e)}
    return out
