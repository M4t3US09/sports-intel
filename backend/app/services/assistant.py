"""Natural-language search + grounded assistant.

Rule-based parser first (deterministic, no key needed); optional Claude fallback for intent parsing and phrasing
(see llm.py). Every answer is computed from platform data; when data is missing the answer says so.
"""
from __future__ import annotations

import difflib
import re
import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..analytics import insights as I
from ..models import AssistantSession, Match, Player, Sport, Team
from . import llm
from .match_projection import match_dict, project_match
from .nba_projection import next_match_for_team, player_profile, project_players

STAT_ALIASES = {
    "points": ["points", "pts", "point", "scoring", "scorers"], "rebounds": ["rebounds", "reb", "boards", "rebound", "rebounders"],
    "assists": ["assists", "ast", "assist", "dimes", "passers"], "threes_made": ["threes", "3pm", "3s", "three pointers", "3-pointers", "triples"],
    "steals": ["steals", "stl"], "blocks": ["blocks", "blk"], "turnovers": ["turnovers", "tov"], "ftm": ["free throws", "ftm"],
    "fgm": ["field goals", "fgm"], "pra": ["pra", "points rebounds assists", "pts+reb+ast"], "pr": ["points rebounds", "pts+reb"],
    "pa": ["points assists", "pts+ast"], "ra": ["rebounds assists", "reb+ast"], "minutes": ["minutes", "mins"],
    "corners": ["corners", "corner"], "cards": ["cards", "bookings"], "yellow_cards": ["yellow cards", "yellows"],
    "shots": ["shots"], "shots_on_target": ["shots on target", "sot"], "fouls": ["fouls"], "offsides": ["offsides"],
    "possession": ["possession"], "passes": ["passes"], "saves": ["saves"], "tackles": ["tackles"], "goals": ["goals", "goal"],
}
NBA_STATS = {"points", "rebounds", "assists", "threes_made", "steals", "blocks", "turnovers", "ftm", "fgm", "pra", "pr", "pa", "ra", "minutes"}
PRONOUNS = re.compile(r"\b(he|him|his|they|them|their|it|that player|that team|same)\b|^(and|what about|how about)\b", re.I)

_index: dict | None = None


def _entity_index(db: Session) -> dict:
    global _index
    n = db.query(Player).count() + db.query(Team).count()
    if _index and _index["n"] == n:
        return _index
    sports = {s.id: s.key for s in db.query(Sport).all()}
    names: dict[str, list] = {}
    for p in db.execute(select(Player.id, Player.name, Player.sport_id)).all():
        names.setdefault(p.name.lower(), []).append(("player", p.id, sports[p.sport_id], p.name))
    for t in db.execute(select(Team.id, Team.name, Team.short_name, Team.abbreviation, Team.sport_id)).all():
        for nm in {t.name, t.short_name}:
            if nm:
                names.setdefault(nm.lower(), []).append(("team", t.id, sports[t.sport_id], t.name))
    _index = {"n": n, "names": names, "keys": list(names)}
    return _index


def find_entities(db: Session, text: str) -> list[dict]:
    idx = _entity_index(db)
    low = re.sub(r"[^\w\s'.-]", " ", text.lower())
    found, used = [], []
    # exact multi-word names first (longest first)
    for key in sorted((k for k in idx["keys"] if len(k) > 3 and k in low), key=len, reverse=True):
        if not re.search(rf"(?<!\w){re.escape(key)}(?!\w)", low) or any(key in u for u in used):
            continue
        used.append(key)
        found.extend(idx["names"][key][:1])
    if not found:  # fuzzy on 2- and 3-grams (handles typos and surnames)
        words = low.split()
        grams = [" ".join(words[i:i + k]) for k in (3, 2, 1) for i in range(len(words) - k + 1)]
        for g in grams:
            if len(g) < 4 or g in STOP:
                continue
            m = difflib.get_close_matches(g, idx["keys"], n=1, cutoff=0.86)
            if not m:  # surname match ("reaves" -> "austin reaves")
                cands = [k for k in idx["keys"] if k.split()[-1] == g and len(g) > 4]
                m = cands[:1] if len(cands) == 1 else []
            if m and m[0] not in used:
                used.append(m[0])
                found.extend(idx["names"][m[0]][:1])
            if len(found) >= 2:
                break
    return [dict(type=t, id=i, sport=s, name=n) for t, i, s, n in found]


