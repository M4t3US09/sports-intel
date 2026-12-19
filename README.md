# AI Sports Intelligence Platform

NBA and European football analytics: data ingestion, statistical and ML projections with uncertainty, pre-event prediction storage, accuracy tracking against baselines, market-price comparison (informational only), and a data-grounded natural-language assistant.

Covers the NBA (regular season, play-in, playoffs) and Liga Portugal Betclic, Premier League, La Liga, Bundesliga, Serie A, Ligue 1, UEFA Champions League, Europa League and Conference League. New competitions can be added in `backend/competitions.json` without code changes.

> Statistical research only. Every estimate is a probability with an uncertainty range, never a certainty. The platform does not produce betting picks, stakes or wagering instructions.

## Quick start (Windows / PowerShell)

Needs Python 3.12+ and Node 20+.

```powershell
cd backend; python -m pip install -r requirements.txt; Copy-Item .env.example .env
```

```powershell
python -m app.ingestion.jobs sync --start 2026-10-01
```

```powershell
python -m app.ingestion.jobs backtest
```

```powershell
python -m app.ingestion.jobs predict
```

```powershell
python -m uvicorn app.main:app --port 8000
```

In a second terminal:

```powershell
cd frontend; npm install; npm run build; npm start
```

Open http://localhost:3000. The first account you create (Settings → Account) becomes admin and can trigger sync, predict, resolve, backtest and train jobs from the UI. Set `SCHEDULER_ENABLED=true` to refresh automatically (sync → resolve finished predictions → store new predictions).

Tests: `cd backend; python -m pytest -q tests`

## Combination Builder

`/combo` (API: `POST /api/combo/evaluate`) gives the model probability that several outcomes all happen (NBA player stat lines, match results incl. double chance, totals, both teams to score). Outcomes in different games are multiplied; football outcomes in the same match are computed exactly from the Dixon-Coles score matrix; NBA outcomes in the same game are simulated with a Gaussian copula whose correlations are estimated from shared historical games (shrunk toward 0). The statistical evaluation reports the weakest part, the player's real hit record, model-vs-history disagreements, statistically stronger alternatives and the market view when available. A Claude-written review is added only when `ANTHROPIC_API_KEY` is set. It describes probabilities only: no stakes or bet recommendations.

## Private access and public link

- The website asks for a 6-digit access code before anything loads (pages and API). The code and its signing secret live in `frontend/.env.local` (`ACCESS_CODE`, `ACCESS_SECRET`); change the code there and restart the website to change it (this signs everyone out). Wrong codes are rate-limited (5 per visitor / 30 overall per 15 minutes).
- `start.cmd` (and the Windows Startup entry from `install-autostart.ps1`) also opens a Cloudflare quick tunnel if `cloudflared` is installed. The public address changes every time the tunnel starts; the current one is written to `site-link.txt`.
- The site is only reachable while this computer is on and the "Sports API", "Sports Web" and "Sports Tunnel" windows are open. For a permanent address, use a named Cloudflare tunnel with your own domain.

## iPhone / PC-free version (GitHub Pages)

The same frontend also builds as a static site (`NEXT_PUBLIC_STATIC=1`), which needs no server:
- `.github/workflows/update.yml` runs the ingestion, prediction and training jobs on GitHub Actions about every hour.
- `backend/app/static_export.py` then writes every API response the site needs to `frontend/public/data`, encrypted with a key derived from the `ACCESS_CODE` repository secret.
- The browser decrypts these files after you enter the code (`frontend/src/lib/static-api.ts`). Free-input features run client-side:
  - the combination builder (`combo-engine.ts`, same maths as `services/combo.py`);
  - search;
  - the screener;
  - the odds calculator;
  - the assistant (`assistant-engine.ts`).
- In this build, detail pages use `/players/view?id=…` instead of `/players/[id]`.

Setup steps for the owner: [PHONE-SETUP.md](PHONE-SETUP.md).

## Architecture

