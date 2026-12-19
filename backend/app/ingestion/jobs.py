"""Background jobs and CLI.

  python -m app.ingestion.jobs sync [--comp nba eng.1 ...] [--start 2026-10-01]
  python -m app.ingestion.jobs predict          # generate + store live predictions for upcoming matches
  python -m app.ingestion.jobs resolve          # attach outcomes to stored predictions
  python -m app.ingestion.jobs backtest [--sport nba|football] [--days 35]
  python -m app.ingestion.jobs train            # retrain ML components and register model versions
"""
from __future__ import annotations

import argparse
import json
import logging
import threading
import time
from datetime import date

from ..config import get_settings
from ..db import init_db

log = logging.getLogger(__name__)
_lock = threading.Lock()
_state: dict = {"running": None, "last": None, "last_finished": None}


def job_state() -> dict:
    return dict(_state)


def full_cycle(keys: list[str] | None = None) -> dict:
    """sync data -> resolve finished predictions -> store new live predictions."""
    from ..services import predictions
    from .pipeline import ingest_all
    out = {"ingest": ingest_all(keys)}
    out["resolved"] = predictions.resolve_all()
    out["predicted"] = predictions.predict_upcoming()
    return out


def run_in_background(name: str, fn, *args, **kwargs) -> bool:
    if not _lock.acquire(blocking=False):
        return False

    def target():
        _state["running"] = name
        try:
            _state["last"] = {"job": name, "result": fn(*args, **kwargs)}
        except Exception as e:
            log.exception("job %s failed", name)
            _state["last"] = {"job": name, "error": str(e)}
        finally:
            _state["running"] = None
            _state["last_finished"] = time.time()
            _lock.release()

    threading.Thread(target=target, daemon=True, name=f"job-{name}").start()
    return True


def start_scheduler() -> None:
    s = get_settings()
    if not s.scheduler_enabled:
        return

    def loop():
        while True:
            run_in_background("scheduled_cycle", full_cycle)
            time.sleep(s.scheduler_interval_minutes * 60)

    threading.Thread(target=loop, daemon=True, name="scheduler").start()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["sync", "predict", "resolve", "backtest", "train", "cycle"])
    ap.add_argument("--comp", nargs="*")
    ap.add_argument("--start")
    ap.add_argument("--sport", default=None)
    ap.add_argument("--days", type=int, default=35)
    a = ap.parse_args()
    init_db()
    from ..services import predictions
    if a.cmd == "sync":
        from .pipeline import ingest_all
        res = ingest_all(a.comp, start=date.fromisoformat(a.start) if a.start else None)
    elif a.cmd == "predict":
        res = predictions.predict_upcoming()
    elif a.cmd == "resolve":
        res = predictions.resolve_all()
    elif a.cmd == "backtest":
        from ..ml import backtest
        res = {}
        if a.sport in (None, "nba"):
            res["nba"] = backtest.backtest_nba(days=a.days)
        if a.sport in (None, "football"):
            res["football"] = backtest.backtest_football(days=a.days * 2)
    elif a.cmd == "train":
        from ..ml import nba_player
        res = nba_player.train_and_register()
    else:
        res = full_cycle(a.comp)
    print(json.dumps(res, indent=1, default=str))


if __name__ == "__main__":
    main()
