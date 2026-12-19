"""ESPN public site JSON adapter (no key). Verified endpoints (2026-12-19):

  /apis/site/v2/sports/{ref}/scoreboard?dates=YYYYMM&limit=1000   month of events
  /apis/site/v2/sports/{ref}/summary?event={id}                    box score, lineups, odds, injuries
  /apis/site/v2/sports/basketball/nba/injuries                     league-wide injury report

These endpoints are undocumented and unlicensed; suitable for research/development only.
"""
from __future__ import annotations

import calendar
import re
from datetime import date, datetime, timezone

from .base import (EventDetailDTO, EventDTO, InjuryDTO, OddsDTO, PlayerDTO, PlayerLineDTO, SportsDataProvider,
                   TeamDTO, TeamLineDTO, american_to_decimal, parse_american)
from .http import ResilientClient

BASE = "https://site.api.espn.com/apis/site/v2/sports"

NBA_SEASON_TYPES = {1: "preseason", 2: "regular", 3: "playoffs", 5: "play-in"}

FOOTBALL_TEAM_KEYS = {
    "foulsCommitted": "fouls", "yellowCards": "yellow_cards", "redCards": "red_cards", "offsides": "offsides",
    "wonCorners": "corners", "saves": "saves", "possessionPct": "possession", "totalShots": "shots",
    "shotsOnTarget": "shots_on_target", "accuratePasses": "accurate_passes", "totalPasses": "passes",
    "totalTackles": "tackles", "effectiveTackles": "tackles_won", "interceptions": "interceptions",
    "blockedShots": "blocked_shots", "totalCrosses": "crosses", "accurateCrosses": "accurate_crosses",
    "totalClearance": "clearances", "penaltyKickGoals": "penalty_goals", "penaltyKickShots": "penalty_shots",
    "totalLongBalls": "long_balls",
}
FOOTBALL_PLAYER_KEYS = {
    "totalGoals": "goals", "goalAssists": "assists", "totalShots": "shots", "shotsOnTarget": "shots_on_target",
    "foulsCommitted": "fouls", "foulsSuffered": "fouls_suffered", "yellowCards": "yellow_cards", "redCards": "red_cards",
    "saves": "saves", "offsides": "offsides", "goalsConceded": "goals_conceded", "appearances": "appearances",
    "subIns": "sub_ins", "ownGoals": "own_goals", "shotsFaced": "shots_faced",
}
NBA_TEAM_KEYS = {
    "totalRebounds": "reb", "offensiveRebounds": "oreb", "defensiveRebounds": "dreb", "assists": "ast", "steals": "stl",
    "blocks": "blk", "totalTurnovers": "tov", "fouls": "pf", "pointsInPaint": "paint_pts", "fastBreakPoints": "fastbreak_pts",
    "turnoverPoints": "pts_off_tov",
}
NBA_PAIR_KEYS = {
    "fieldGoalsMade-fieldGoalsAttempted": ("fgm", "fga"),
    "threePointFieldGoalsMade-threePointFieldGoalsAttempted": ("tpm", "tpa"),
    "freeThrowsMade-freeThrowsAttempted": ("ftm", "fta"),
}


def parse_dt(s: str) -> datetime:
    dt = datetime.fromisoformat(s.replace("Z", "+00:00"))  # accepts "2026-12-19T00:00+00:00" (3.11+)
    if dt.tzinfo:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _num(v) -> float | None:
    if v is None:
        return None
    try:
        return float(str(v).replace("%", "").replace("+", ""))
    except ValueError:
        return None


def _int(v) -> int | None:
    f = _num(v)
    return None if f is None else int(round(f))


def _team(t: dict) -> TeamDTO:
    logo = t.get("logo") or next((l.get("href") for l in t.get("logos", []) if l.get("href")), None)
    return TeamDTO(ref=str(t["id"]), name=t.get("displayName") or t.get("name") or str(t["id"]),
                   short_name=t.get("shortDisplayName"), abbreviation=t.get("abbreviation"), logo=logo, color=t.get("color"))


def _status(st: dict) -> tuple[str, str | None]:
    t = st.get("type", {})
    name = t.get("name", "")
    detail = t.get("shortDetail") or t.get("detail")
    if "POSTPONED" in name:
        return "postponed", detail
    if "CANCELED" in name or "CANCELLED" in name or "ABANDONED" in name:
        return "canceled", detail
    if t.get("completed") or t.get("state") == "post":
        return "final", detail
    if t.get("state") == "in":
        return "live", detail
    return "scheduled", detail


