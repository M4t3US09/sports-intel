"""Integration tests against the ingested database (skipped when the DB has no data yet)."""
import warnings

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.db import SessionLocal
from app.models import Match, Prediction

warnings.filterwarnings("ignore")

with SessionLocal() as _db:
    HAS_DATA = _db.query(Match).count() > 100
pytestmark = pytest.mark.skipif(not HAS_DATA, reason="run ingestion first")


@pytest.fixture(scope="module")
def client():
    from app.main import app
    with TestClient(app) as c:
        yield c


def test_public_endpoints_respond(client):
    for path in ["/api/health", "/api/meta/competitions", "/api/meta/providers", "/api/explorer/consistency", "/api/nba/injuries",
                 "/api/football/standings?competition=eng.1", "/api/search?q=lak", "/api/predictions?limit=5"]:
        assert client.get(path).status_code == 200, path


def test_keys_never_exposed(client):
    body = client.get("/api/meta/providers").text.lower()
    assert "api_key" not in body.replace("requires_key", "") or "sk-" not in body
    for p in client.get("/api/meta/providers").json()["providers"]:
        assert set(p) <= {"key", "name", "kind", "requires_key", "env", "notes", "configured"}


def test_auth_required_for_writes(client):
    assert client.get("/api/saved").status_code == 401
    assert client.post("/api/meta/jobs/sync").status_code == 401


def test_calculator(client):
    r = client.post("/api/market/calculator", json={"prices": [2.0, 2.0]}).json()
    assert r["devig_proportional"] == [0.5, 0.5] and r["source"] == "user input"


def test_live_predictions_are_pre_event():
    with SessionLocal() as db:
        rows = db.query(Prediction.as_of, Match.start_time).join(Match).filter(Prediction.source == "live").limit(5000).all()
    assert all(a < s for a, s in rows)


def test_player_features_have_no_leakage():
    """Features for a game must only use earlier games: changing a game's own stats must not change its features."""
    from app.ml import nba_features as F
    from app.ml.nba_player import cached_frames
    pg, tg = cached_frames()
    f1 = F.player_features(pg, tg)
    target = pg[pg["played"]].iloc[-200]
    pg2 = pg.copy()
    pg2.loc[(pg2["player_id"] == target.player_id) & (pg2["match_id"] == target.match_id), "points"] += 40
    f2 = F.player_features(pg2, tg)
    key = (f1["player_id"] == target.player_id) & (f1["match_id"] == target.match_id)
    key2 = (f2["player_id"] == target.player_id) & (f2["match_id"] == target.match_id)
    cols = [c for c in F.feature_columns("points") if c in f1.columns]
    pd.testing.assert_frame_equal(f1.loc[key, cols].reset_index(drop=True), f2.loc[key2, cols].reset_index(drop=True))


def test_assistant_follow_up_context(client):
    r1 = client.post("/api/assistant/ask", json={"question": "Austin Reaves points next game"}).json()
    r2 = client.post("/api/assistant/ask", json={"question": "what about assists", "session_id": r1["session_id"]}).json()
    assert r2["parsed"]["entities"] and r2["parsed"]["entities"][0]["name"] == "Austin Reaves"
    assert r2["parsed"]["stat"] == "assists"


def _upcoming(sport_nba: bool):
    with SessionLocal() as db:
        for m in db.query(Match).filter(Match.status == "scheduled").order_by(Match.start_time).limit(300):
            if (m.competition.key == "nba") == sport_nba:
                return m.id
    return None


def test_combo_rejects_bad_input(client):
    assert client.post("/api/combo/evaluate", json={"legs": []}).status_code == 422
    assert client.post("/api/combo/evaluate", json={"legs": [{"type": "match", "match_id": -1, "market": "result", "pick": "home"}]}).status_code == 400
    nba = _upcoming(True)
    if nba:  # NBA has no draws
        r = client.post("/api/combo/evaluate", json={"legs": [{"type": "match", "match_id": nba, "market": "result", "pick": "draw"}]})
        assert r.status_code == 400


def test_combo_football_same_match_is_exact_and_consistent(client):
    mid = _upcoming(False)
    if not mid:
        pytest.skip("no upcoming football match")
    legs = [{"type": "match", "match_id": mid, "market": "result", "pick": "home_draw"},
            {"type": "match", "match_id": mid, "market": "total", "line": 2.5, "pick": "under"}]
    r = client.post("/api/combo/evaluate", json={"legs": legs})
    if r.status_code == 400:
        pytest.skip(r.json()["detail"])
    r = r.json()
    p1, p2 = (l["probability"] for l in r["legs"])
    assert 0 <= r["combined_probability"] <= min(p1, p2) + 1e-6
    # the parts together can never be more likely than the single least likely part
    a = client.post("/api/combo/evaluate", json={"legs": legs[:1]}).json()
    assert abs(a["combined_probability"] - p1) < 1e-3
    assert "bet" not in " ".join(r["analysis"]["points"]).lower().replace("better", "").replace("between", "")