STOP = {"points", "rebounds", "assists", "games", "last", "their", "which", "players", "player", "teams", "team", "season", "home",
        "away", "more", "than", "with", "show", "most", "least", "over", "under", "corners", "cards", "shots", "goals", "next",
        "game", "match", "compare", "consistent", "against", "football", "soccer", "minutes", "threes", "blocks", "steals"}


def find_stat(text: str) -> str | None:
    low = text.lower()
    best = None
    for stat, al in STAT_ALIASES.items():
        for a in al:
            if re.search(rf"(?<!\w){re.escape(a)}(?!\w)", low) and (best is None or len(a) > best[1]):
                best = (stat, len(a))
    return best[0] if best else None


def parse(db: Session, q: str, ctx: dict) -> dict:
    low = q.lower().strip()
    ents = find_entities(db, q)
    stat = find_stat(q)
    followup = bool(PRONOUNS.search(low))
    if not ents and followup:
        ents = ctx.get("entities", [])
    if not stat and followup:
        stat = ctx.get("stat")
    nums = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\+?", low)]
    m_hits = re.search(r"(\d+)\s*(?:of|out of|/)\s*(?:the|their|his)?\s*last\s*(\d+)", low)
    m_last = re.search(r"last\s*(\d+)", low)
    threshold = next((float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*\+|(?:over|at least|more than)\s*(\d+(?:\.\d+)?)", low) for x in x if x), None)
    if threshold is None and nums and stat and not m_hits:
        threshold = nums[0] if nums[0] not in {float(m_last.group(1)) if m_last else -1} else None
    p = dict(intent="unknown", sport=None, entities=ents, stat=stat, threshold=threshold,
             last_n=int(m_hits.group(2)) if m_hits else (int(m_last.group(1)) if m_last else None),
             min_hits=int(m_hits.group(1)) if m_hits else None,
             direction="down" if re.search(r"declin|decreas|worse|drop|fall|down", low) else "up")
    sports = {e["sport"] for e in ents}
    p["sport"] = sports.pop() if len(sports) == 1 else ("nba" if (stat in NBA_STATS or "nba" in low) else
                                                       "football" if stat or re.search(r"football|soccer|league|liga", low) else None)
    if re.search(r"\b(compare|vs\.?|versus)\b", low) and len(ents) >= 2:
        p["intent"] = "compare"
    elif re.search(r"discover|pattern|interesting|anomal|insight", low):
        p["intent"] = "discover"
    elif re.search(r"consistent|consistency|reliable|volatil", low):
        p["intent"] = "consistency"
    elif re.search(r"trend|improv|declin|increas|decreas|form|hot|cold", low) and not ents:
        p["intent"] = "trend"
    elif re.search(r"why|explain|reason", low) and ents:
        p["intent"] = "explain"
    elif ents and re.search(r"project|expect|predict|estimate|how many|tonight|next (game|match)|probabilit|chance", low):
        p["intent"] = "match_estimate" if ents[0]["type"] == "team" else "projection"
    elif not ents and (threshold is not None or m_hits) and stat:
        p["intent"] = "screener"
    elif ents:
        p["intent"] = "profile"
    if followup and p["intent"] == "profile" and ctx.get("intent") in ("projection", "match_estimate", "explain"):
        p["intent"] = ctx["intent"]
    if p["intent"] == "unknown" and llm.enabled():
        lp = llm.parse_intent(q, {k: ctx.get(k) for k in ("entities", "stat", "intent")})
        if lp:
            p.update({k: v for k, v in lp.items() if v not in (None, "", "unknown") and k != "entities"})
            if lp.get("entities"):
                p["entities"] = [e for name in lp["entities"] for e in find_entities(db, name)[:1]]
            p["parsed_by"] = "llm"
    return p


def _fmt_rows(rows: list[dict], cols: list[str], n: int = 8) -> str:
    return "\n".join("• " + ", ".join(f"{c}: {r.get(c)}" for c in cols if r.get(c) is not None) for r in rows[:n])


def execute(db: Session, p: dict) -> dict:
    it, ents, stat = p["intent"], p["entities"], p["stat"]
    if it == "screener":
        if p["sport"] == "football" or stat not in NBA_STATS:
            return _text("Threshold screening is available for NBA player stats. For football use the Statistical Explorer team filters.")
        rows = I.nba_screener(db, stat, p["threshold"] or 10, last_n=p["last_n"] or 10, min_hits=p["min_hits"])
        cond = f"{stat} ≥ {p['threshold']:g} in at least {p['min_hits'] or 'most'} of last {p['last_n'] or 10} games"
        return dict(kind="table", data=rows, answer=f"{len(rows)} NBA players with {cond} (current season, games played only)."
                    + ("\n" + _fmt_rows(rows, ["name", "team", "hits", "games", "hit_rate", "average"]) if rows else ""))
    if it == "consistency":
        rows = I.nba_consistency(db, stat if stat in NBA_STATS else "points", last_n=p["last_n"] or 15)
        return dict(kind="table", data=rows, answer=f"Most consistent players by {stat or 'points'} (lowest coefficient of variation, last "
                    f"{p['last_n'] or 15} games):\n" + _fmt_rows(rows, ["name", "team", "mean", "std", "cv"]))
    if it == "trend":
        if p["sport"] == "football" or (stat and stat not in NBA_STATS):
            rows = [r for r in I.team_trends(db, "football", stat or "corners", last_n=p["last_n"] or 5)
                    if (r["change"] > 0) == (p["direction"] == "up")]
            return dict(kind="table", data=rows, answer=f"Football teams whose {stat or 'corners'} changed most vs season (descriptive; "
                        "Welch t-test, not validated as predictive):\n" + _fmt_rows(rows, ["name", "recent_avg", "earlier_avg", "change", "p_value"]))
        rows = I.nba_trends(db, stat or "points", last_n=p["last_n"] or 10, direction=p["direction"])
        return dict(kind="table", data=rows, answer=f"Players trending {p['direction']} in {stat or 'points'} (last {p['last_n'] or 10} vs "
                    "prior games; descriptive only):\n" + _fmt_rows(rows, ["name", "team", "recent_avg", "earlier_avg", "change_pct", "p_value"]))
    if it == "discover":
        rows = I.discover(db)
        return dict(kind="discoveries", data=rows, answer="Statistical discoveries (descriptive patterns; none are claimed predictive "
                    "unless validated):\n" + "\n".join("• " + f"{r['title']}: " + ", ".join(str(i.get("name")) for i in r["items"][:4]) for r in rows[:8]))
    if not ents:
        return _text("I couldn't identify a player, team or stat in that question. Try e.g. 'Which players scored 25+ points in 7 of "
                     "their last 10 games?', 'Compare Jokic and Embiid', or 'Arsenal corners'.")
    e = ents[0]
    if it == "compare":
        same = [x for x in ents if x["type"] == e["type"]]
        data = I.compare_players(db, [x["id"] for x in same]) if e["type"] == "player" else I.compare_teams(db, [x["id"] for x in same])
        return dict(kind="compare", data=data, answer=f"Comparison of {', '.join(x['name'] for x in same)} — see the table for side-by-side "
                    "averages, recent form and splits.")
    if it in ("projection", "explain") and e["type"] == "player":
        if e["sport"] != "nba":
            return dict(kind="profile", data=I.football_player_profile(db, e["id"]),
                        answer=f"Player-level projections are NBA-only. Here is {e['name']}'s recorded football profile.")
        pl = db.get(Player, e["id"])
        m = next_match_for_team(db, pl.team_id) if pl.team_id else None
        if not m:
            return _text(f"No scheduled game found for {e['name']} in the ingested schedule.")
        proj = project_players(db, m, player_ids=[pl.id], min_minutes=0)
        pr = proj.get(pl.id) or proj.get(str(pl.id))
        if not pr:
            return _text(f"{e['name']} is not projected for the next game ({_label(m)}) — listed out or no recent minutes.")
        s = stat or "points"
        st = pr["projections"].get(s)
        lines = [f"Model estimate for {e['name']} — {_label(m)} ({m.start_time:%Y-%m-%d} UTC):"]
        if st:
            lo, hi = st["interval"]
            lines.append(f"{s}: expected {st['expected']:.1f} (80% range {lo:g}–{hi:g}), season avg {st.get('season_avg')}, last 10 {st.get('last10_avg')}.")
            lines += [f"• {f['label']}: {f['pct']:+.1f}% ({f['detail']})" for f in st.get("factors", [])[:5]]
        lines.append(f"Confidence: {st['confidence'] if st else 'n/a'}. Model {pr['model']['key']} v{pr['model']['version']}, data as of {pr['data_freshness']}. Estimates are probabilistic, not certainties.")
        return dict(kind="projection", data=pr, answer="\n".join(lines))
    if it == "match_estimate" and e["type"] == "team":
        m = db.scalars(select(Match).where(Match.status == "scheduled", (Match.home_team_id == e["id"]) | (Match.away_team_id == e["id"]))
                       .order_by(Match.start_time)).first()
        if not m:
            return _text(f"No scheduled match found for {e['name']}.")
        data = project_match(db, m.id, with_players=False)
        return dict(kind="match", data=data, answer=f"Model estimate for {_label(m)} — open the Match Centre for full "
                    "probabilities, thresholds and market comparison.", link=f"/matches/{m.id}")
    if e["type"] == "player":
        data = player_profile(db, e["id"]) if e["sport"] == "nba" else I.football_player_profile(db, e["id"])
        return dict(kind="profile", data=data, answer=f"Profile for {e['name']}.", link=f"/players/{e['id']}")
    data = I.team_profile(db, e["id"])
    return dict(kind="team", data=data, answer=f"Team profile for {e['name']}.", link=f"/teams/{e['id']}")


def _label(m: Match) -> str:
    return f"{m.away_team.name} @ {m.home_team.name}" if m.competition.key == "nba" else f"{m.home_team.name} v {m.away_team.name}"


def _text(msg: str) -> dict:
    return dict(kind="text", data=None, answer=msg)


def ask(db: Session, question: str, session_id: str | None = None, user_id: int | None = None) -> dict:
    sess = db.get(AssistantSession, session_id) if session_id else None
    if not sess:
        sess = AssistantSession(id=uuid.uuid4().hex, user_id=user_id, context={}, messages=[])
        db.add(sess)
    parsed = parse(db, question, sess.context or {})
    try:
        result = execute(db, parsed)
    except Exception as ex:  # surface, never invent
        result = _text(f"I couldn't compute that from the available data ({type(ex).__name__}).")
    if llm.enabled() and result.get("data") is not None:
        better = llm.phrase(question, {"parsed": parsed, "data": result["data"]}, result["answer"])
        if better:
            result["answer"], result["phrased_by"] = better, "llm"
    sess.context = {"entities": parsed["entities"] or (sess.context or {}).get("entities", []),
                    "stat": parsed["stat"] or (sess.context or {}).get("stat"), "intent": parsed["intent"]}
    sess.messages = (sess.messages or []) + [{"role": "user", "text": question, "at": datetime.utcnow().isoformat()},
                                             {"role": "assistant", "text": result["answer"], "kind": result["kind"]}]
    db.commit()
    return {"session_id": sess.id, "parsed": parsed, **result}
