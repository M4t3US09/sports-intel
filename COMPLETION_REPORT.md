# Completion report — 2026-12-19

## Data currently loaded (real, from ESPN)

- **NBA (2026-27 season, from 2025-10-01 backfill):** 1,792 matches (1,737 final: 1,701 regular season, 85 playoffs, 6 play-in). Also 96,075 player box-score rows, 116 current injuries and 29,861 market observations (DraftKings open/latest lines).
- **Football (2026-27 season to date):** 1,159 final matches across all 9 competitions, with team match stats and lineups.
- **Validation:** 1 row was rejected by validation (an NBA line with ftm=36, above the all-time record). No values were imputed.
- **Example spot-check:** Austin Reaves 35 pts / 7 reb / 8 ast in 38 min (2026-12-19). This matches the published recap.

## Fully implemented

- **Data layer:**
  - Modular provider interface; the ESPN adapter has retries, an on-disk cache for immutable responses and concurrency limits.
  - A validation layer, and an idempotent upsert pipeline with ingestion-run tracking (records in, written, rejected, errors).
  - A competition registry that is extensible through JSON.
- **NBA player projections:**
  - Stats: points, rebounds, assists, 3PM, steals, blocks, turnovers, FGM, FTM, and the combos PRA, P+R, P+A, R+A and STL+BLK.
  - Each projection includes: mean, 80% interval, full distribution, a threshold table, and last 5/10/20/season hit rates.
  - Also: factor decomposition explaining why the projection is above or below average, projected minutes, usage rate, role, back-to-back and rest, opponent defence factor, teammate-absence adjustment, confidence, model version and data freshness.
- **Player profile:**
  - Last 5/10/15/20 and season windows; home/away splits; splits against strong, average and weak defences (terciles of the pre-game opponent factor).
  - Consistency (CV, p10, p90), trend slope, game log chart and recent games.
- **NBA team model:**
  - Win probability, expected margin and total with intervals, and total thresholds.
  - Ratings, factors, form, head-to-head and team context.
- **Football match model:**
  - Results: 1X2, BTTS, clean sheets, top scores and total goals.
  - Team and match-total distributions for corners, cards, shots, shots on target, fouls, offsides, saves, tackles and passes; possession.
  - Factor breakdowns, rest days, form, head-to-head, standings and team profiles.
- **Prediction store and evaluation:**
  - Live predictions are stored before events (8,011 currently pending). Automatic resolution runs after the event.
  - Walk-forward backtests (NBA: 35 days in 14-day steps; football: 70 days in 7-day steps).
  - The Accuracy Centre shows MAE, RMSE, bias, interval coverage, threshold Brier and log loss, multi-class Brier, log loss, RPS and calibration, broken down by competition and by horizon. Models and baselines are compared on identical rows, and results below 30 rows are flagged as insufficient evidence.
- **Market intelligence (informational only):**
  - Implied probabilities, plus de-vig by both the proportional and power methods, and overround.
  - Open→latest movement, model vs market difference, a movement board and a manual calculator labelled "user input".
  - A disclaimer appears everywhere market data is shown. Nothing produces picks.
- **Statistical explorer:**
  - Threshold screener (for example "25+ points in 7 of the last 10"), consistency ranking, rising/falling trends (Welch t-test), and home/away splits.
  - Football team trends (for and against).
  - Automatic discovery feed, labelled as descriptive and not predictive.
- **Comparison engine:** 2–4 NBA players, and 2–4 teams (with a defensive focus mode).
- **Natural-language assistant:**
  - A rule-based parser handles entities (fuzzy matching and surnames), stats, thresholds, "N of last M", direction and intent (screener, consistency, trend, compare, projection, match estimate, profile, discovery).
  - Follow-up context persists per session. It is available as a floating panel on every page and as a full page.
- **Optional Claude layer:**
  - Uses the official `anthropic` SDK with model `claude-opus-5-5`, structured JSON-schema intent parsing, and phrasing restricted to the computed facts.
  - The server-side refusal fallback (`fallbacks="default"`) is enabled, and refusal stop reasons are handled.
  - It activates only when `ANTHROPIC_API_KEY` is set.
- **Security and infrastructure:**
  - PBKDF2 password hashing, JWT auth with viewer/analyst/admin roles (the first user becomes admin), per-IP rate limiting and CORS allow-list.
  - Keys are backend-only, NaN/numpy-safe JSON, and Redis or in-memory caching.
  - SQLite by default, PostgreSQL through `DATABASE_URL`, with `docker-compose.yml` provided for Postgres and Redis.
- **Frontend:**
  - All 14 sections plus player, team and match detail pages, in a dark responsive design built with Recharts (distribution, game log, comparison, calibration and timeline charts).
  - Loading, error, empty and stale-data states.
  - Customisable dashboard (show/hide widgets), saved analyses, and settings with provider status, ingestion runs, model registry and job controls.

## Measured accuracy (walk-forward backtest, honest reading)

**NBA player stats (n = 4,834 player-games, MAE):**

