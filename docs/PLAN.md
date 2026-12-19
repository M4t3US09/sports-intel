# Implementation plan — AI Sports Intelligence Platform

Date: 2026-12-19. The working folder started empty, so there was no existing project to preserve.

## Environment findings

| Item | State | Decision |
|---|---|---|
| Python | 3.15.2 with numpy | Backend language |
| Node.js | missing → installed via winget (user approved) | Next.js frontend |
| PostgreSQL | not installed | SQLAlchemy models are PostgreSQL-ready; local dev uses SQLite through the same ORM. Set `DATABASE_URL=postgresql+psycopg://…` to switch. |
| Redis | not installed | Cache layer uses Redis when `REDIS_URL` is set, otherwise an in-process TTL cache |
| Docker | not installed | `docker-compose.yml` provided for Postgres + Redis, not exercised locally |

## Data source evaluation (verified by live requests on 2026-12-19)

| Provider | Key needed | Verified coverage | Used for |
|---|---|---|---|
| ESPN public site JSON (`site.api.espn.com`) | No | NBA scoreboard, box scores (all player lines), team box, injuries feed, DraftKings open/close moneyline + total + spread; football scoreboards, team match stats (corners, cards, shots, SoT, fouls, offsides, possession, passes, saves, tackles), lineups with per-player stats, 1X2 and total-goals odds, for all 9 required competitions | **Primary provider (implemented)** |
| BALLDONTLIE | Yes (free tier) | NBA players, games, box scores | Adapter implemented, inactive until `BALLDONTLIE_API_KEY` is set |
| The Odds API | Yes | Bookmaker odds incl. NBA player props | Adapter implemented, inactive until `ODDS_API_KEY` is set |
| API-SPORTS (API-Football) | Yes | Football fixtures, stats, referees | Adapter interface + config, inactive until `API_FOOTBALL_KEY` is set |
| Sportradar / SportsDataIO / Sportmonks | Commercial contracts | Full coverage incl. xG (Sportmonks/Opta) | Documented only |

Not available from the free provider: shot-based xG/xA, referee assignments for football, NBA player-prop markets, play-by-play-derived usage rate. Every one of these is labelled in the UI as unavailable rather than estimated.

ESPN's JSON is an undocumented public endpoint, not a licensed API. That is fine for research and development; production use needs a licensed provider (see `docs/DATA_SOURCES.md`).

## Phases

1. **Foundation**: FastAPI app, config, SQLAlchemy models, Alembic migration, auth (PBKDF2 + JWT, roles), rate limiting, logging, cache, Next.js shell + design system + navigation.
2. **Real data**: provider interface, ESPN adapter, month-by-month ingestion, validation, dedupe, raw-response cache, freshness tracking, background scheduler.
3. **Analytics**: rolling windows, splits, threshold hit rates, consistency, trends, opponent adjustment, comparison, discovery with significance tests.
4. **Prediction engine**: NBA player model (EWMA + empirical-Bayes rates × minutes × opponent × pace × home, XGBoost residual model, inverse-MAE ensemble, negative binomial distributions, Gaussian-copula Monte Carlo for combos); NBA team model (ridge ratings → normal margin/total); football Poisson GLM ratings with time decay + Dixon-Coles correction for goals, NB GLMs + Monte Carlo for corners/cards/shots/fouls/etc.
5. **Market**: odds normalisation, implied and de-vigged probabilities (proportional + power), open vs close movement, market vs model.
6. **Assistant**: rule-based NL parser over DB entities (optional Claude for parsing and phrasing when `ANTHROPIC_API_KEY` is set), follow-up context, data-grounded explanations.
7. **Quality**: walk-forward backtests stored as predictions, live predictions stored pre-event and resolved later, metrics vs baselines, pytest suite, docs, completion report.