def _player(a: dict) -> PlayerDTO:
    pid = a.get("id")
    if not pid:
        for l in a.get("links", []):
            m = re.search(r"/id/(\d+)", l.get("href", ""))
            if m:
                pid = m.group(1)
                break
    pos = a.get("position") or {}
    return PlayerDTO(ref=str(pid), name=a.get("displayName") or a.get("fullName") or str(pid),
                     position=pos.get("abbreviation") if isinstance(pos, dict) else None,
                     headshot=(a.get("headshot") or {}).get("href"), jersey=a.get("jersey"))


class ESPNProvider(SportsDataProvider):
    key = "espn"
    name = "ESPN public JSON"
    requires_key = False

    def __init__(self, client: ResilientClient | None = None):
        self.client = client

    def is_configured(self) -> bool:
        return True

    def supports(self, competition_key: str) -> bool:
        return True  # coverage per competition is defined in competitions.py and verified at ingestion

    # ---------------------------------------------------------------- events
    def _event(self, e: dict, sport: str, comp_kind: str) -> EventDTO | None:
        comp = (e.get("competitions") or [e])[0]
        comps = comp.get("competitors", [])
        home = next((c for c in comps if c.get("homeAway") == "home"), None)
        away = next((c for c in comps if c.get("homeAway") == "away"), None)
        if not home or not away:
            return None
        status, detail = _status(comp.get("status") or e.get("status") or {})
        season = e.get("season") or {}
        if sport == "nba":
            stype = NBA_SEASON_TYPES.get(season.get("type"), "regular")
        else:
            stype = "cup" if comp_kind == "cup" else "regular"
        hs, as_ = (_int(home.get("score")), _int(away.get("score"))) if status in ("final", "live") else (None, None)
        if isinstance(home.get("score"), dict):
            hs, as_ = _int(home["score"].get("value")), _int(away["score"].get("value"))
        return EventDTO(
            ref=str(e["id"]), start_time=parse_dt(e.get("date") or comp.get("date")), status=status, status_detail=detail,
            season_year=season.get("year"), season_label=season.get("slug") or season.get("name"), season_type=stype,
            home=_team(home["team"]), away=_team(away["team"]), home_score=hs, away_score=as_,
            venue=(comp.get("venue") or {}).get("fullName"), neutral_site=bool(comp.get("neutralSite")),
        )

    async def list_events(self, competition_key: str, provider_ref: str, year: int, month: int, *, sport: str = "football",
                          comp_kind: str = "league") -> list[EventDTO]:
        last_day = date(year, month, calendar.monthrange(year, month)[1])
        immutable = (date.today() - last_day).days > 3
        data = await self.client.get_json(f"{BASE}/{provider_ref}/scoreboard", params={"dates": f"{year}{month:02d}", "limit": 1000},
                                          immutable=immutable)
        out = []
        for e in data.get("events", []):
            ev = self._event(e, sport, comp_kind)
            if ev:
                out.append(ev)
        return out

    async def list_day(self, provider_ref: str, day: date, *, sport: str, comp_kind: str) -> list[EventDTO]:
        data = await self.client.get_json(f"{BASE}/{provider_ref}/scoreboard", params={"dates": day.strftime("%Y%m%d"), "limit": 500})
        return [ev for e in data.get("events", []) if (ev := self._event(e, sport, comp_kind))]

    # ---------------------------------------------------------------- detail
    async def event_detail(self, competition_key: str, provider_ref: str, event_ref: str, immutable: bool, *, sport: str = "football",
                           comp_kind: str = "league") -> EventDetailDTO:
        d = await self.client.get_json(f"{BASE}/{provider_ref}/summary", params={"event": event_ref}, immutable=immutable)
        header = d.get("header", {})
        hcomp = (header.get("competitions") or [{}])[0]
        ev_raw = {"id": event_ref, "date": hcomp.get("date"), "season": header.get("season", {}), "competitions": [hcomp]}
        if sport == "nba" and hcomp.get("type"):
            pass
        event = self._event(ev_raw, sport, comp_kind)
        if event is None:
            raise ValueError(f"event {event_ref}: missing competitors")
        home_ref = event.home.ref

        team_lines: list[TeamLineDTO] = []
        for t in d.get("boxscore", {}).get("teams", []):
            tref = str(t["team"]["id"])
            raw = {s["name"]: s.get("displayValue") for s in t.get("statistics", [])}
            stats: dict[str, float] = {}
            if sport == "nba":
                for k, (a, b) in NBA_PAIR_KEYS.items():
                    if k in raw and raw[k] and "-" in str(raw[k]):
                        m, att = str(raw[k]).split("-")[:2]
                        stats[a], stats[b] = float(m), float(att)
                for k, nk in NBA_TEAM_KEYS.items():
                    if (v := _num(raw.get(k))) is not None:
                        stats[nk] = v
                if "tov" not in stats and (v := _num(raw.get("turnovers"))) is not None:
                    stats["tov"] = v
                if all(k in stats for k in ("fga", "oreb", "tov", "fta")):
                    stats["possessions"] = round(stats["fga"] - stats["oreb"] + stats["tov"] + 0.44 * stats["fta"], 2)
            else:
                for k, nk in FOOTBALL_TEAM_KEYS.items():
                    if (v := _num(raw.get(k))) is not None:
                        stats[nk] = v
                if "yellow_cards" in stats or "red_cards" in stats:
                    stats["cards"] = stats.get("yellow_cards", 0) + stats.get("red_cards", 0)
            is_home = tref == home_ref
            score = event.home_score if is_home else event.away_score
            if score is not None:
                stats["goals" if sport != "nba" else "pts"] = float(score)
            team_lines.append(TeamLineDTO(team_ref=tref, is_home=is_home, score=score, stats=stats))

        player_lines: list[PlayerLineDTO] = []
        if sport == "nba":
            for block in d.get("boxscore", {}).get("players", []):
                tref = str(block["team"]["id"])
                for sb in block.get("statistics", []):
                    keys = sb.get("keys") or []
                    for a in sb.get("athletes", []):
                        p = _player(a.get("athlete", {}))
                        vals = dict(zip(keys, a.get("stats") or []))
                        dnp = bool(a.get("didNotPlay")) or not vals
                        nba: dict[str, int | None] = {}
                        minutes = None
                        if not dnp:
                            minutes = _num(vals.get("minutes"))
                            for k, (m_, att_) in NBA_PAIR_KEYS.items():
                                v = vals.get(k)
                                if v and "-" in v:
                                    m, att = v.split("-")[:2]
                                    nba[{"fgm": "fgm", "tpm": "threes_made", "ftm": "ftm"}[m_]] = _int(m)
                                    nba[{"fga": "fga", "tpa": "threes_att", "fta": "fta"}[att_]] = _int(att)
                            for k, col in (("points", "points"), ("rebounds", "rebounds"), ("assists", "assists"), ("turnovers", "turnovers"),
                                           ("steals", "steals"), ("blocks", "blocks"), ("offensiveRebounds", "oreb"),
                                           ("defensiveRebounds", "dreb"), ("fouls", "fouls"), ("plusMinus", "plus_minus")):
                                nba[col] = _int(vals.get(k))
                            if minutes is None or minutes == 0:
                                dnp = minutes is None and nba.get("points") is None
                        player_lines.append(PlayerLineDTO(player=p, team_ref=tref, starter=bool(a.get("starter")), did_not_play=dnp,
                                                          dnp_reason=a.get("reason") if dnp else None, minutes=minutes, nba=nba))
        else:
            for r in d.get("rosters", []):
                tref = str(r["team"]["id"])
                formation = r.get("formation")
                for tl in team_lines:
                    if tl.team_ref == tref:
                        tl.formation = formation
                for a in r.get("roster", []):
                    p = _player(a.get("athlete", {}))
                    if not p.position and isinstance(a.get("position"), dict):
                        p.position = a["position"].get("abbreviation")
                    stats = {}
                    for s in a.get("stats", []):
                        nk = FOOTBALL_PLAYER_KEYS.get(s.get("name"))
                        if nk and (v := _num(s.get("value"))) is not None:
                            stats[nk] = v
                    played = bool(a.get("starter")) or bool(a.get("subbedIn"))
                    player_lines.append(PlayerLineDTO(player=p, team_ref=tref, starter=bool(a.get("starter")), did_not_play=not played,
                                                      dnp_reason=None, minutes=None, stats=stats))

        odds = self._odds(d, sport)
        injuries: list[InjuryDTO] = []
        for t in d.get("injuries", []) or []:
            tref = str((t.get("team") or {}).get("id")) if t.get("team") else None
            for inj in t.get("injuries", []):
                if not inj.get("athlete"):
                    continue
                injuries.append(InjuryDTO(player=_player(inj["athlete"]), team_ref=tref, status=inj.get("status", "Unknown"),
                                          detail=(inj.get("details") or {}).get("type") if isinstance(inj.get("details"), dict) else None,
                                          reported_at=parse_dt(inj["date"]) if inj.get("date") else event.start_time))
        referee = None
        offs = (d.get("gameInfo") or {}).get("officials") or []
        if offs:
            main = next((o for o in offs if "referee" in str((o.get("position") or {}).get("name", "")).lower()), offs[0])
            referee = main.get("displayName") or main.get("fullName")
        return EventDetailDTO(event=event, team_lines=team_lines, player_lines=player_lines, odds=odds, injuries=injuries, referee=referee)

    def _odds(self, d: dict, sport: str) -> list[OddsDTO]:
        out: list[OddsDTO] = []
        entries = d.get("pickcenter") or d.get("odds") or []
        if not entries:
            return out
        pc = entries[0]
        book = (pc.get("provider") or {}).get("name", "unknown")
        ml_market = "moneyline" if sport == "nba" else "1x2"

        def add(market, sel, phase, price, line=None):
            a = parse_american(price)
            if a is None:
                return
            out.append(OddsDTO(bookmaker=book, market=market, selection=sel, phase=phase, price_american=a,
                               price_decimal=round(american_to_decimal(a), 4), line=line))

        ml = pc.get("moneyline")
        if isinstance(ml, dict) and (ml.get("home") or ml.get("away")):
            for sel in ("home", "away", "draw"):
                for ph_src, ph in (("open", "open"), ("close", "latest")):
                    add(ml_market, sel, ph, ((ml.get(sel) or {}).get(ph_src) or {}).get("odds"))
        else:
            add(ml_market, "home", "latest", (pc.get("homeTeamOdds") or {}).get("moneyLine"))
            add(ml_market, "away", "latest", (pc.get("awayTeamOdds") or {}).get("moneyLine"))
        if sport != "nba" and not any(o.selection == "draw" and o.phase == "latest" for o in out):
            add(ml_market, "draw", "latest", (pc.get("drawOdds") or {}).get("moneyLine"))

        tot = pc.get("total")
        if isinstance(tot, dict) and (tot.get("over") or tot.get("under")):
            for sel in ("over", "under"):
                for ph_src, ph in (("open", "open"), ("close", "latest")):
                    node = (tot.get(sel) or {}).get(ph_src) or {}
                    line = _num(str(node.get("line", "")).lstrip("ou")) if node.get("line") else None
                    if line is None and ph == "latest":
                        line = _num(pc.get("overUnder"))
                    if line is not None:
                        add("total", sel, ph, node.get("odds"), line)
        elif pc.get("overUnder") is not None:
            add("total", "over", "latest", pc.get("overOdds"), _num(pc.get("overUnder")))
            add("total", "under", "latest", pc.get("underOdds"), _num(pc.get("overUnder")))

        ps = pc.get("pointSpread")
        if sport == "nba" and isinstance(ps, dict):
            for sel in ("home", "away"):
                for ph_src, ph in (("open", "open"), ("close", "latest")):
                    node = (ps.get(sel) or {}).get(ph_src) or {}
                    if node.get("line") is not None:
                        add("spread", sel, ph, node.get("odds"), _num(node.get("line")))
        return out

    # ---------------------------------------------------------------- injuries
    async def current_injuries(self, competition_key: str, provider_ref: str) -> list[InjuryDTO]:
        if competition_key != "nba":
            return await super().current_injuries(competition_key, provider_ref)
        d = await self.client.get_json(f"{BASE}/basketball/nba/injuries")
        out = []
        for t in d.get("injuries", []):
            tref = str(t.get("id")) if t.get("id") else None
            for inj in t.get("injuries", []):
                a = inj.get("athlete") or {}
                p = _player(a)
                if p.ref in ("None", ""):
                    continue
                detail = inj.get("shortComment") or (inj.get("details") or {}).get("type")
                out.append(InjuryDTO(player=p, team_ref=tref, status=inj.get("status", "Unknown"), detail=detail,
                                     reported_at=parse_dt(inj["date"]) if inj.get("date") else datetime.utcnow()))
        return out
