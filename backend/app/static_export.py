"""Static export for the serverless (GitHub Pages) version of the platform.

Pre-computes every API response the website needs and writes each one as an encrypted file, so the site can run
without a backend. Each request path is normalised (query keys sorted, empty values dropped) and hashed to a file
name: data/<sha1(path)[:20]>.bin. File format: 12-byte IV + AES-256-GCM(gzip(json)). The key is derived in the
browser from the access code with PBKDF2-SHA256 (salt and iterations in data/meta.json).

Incremental: plaintext snapshots are kept in --state (persisted between scheduled runs). Only entities whose data
changed are recomputed; everything is re-encrypted every run, so changing the access code just works.

    python -m app.static_export --state ../export-state --out ../frontend/public/data
"""
from __future__ import annotations

import argparse
import base64
import gzip
import hashlib
import json
import logging
import os
import secrets
import shutil
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qsl

os.environ["SCHEDULER_ENABLED"] = "false"
os.environ.setdefault("RATE_LIMIT_PER_MINUTE", "100000000")

log = logging.getLogger("static_export")
ITERATIONS = 200_000
FOOTBALL_COMPS = ["por.1", "eng.1", "esp.1", "ger.1", "ita.1", "fra.1", "uefa.champions", "uefa.europa", "uefa.europa.conf"]
NBA_EXPLORER_STATS = ["points", "rebounds", "assists", "threes_made", "steals", "blocks", "turnovers", "pra", "pr", "pa", "ra", "minutes"]
FB_TREND_STATS = ["corners", "goals", "shots", "shots_on_target", "cards", "fouls", "offsides", "saves", "tackles", "possession"]
PRED_TARGETS = ["", "home_win", "total_points", "points", "rebounds", "assists", "threes_made", "pra", "result_1x2", "total_goals",
                "total_corners", "total_cards", "total_shots", "btts"]
HISTORY_TARGETS = {"nba": ["points", "rebounds", "assists", "threes_made", "pra", "total_points", "home_win"],
                   "football": ["total_goals", "total_corners", "total_cards", "total_shots", "result_1x2", "btts"]}
GAMELOG_STATS = ["points", "rebounds", "assists", "threes_made", "steals", "blocks", "turnovers", "fgm", "ftm", "minutes"]


def norm(path: str) -> str:
    """Must match normPath() in frontend/src/lib/static-api.ts."""
    base, _, qs = path.partition("?")
    pairs = sorted((k, v) for k, v in parse_qsl(qs, keep_blank_values=True) if v != "")
    return base + ("?" + "&".join(f"{k}={v}" for k, v in pairs) if pairs else "")


def key_of(path: str) -> str:
    return hashlib.sha1(norm(path).encode()).hexdigest()[:20]


class Store:
    def __init__(self, state: Path):
        self.state = state
        self.plain = state / "plain"
        self.plain.mkdir(parents=True, exist_ok=True)
        self.meta_file = state / "state.json"
        self.meta = json.loads(self.meta_file.read_text()) if self.meta_file.exists() else {}
        self.meta.setdefault("salt", base64.b64encode(secrets.token_bytes(16)).decode())
        self.meta.setdefault("sig", {})
        self.written = 0

    def put(self, path: str, data) -> None:
        from .cache import jsonable
        raw = json.dumps(jsonable(data), separators=(",", ":"), default=str).encode()
        (self.plain / f"{key_of(path)}.json.gz").write_bytes(gzip.compress(raw, 6))
        self.written += 1

    def fresh(self, path: str, sig: str) -> bool:
        return self.meta["sig"].get(norm(path)) == sig and (self.plain / f"{key_of(path)}.json.gz").exists()

    def mark(self, path: str, sig: str) -> None:
        self.meta["sig"][norm(path)] = sig

    def save(self) -> None:
        self.meta_file.write_text(json.dumps(self.meta))


def _get(client, path: str):
    r = client.get("/api" + path)
    if r.status_code != 200:
        try:
            detail = r.json().get("detail")
        except Exception:
            detail = None
        return {"__error": detail if isinstance(detail, str) else f"HTTP {r.status_code}", "__status": r.status_code}
    return r.json()