| Stat | Model | Season-average baseline | Last-10 baseline |
|---|---|---|---|
| Points | 4.503 | 4.505 | 4.586 |
| Rebounds | 1.872 | 1.867 | 1.892 |
| Assists | 1.334 | 1.322 | 1.350 |
| 3PM | 0.903 | 0.892 | 0.915 |
| PRA | 5.853 | 5.846 | 5.940 |

- **The model does not beat a plain season average out of sample.** It beats the last-10 baseline everywhere, ties season average on points, and is marginally worse on rebounds, assists, 3PM and PRA.
- An earlier in-sample chronological hold-out showed a small edge, but the walk-forward test (refit on less history) does not confirm it.
- The 80% intervals over-cover (84–94%), so the distributions are somewhat too wide.

**NBA team:** home-win multi-class Brier 0.469 (≈0.234 binary), n = 226, which is close to uninformative. Totals MAE is 14.6 with 79% interval coverage, which is well calibrated.

**Football (n = 760 matches):**

| Target | Model | Base-rate baseline |
|---|---|---|
| 1X2 Brier | 0.605 | 0.647 |
| Goals MAE | 1.450 | 1.462 |
| Corners MAE | 2.699 | 2.726 |
| Cards MAE | 1.603 | 1.617 |
| Shots on target MAE | 2.633 | 2.708 |
| Shots MAE | 5.108 | 5.082 |
| BTTS Brier | 0.4995 | 0.5001 |

- The model clearly beats base rates on 1X2 and modestly on goals, corners, cards and shots on target. It is slightly worse on shots, and BTTS is a tie.
- No closing-market benchmark was possible for backtest matches: ESPN only exposes lines for current events.

**Live predictions:** none have resolved yet (all were created today). They will populate the Accuracy Centre after games finish and a sync runs.

## Partially implemented

- **Football player analysis** shows recorded per-appearance stats only. There are no football player projections: per-player minutes aren't published, and event data is sparse.
- **Teammate-absence adjustment** applies to live projections only (in backtests the injury report at the time is unknown).
- **Database migrations:** `create_all` builds the schema. Alembic was installed but no migration scripts were written.
- **Saved analyses** store a link and parameters, not a frozen snapshot of the numbers.
- **Customisable dashboard** is limited to showing and hiding widgets (no drag-and-drop layout).
- **"Similar defences"** is approximated by opponent-defence terciles, not a nearest-neighbour similarity model.

## API dependencies

- **ESPN public JSON** (no key, undocumented): the sole active source for stats, injuries and DraftKings lines.
- Its availability or format can change without notice, and its terms should be reviewed before commercial use.

## Features awaiting credentials

| Key | Unlocks |
|---|---|
| `ODDS_API_KEY` | Multi-bookmaker consensus and NBA player-prop markets (adapter written, untested). |
| `API_FOOTBALL_KEY` | Referee assignments (card models currently exclude referee effects), predicted lineups (adapter stub). |
| `BALLDONTLIE_API_KEY` | NBA backup source (adapter written, untested). |
| `ANTHROPIC_API_KEY` | Claude-assisted parsing/phrasing in the assistant. |

## Limitations

- **Missing stats:** no shot-level xG/xA from the provider. "Expected goals" in the UI are labelled as the model's Poisson scoring rates.
- **History depth:** NBA history covers the 2025-26 and 2026-27 seasons; football covers the current season only, so early-season team effects are noisy.
- **Lineups:** no live in-game data and no confirmed starting lineups before tip-off or kick-off.
- **Market history:** market history starts when ingestion began (open and latest snapshots), not as a full tick history.
- **Tooling:** a single-process background job runner; for multi-instance deployment, use an external queue.
- **Dev account:** the smoke test created a local admin account `admin@example.test` in the SQLite DB. Delete it or the DB before any shared use.

## Tests performed

- `pytest`: 22 passed. They cover:
  - Distributions, copula sums, the Dixon-Coles matrix, hit rates and de-vig maths.
  - American odds conversion, calculator input validation and box-score validation, plus stat parsing.
  - API smoke tests and checks that responses never expose keys.
  - Auth required for writes; live predictions stored strictly before kickoff.
  - A feature no-leakage test: perturbing a game's own stats leaves its features unchanged.
  - Assistant follow-up context.
- **API smoke test:** all 32 GET endpoints plus calculator, assistant, saved-analysis and job POSTs returned the expected status codes.
- **Frontend:** `next build` type-checks and builds all 17 routes. Checked in the browser:
  - Overview with live data.
  - The player projection page: distribution, factors and thresholds.
  - The Accuracy Centre.
  - A football match page.
- **Assistant:** 8 natural-language queries checked end to end, including a follow-up.

## Recommended next steps

1. **Improve NBA player accuracy:** add opponent-position defence, starting-lineup confirmation and minutes-distribution modelling; re-tune blend weights on the walk-forward folds rather than one hold-out; and recalibrate dispersion, since the intervals are too wide.
2. **Backfill football history** (prior 2–3 seasons) to stabilise team effects, then re-run the backtests.
3. **Add keys:** an odds key for player-prop and consensus benchmarks, and API-Football for referees.
4. **Infrastructure:** move to PostgreSQL + Redis, add Alembic migrations, and run the scheduler as a separate worker.
5. **Validate live predictions:** let them accumulate for several weeks and revisit the Accuracy Centre before trusting any model edge.