```
frontend/ (Next.js 16, TypeScript, Tailwind 4, Recharts)
   │  browser calls /api/* on its own origin only; Next rewrites to the backend
   ▼
backend/app/ (FastAPI)
   api/routes.py        REST endpoints (auth, overview, matches, players, teams, explorer, market, assistant, predictions, accuracy, saved, settings)
   providers/           modular adapters: espn (active), balldontlie / api_football / odds_api (keyed, optional)
   ingestion/           pipeline (validate → upsert), jobs CLI + background runner + scheduler
   analytics/           data frames, descriptive insights, discovery, comparisons
   ml/                  NBA player ensemble, NBA team ratings, football Poisson GLMs, distributions, backtests, evaluation
   services/            projections, predictions store/resolve, market maths, assistant (+ optional Claude layer)
   models.py            SQLAlchemy schema (SQLite default, PostgreSQL via DATABASE_URL)
   cache.py / security.py   Redis-or-memory cache, rate limiting, PBKDF2 passwords, JWT roles (viewer/analyst/admin)
```

- **Secrets**: provider keys live only in `backend/.env`, read by pydantic-settings. The frontend contains no keys; `/api/meta/providers` reports only whether each key is set.
- **Data integrity**: every ingested row passes range validation (e.g. NBA box-score bounds, football stat bounds); rejected rows are counted per ingestion run. Missing data is shown as missing, never filled with invented values.
- **Predictions** are stored with as-of time, model version, data freshness and inputs before the event (`source=live`); walk-forward backtests are stored separately (`source=backtest`). Outcomes are attached automatically after games are final.

## Models (summary)

| Domain | Method | Outputs |
|---|---|---|
| NBA player stats | Structural model (EWMA + empirical-Bayes shrunk per-minute rates × projected minutes × opponent defence factor × pace × home/back-to-back effects learned from data) blended with XGBoost (Poisson objective); blend weights chosen on a chronological hold-out | Mean, negative-binomial distribution with player-specific dispersion, 80% interval, threshold probabilities, empirical hit rates, factor decomposition, confidence |
| NBA combos (PRA, P+R, P+A, R+A, STL+BLK) | Gaussian-copula Monte Carlo using league residual correlations | Same as above |
| NBA teams | Time-decayed ridge offence/defence ratings + home advantage; normal margin/total with residual correlation | Win probability, margin, total, total-points thresholds |
| Football match stats | Poisson GLMs per stat (goals, corners, cards, shots, shots on target, fouls, offsides, saves, tackles, passes) with team attack/defence effects, competition baselines, rest flags, time decay; L2 strength tuned on a chronological hold-out; overdispersion → negative binomial; Dixon-Coles score matrix for goals; Monte Carlo totals; ridge for possession | 1X2, BTTS, clean sheets, top scores, team and match-total distributions and thresholds |
| Evaluation | Walk-forward backtests, baselines (season average, last 10, league base rates), market closing-price benchmark where available | MAE, RMSE, bias, interval coverage, threshold Brier/log loss, multi-class Brier, log loss, RPS, calibration, by competition and horizon |

See [COMPLETION_REPORT.md](COMPLETION_REPORT.md) for measured accuracy and limitations, and [docs/PLAN.md](docs/PLAN.md) for the provider evaluation.

## Data sources

| Source | Key | Used for |
|---|---|---|
| ESPN public JSON (site.api.espn.com) | none | Fixtures, results, box scores, football team/player match stats, lineups, NBA injuries, DraftKings game lines (open/latest) |
| BALLDONTLIE | `BALLDONTLIE_API_KEY` | Optional NBA backup adapter (implemented, untested without key) |
| API-Football | `API_FOOTBALL_KEY` | Placeholder adapter: would add referees and predicted lineups |
| The Odds API | `ODDS_API_KEY` | Optional multi-bookmaker lines and NBA player props (implemented, untested without key) |
| Anthropic Claude | `ANTHROPIC_API_KEY` | Optional assistant parsing/phrasing from computed facts (`claude-opus-5-5`, server-side refusal fallback enabled) |

The ESPN endpoint is undocumented and suitable for research and development; review its terms before commercial use.