def export(state: Path, out: Path, code: str) -> dict:
    from fastapi.testclient import TestClient
    from sqlalchemy import func, select

    from .db import session_scope
    from .main import app
    from .analytics.frames import nba_player_games
    from .models import Competition, Match, Player, PlayerGameStat, Sport, Team
    from .services.match_projection import match_dict
    from .services.nba_projection import next_match_for_team, project_players

    t0 = time.time()
    st = Store(state)
    client = TestClient(app)  # not a context manager: no startup hooks (no scheduler, no warm-up thread)
    run = datetime.utcnow().isoformat()

    # ---------------------------------------------------------------- fixed / list endpoints (always refreshed)
    paths = ["/overview", "/nba/injuries", "/explorer/discover", "/meta/providers", "/meta/ingestion?limit=30", "/meta/models",
             "/teams?sport=nba", "/market/movement?sport=nba", "/market/movement?sport=football"]
    paths += [f"/teams?sport=football&competition={c}" for c in FOOTBALL_COMPS]
    paths += [f"/football/standings?competition={c}" for c in FOOTBALL_COMPS]
    for s in NBA_EXPLORER_STATS:
        paths += [f"/explorer/consistency?stat={s}", f"/explorer/home-away?stat={s}",
                  f"/explorer/trends?stat={s}&direction=up", f"/explorer/trends?stat={s}&direction=down"]
    for s in FB_TREND_STATS:
        for side in ("for", "against"):
            paths += [f"/explorer/team-trends?sport=football&stat={s}&side={side}"]
            paths += [f"/explorer/team-trends?sport=football&stat={s}&side={side}&competition={c}" for c in FOOTBALL_COMPS]
    for status in ("scheduled", "final"):
        paths += [f"/matches?status={status}&limit=150", f"/matches?status={status}&limit=150&sport=nba",
                  f"/matches?status={status}&limit=150&sport=football"]
        paths += [f"/matches?status={status}&limit=150&sport=football&competition={c}" for c in FOOTBALL_COMPS]
    paths += ["/matches?status=scheduled&limit=200&sport=nba", "/matches?status=scheduled&limit=200&sport=football"]
    for sport in ("nba", "football"):
        paths += [f"/predictions?source=live&status=pending&sport={sport}&target={t}&limit=400" for t in PRED_TARGETS]
        for source in ("live", "backtest"):
            paths += [f"/predictions?source={source}&status=resolved&sport={sport}&target={t}&limit=500" for t in HISTORY_TARGETS[sport]]
    for source in ("backtest", "live"):
        for sport in ("nba", "football"):
            p = f"/accuracy/summary?source={source}&sport={sport}"
            summary = _get(client, p)
            st.put(p, summary)
            for g in (summary.get("groups") or summary.get("targets") or []) if isinstance(summary, dict) else []:
                tgt = g.get("target") if isinstance(g, dict) else None
                if tgt:
                    paths.append(f"/accuracy/timeline?target={tgt}&source={source}")
    for p in dict.fromkeys(paths):
        st.put(p, _get(client, p))
    log.info("lists: %d files (%.0fs)", len(paths), time.time() - t0)

    with session_scope() as db:
        sports = {s.id: s.key for s in db.query(Sport).all()}
        teams = db.query(Team).all()
        abbr = {t.id: t.abbreviation or t.short_name or t.name for t in teams}
        players = db.execute(select(Player.id, Player.name, Player.sport_id, Player.position, Player.team_id, Player.headshot)).all()

        # ------------------------------------------------------------ search index + datasets for in-browser features
        st.put("/__index", {
            "players": [[p.id, p.name, sports[p.sport_id], p.position, p.team_id, p.headshot] for p in players],
            "teams": [[t.id, t.name, t.short_name, t.abbreviation, sports[t.sport_id], t.logo, t.color] for t in teams],
        })
        pg = nba_player_games(db)
        pg = pg[pg["played"]]
        # season ids are not chronological: order them by their latest game date
        seasons = [int(s) for s in pg.groupby("season_id")["date"].max().sort_values().index[-2:]]
        g = pg[pg["season_id"].isin(seasons)].sort_values(["date", "match_id"])
        tg = {}
        for m in db.scalars(select(Match).join(Competition).where(Competition.key == "nba", Match.status == "final")):
            if m.home_score is not None and m.away_score is not None:
                tg[m.id] = (m.home_team_id, m.home_score - m.away_score, m.home_score + m.away_score)
        cols = {"player_id": g["player_id"].astype(int).tolist(), "match_id": g["match_id"].astype(int).tolist(),
                "team_id": g["team_id"].astype(int).tolist(), "is_home": g["is_home"].astype(bool).astype(int).tolist(),
                "season": g["season_id"].astype(int).tolist(), "date": g["date"].dt.strftime("%Y-%m-%d").tolist()}
        for s in GAMELOG_STATS:
            cols[s] = [None if v != v else round(float(v), 1) for v in g[s].tolist()]
        margin, total = [], []
        for mid, tid in zip(cols["match_id"], cols["team_id"]):
            x = tg.get(mid)
            margin.append(None if x is None else (x[1] if x[0] == tid else -x[1]))
            total.append(None if x is None else x[2])
        cols["margin"], cols["total"] = margin, total
        home = [v for v in tg.values()]
        st.put("/__gamelog", {"columns": cols, "current_season": int(seasons[-1]) if seasons else None,
                              "team_abbr": abbr, "names": {p.id: p.name for p in players if sports[p.sport_id] == "nba"},
                              "league_home_margin_total": [[h[1], h[2]] for h in home[-3000:]]})

        # ------------------------------------------------------------ teams (cheap: always)
        for t in teams:
            st.put(f"/teams/{t.id}", _get(client, f"/teams/{t.id}"))

        # ------------------------------------------------------------ matches (finals once; upcoming/live every run)
        n_match = 0
        for m in db.scalars(select(Match)):
            p = f"/matches/{m.id}"
            sig = (f"{m.status}|{m.home_score}|{m.away_score}|{m.detail_fetched_at}" if m.status in ("final", "postponed", "canceled")
                   else run)
            if st.fresh(p, sig):
                continue
            st.put(p, _get(client, p))
            st.mark(p, sig)
            n_match += 1
        log.info("matches recomputed: %d (%.0fs)", n_match, time.time() - t0)

        # ------------------------------------------------------------ player profiles (when they played again)
        gsig = dict((pid, f"{n}|{mx}") for pid, n, mx in db.execute(
            select(PlayerGameStat.player_id, func.count(), func.max(PlayerGameStat.match_id)).group_by(PlayerGameStat.player_id)).all())
        n_prof = 0
        for p in players:
            path = f"/players/{p.id}"
            sig = gsig.get(p.id, "0") + f"|{p.team_id}"
            if st.fresh(path, sig):
                continue
            st.put(path, _get(client, path))
            st.mark(path, sig)
            n_prof += 1
        log.info("player profiles recomputed: %d (%.0fs)", n_prof, time.time() - t0)

        # ------------------------------------------------------------ NBA projections, batched per game
        nba_players = [p for p in players if sports[p.sport_id] == "nba"]
        next_by_team: dict[int, Match | None] = {}
        for p in nba_players:
            if p.team_id and p.team_id not in next_by_team:
                next_by_team[p.team_id] = next_match_for_team(db, p.team_id)
        by_match: dict[int, list[int]] = {}
        for p in nba_players:
            m = next_by_team.get(p.team_id) if p.team_id else None
            if m:
                by_match.setdefault(m.id, []).append(p.id)
        proj: dict[int, dict] = {}
        for mid, ids in by_match.items():
            m = db.get(Match, mid)
            try:
                proj.update(project_players(db, m, player_ids=ids, min_minutes=0))
            except Exception as e:  # one failing game must not stop the export
                log.warning("projection failed for match %s: %s", mid, e)
        for p in nba_players:
            m = next_by_team.get(p.team_id) if p.team_id else None
            path = f"/players/{p.id}/projection"
            if not p.team_id:
                st.put(path, {"__error": "player not found", "__status": 404})
            elif not m:
                st.put(path, {"match": None, "projection": None, "message": "No scheduled NBA game in the ingested schedule."})
            else:
                pr = proj.get(p.id)
                st.put(path, {"match": match_dict(m), "projection": pr,
                              "message": None if pr else "Not projected: listed out or insufficient recent minutes."})
        log.info("projections: %d players in %d games (%.0fs)", len(proj), len(by_match), time.time() - t0)

        freshness = db.scalar(select(func.max(Match.fetched_at)))

    st.put("/__meta", {"generated_at": run + "Z", "data_freshness": freshness.isoformat() + "Z" if freshness else None,
                       "refresh": "Updated automatically by a scheduled GitHub Actions job."})
    st.save()

    # ---------------------------------------------------------------- encrypt everything into the site folder
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

    salt = base64.b64decode(st.meta["salt"])
    key = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=ITERATIONS).derive(code.encode())
    aes = AESGCM(key)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    n = 0
    for f in st.plain.glob("*.json.gz"):
        iv = secrets.token_bytes(12)
        (out / f"{f.name[:-8]}.bin").write_bytes(iv + aes.encrypt(iv, f.read_bytes(), None))
        n += 1
    iv = secrets.token_bytes(12)
    (out / "meta.json").write_text(json.dumps({
        "v": 1, "salt": st.meta["salt"], "iterations": ITERATIONS, "generated_at": run + "Z",
        "check": base64.b64encode(iv + aes.encrypt(iv, b"sports-intel-ok", None)).decode(),
    }))
    log.info("encrypted %d files into %s (%.0fs total)", n, out, time.time() - t0)
    return {"files": n, "recomputed": st.written, "seconds": round(time.time() - t0)}


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for noisy in ("httpx", "httpx2", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    a = ap.parse_args()
    code = os.environ.get("ACCESS_CODE", "")
    if not (len(code) == 6 and code.isdigit()):
        raise SystemExit("Set ACCESS_CODE to the 6-digit access code (GitHub: repository secret ACCESS_CODE).")
    print(json.dumps(export(a.state, a.out, code)))


if __name__ == "__main__":
    main()
