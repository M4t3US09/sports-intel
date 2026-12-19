"""FastAPI entrypoint:  uvicorn app.main:app --port 8000   (run from backend/)."""
from __future__ import annotations

import json
import logging
import math
import threading
import time
import warnings
from datetime import date, datetime

import numpy as np
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .api.routes import api
from .cache import incr, jsonable
from .config import get_settings
from .db import init_db
from .ingestion.jobs import start_scheduler

warnings.filterwarnings("ignore", category=RuntimeWarning)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("app")


_clean = jsonable


class SafeJSON(JSONResponse):
    def render(self, content) -> bytes:
        return json.dumps(_clean(content), ensure_ascii=False, separators=(",", ":"), default=str).encode()


s = get_settings()
app = FastAPI(title=s.app_name, version="1.0.0", default_response_class=SafeJSON)
app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in s.cors_origins.split(",")], allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def rate_limit(request: Request, call_next):
    if request.url.path.startswith("/api/"):
        ip = request.client.host if request.client else "anon"
        if ip in ("127.0.0.1", "::1"):  # requests proxied by the website: rate-limit per real visitor
            ip = request.headers.get("cf-connecting-ip") or (request.headers.get("x-forwarded-for") or ip).split(",")[0].strip()
        n = incr(f"rl:{ip}:{int(time.time() // 60)}", 70)
        if n > s.rate_limit_per_minute:
            return SafeJSON({"detail": "rate limit exceeded"}, status_code=429)
    return await call_next(request)


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    log.exception("unhandled error on %s", request.url.path)
    return SafeJSON({"detail": "internal error", "type": type(exc).__name__}, status_code=500)


app.include_router(api)


@app.on_event("startup")
def startup():
    init_db()
    from .db import session_scope
    from .ingestion.pipeline import ensure_reference_data
    with session_scope() as db:
        ensure_reference_data(db)

    def warm():  # load models in background so first requests are fast
        try:
            from .ml.nba_player import get_model
            from .services.model_store import football_model, nba_team_model
            get_model(), nba_team_model(), football_model()
            log.info("models warm")
        except Exception:
            log.exception("model warm-up failed (endpoints will train on demand)")
    threading.Thread(target=warm, daemon=True).start()
    start_scheduler()
