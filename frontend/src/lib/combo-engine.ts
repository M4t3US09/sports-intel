// In-browser port of backend/app/services/combo.py (static build). Same legs, same maths, same evaluation text.
// Probabilities only: no stakes, picks or recommendations to bet.
import type { Any } from "./api";
import { ApiError, load, statValue } from "./static-api";

const SIMS = 40000, SHRINK = 30, MIN_SHARED = 10;
const DISCLAIMER = "Model estimates for statistical research. Not betting advice: the platform does not suggest stakes or recommend placing bets.";
const LABELS: Record<string, string> = { points: "Points", rebounds: "Rebounds", assists: "Assists", threes_made: "3-pointers made", steals: "Steals",
  blocks: "Blocks", turnovers: "Turnovers", fgm: "Field goals made", ftm: "Free throws made", pra: "Pts+Reb+Ast", pr: "Pts+Reb", pa: "Pts+Ast",
  ra: "Reb+Ast", stocks: "Steals+Blocks", minutes: "Minutes" };
const RESULT_LABEL: Record<string, string> = { home: "{h} win", away: "{a} win", draw: "Draw", home_draw: "{h} win or draw",
  draw_away: "{a} win or draw", home_away: "{h} or {a} win (no draw)" };

// ------------------------------------------------------------------ maths
function erf(x: number) { // Abramowitz-Stegun 7.1.26 refined (max err ~1.2e-7 via erfc series)
  const t = 1 / (1 + 0.5 * Math.abs(x));
  const y = 1 - t * Math.exp(-x * x - 1.26551223 + t * (1.00002368 + t * (0.37409196 + t * (0.09678418 + t * (-0.18628806 +
    t * (0.27886807 + t * (-1.13520398 + t * (1.48851587 + t * (-0.82215223 + t * 0.17087277)))))))));
  return x >= 0 ? y : -y;
}
const ncdf = (x: number, mu = 0, sd = 1) => 0.5 * (1 + erf((x - mu) / (sd * Math.SQRT2)));
const nsf = (x: number, mu: number, sd: number) => 1 - ncdf(x, mu, sd);
function nppf(p: number): number { // Acklam
  if (p <= 0) return -Infinity; if (p >= 1) return Infinity;
  const a = [-39.69683028665376, 220.9460984245205, -275.9285104469687, 138.357751867269, -30.66479806614716, 2.506628277459239];
  const b = [-54.47609879822406, 161.5858368580409, -155.6989798598866, 66.80131188771972, -13.28068155288572];
  const c = [-0.007784894002430293, -0.3223964580411365, -2.400758277161838, -2.549732539343734, 4.374664141464968, 2.938163982698783];
  const d = [0.007784695709041462, 0.3224671290700398, 2.445134137142996, 3.754408661907416];
  const pl = 0.02425;
  if (p < pl) { const q = Math.sqrt(-2 * Math.log(p)); return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1); }
  if (p > 1 - pl) { const q = Math.sqrt(-2 * Math.log(1 - p)); return -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1); }
  const q = p - 0.5, r = q * q;
  return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1);
}
function poissonPmf(k: number, lam: number) { let p = Math.exp(-lam); for (let i = 1; i <= k; i++) p *= lam / i; return p; }
function dixonColes(lh: number, la: number, rho: number, max = 10): number[][] {
  const m: number[][] = [];
  let s = 0;
  for (let i = 0; i <= max; i++) { m.push([]); for (let j = 0; j <= max; j++) { m[i].push(poissonPmf(i, lh) * poissonPmf(j, la)); } }
  m[0][0] *= 1 - lh * la * rho; m[0][1] *= 1 + lh * rho; m[1][0] *= 1 + la * rho; m[1][1] *= 1 - rho;
  for (const row of m) for (let j = 0; j < row.length; j++) { row[j] = Math.max(row[j], 0); s += row[j]; }
  return m.map((r) => r.map((x) => x / s));
}
function mulberry32(seed: number) { return () => { seed |= 0; seed = (seed + 0x6D2B79F5) | 0; let t = Math.imul(seed ^ (seed >>> 15), 1 | seed); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }
function cholesky(R: number[][]): number[][] {
  let A = R.map((r) => [...r]);
  for (let attempt = 0; attempt < 30; attempt++) {
    const n = A.length, L = A.map(() => new Array(n).fill(0));
    let ok = true;
    for (let i = 0; i < n && ok; i++) for (let j = 0; j <= i; j++) {
      let s = A[i][j];
      for (let k = 0; k < j; k++) s -= L[i][k] * L[j][k];
      if (i === j) { if (s <= 1e-9) { ok = false; break; } L[i][i] = Math.sqrt(s); } else L[i][j] = s / L[j][j];
    }
    if (ok) return L;
    A = A.map((r, i) => r.map((x, j) => (i === j ? 1 : x * 0.9))); // shrink toward independence until positive-definite
  }
  return R.map((r, i) => r.map((_, j) => (i === j ? 1 : 0)));
}
function corr(xs: (number | null)[], ys: (number | null)[]): [number, number] {
  const x: number[] = [], y: number[] = [];
  for (let i = 0; i < xs.length; i++) if (xs[i] != null && ys[i] != null) { x.push(xs[i]!); y.push(ys[i]!); }
  const n = x.length;
  if (n < MIN_SHARED) return [0, n];
  const mx = x.reduce((a, b) => a + b, 0) / n, my = y.reduce((a, b) => a + b, 0) / n;
  let sxy = 0, sxx = 0, syy = 0;
  for (let i = 0; i < n; i++) { sxy += (x[i] - mx) * (y[i] - my); sxx += (x[i] - mx) ** 2; syy += (y[i] - my) ** 2; }
  if (!sxx || !syy) return [0, n];
  return [(sxy / Math.sqrt(sxx * syy)) * n / (n + SHRINK), n];
}

// ------------------------------------------------------------------ legs
type Spec = Any;

async function resolve(legs: Any[]): Promise<Spec[]> {
  if (!legs.length) throw new ApiError("Add at least one outcome.");
  if (legs.length > 10) throw new ApiError("At most 10 outcomes per combination.");
  const idx = await load("/__index");
  const name = (id: number) => idx.players.find((p: Any[]) => p[0] === id)?.[1];
  const specs: Spec[] = [];
  for (let i = 0; i < legs.length; i++) {
    const leg = legs[i];
    if (leg.type === "player") {
      const pid = Number(leg.player_id);
      const nm = name(pid);
      if (!nm) throw new ApiError("Player not found.");
      const pj = await load(`/players/${pid}/projection`).catch(() => null);
      if (!pj?.match) throw new ApiError(`${nm}: no scheduled game in the ingested schedule.`);
      const stat = leg.stat || "points";
      if (!LABELS[stat]) throw new ApiError(`Unknown stat ${stat}.`);
      const pr = pj.projection;
      if (!pr) throw new ApiError(`${nm}: not projected (listed out, or not enough recent minutes).`);
      const sp = pr.projections[stat];
      const pmf = new Map<number, number>(sp.pmf.map((x: number[]) => [x[0], x[1]]));
      specs.push({ i, kind: "player", match: pj.match, sport: "nba", player_id: pid, player: nm, stat, direction: leg.direction || "at_least",
        threshold: Number(leg.threshold || 0), pmf, expected: sp.expected, interval: sp.interval, season_avg: sp.season_avg, last10_avg: sp.last10_avg,
        confidence: sp.confidence, team_id: pr.team_id, is_home: pr.is_home, injury: pr.injury, quantity: `player:${pid}:${stat}` });
    } else if (leg.type === "match") {
      const d = await load(`/matches/${Number(leg.match_id)}`).catch(() => null);
      if (!d) throw new ApiError("Match not found.");
      const m = d.match;
      if (m.status !== "scheduled") throw new ApiError(`${m.home.name} vs ${m.away.name} is not an upcoming match.`);
      const s: Spec = { i, kind: "match", match: m, sport: m.sport, market: leg.market, pick: leg.pick, line: leg.line ?? null, marketRows: d.market?.rows || [] };
      if (m.sport === "nba") {
        if (leg.market === "btts" || ["draw", "home_draw", "draw_away", "home_away"].includes(leg.pick)) throw new ApiError("NBA games have no draw / both-teams-to-score outcomes.");
        const p = d.projection;
        s.margin = [p.expected_margin, p.margin_std]; s.total = [p.expected_total, p.total_std];
        if (leg.market === "result") s.quantity = `margin:${m.id}`;
        else if (leg.market === "total") { if (s.line == null) throw new ApiError("Total needs a line, e.g. 224.5."); s.quantity = `total:${m.id}`; }
        else throw new ApiError(`Unknown market ${leg.market}.`);
      } else {
        if (!d.projection) throw new ApiError(`${m.home.name} vs ${m.away.name}: a team has no matches in the training data.`);
        const g = d.projection.goals;
        s.matrix = dixonColes(g.home_expected, g.away_expected, g.rho);
        if (leg.market === "total" && s.line == null) throw new ApiError("Total goals needs a line, e.g. 2.5.");
        if (!["result", "total", "btts"].includes(leg.market)) throw new ApiError(`Unknown market ${leg.market}.`);
      }
      specs.push(s);
    } else throw new ApiError(`Unknown outcome type: ${leg.type}`);
  }
  return specs;
}

const playerP = (s: Spec) => { let p = 0; for (const [k, v] of s.pmf) if (s.direction === "at_most" ? k <= s.threshold : k >= s.threshold) p += v; return p; };
function fbMask(s: Spec): (h: number, a: number) => boolean {
  if (s.market === "result") return ({ home: (h: number, a: number) => h > a, away: (h: number, a: number) => h < a, draw: (h: number, a: number) => h === a,
    home_draw: (h: number, a: number) => h >= a, draw_away: (h: number, a: number) => h <= a, home_away: (h: number, a: number) => h !== a } as Any)[s.pick];
  if (s.market === "total") return s.pick === "over" ? (h, a) => h + a > Number(s.line) : (h, a) => h + a < Number(s.line);
  return s.pick === "yes" ? (h, a) => h > 0 && a > 0 : (h, a) => !(h > 0 && a > 0);
}
function sumMatrix(m: number[][], f: (h: number, a: number) => boolean) { let p = 0; m.forEach((r, h) => r.forEach((x, a) => { if (f(h, a)) p += x; })); return p; }
function nbaTeamEvent(s: Spec): [number, boolean] {
  if (s.market === "result") { const pH = nsf(0, s.margin[0], s.margin[1]); return s.pick === "home" ? [pH, true] : [1 - pH, false]; }
  const pO = nsf(Number(s.line), s.total[0], s.total[1]);
  return s.pick === "over" ? [pO, true] : [1 - pO, false];
}
export function legProbability(s: Spec): number {
  if (s.kind === "player") return playerP(s);
  if (s.sport === "football") return sumMatrix(s.matrix, fbMask(s));
  return nbaTeamEvent(s)[0];
}
const eventOf = (s: Spec): [number, boolean] => (s.kind === "player" ? [playerP(s), s.direction !== "at_most"] : nbaTeamEvent(s));

// ------------------------------------------------------------------ correlations from real games
function playerSeries(g: Any, pid: number, stat: string) {
  const c = g.columns, out = new Map<number, { v: number; margin: number | null; total: number | null }>();
  for (let i = 0; i < c.player_id.length; i++) if (c.player_id[i] === pid) {
    const v = statValue(c, i, stat);
    if (v != null) out.set(c.match_id[i], { v, margin: c.margin[i], total: c.total[i] });
  }
  return out;
}
function nbaCorrelation(g: Any, qs: string[], byQ: Record<string, Spec>): [number[][], Any[]] {
  const k = qs.length, notes: Any[] = [];
  const R: number[][] = qs.map((_, i) => qs.map((__, j) => (i === j ? 1 : 0)));
  const series: Record<string, ReturnType<typeof playerSeries>> = {};
  for (const q of qs) if (q.startsWith("player:")) { const [, pid, st] = q.split(":"); series[q] = playerSeries(g, Number(pid), st); }
  for (let a = 0; a < k; a++) for (let b = a + 1; b < k; b++) {
    let qa = qs[a], qb = qs[b], r = 0, n = 0;
    if (qa.startsWith("player:") || qb.startsWith("player:")) {
      if (!qa.startsWith("player:")) [qa, qb] = [qb, qa];
      const sa = series[qa];
      if (qb.startsWith("player:")) {
        const sb = series[qb], xs: number[] = [], ys: number[] = [];
        for (const [mid, e] of sa) { const o = sb.get(mid); if (o) { xs.push(e.v); ys.push(o.v); } }
        [r, n] = corr(xs, ys);
      } else {
        const vals = [...sa.values()];
        const sign = byQ[qa].is_home ? 1 : -1;
        [r, n] = qb.startsWith("margin:") ? corr(vals.map((e) => e.v), vals.map((e) => (e.margin == null ? null : e.margin * sign)))
          : corr(vals.map((e) => e.v), vals.map((e) => e.total));
      }
    } else {
      const lm = g.league_home_margin_total as number[][];
      [r, n] = corr(lm.map((x) => x[0]), lm.map((x) => x[1]));
    }
    R[a][b] = R[b][a] = r;
    notes.push({ between: [qLabel(qs[a], byQ), qLabel(qs[b], byQ)], correlation: Math.round(r * 1000) / 1000, shared_games: n });
  }
  return [R, notes];
}
function qLabel(q: string, byQ: Record<string, Spec>) {
  const s = byQ[q];
  if (q.startsWith("player:")) return `${s.player} ${LABELS[s.stat]}`;
  return q.startsWith("margin:") ? `${s.match.home.abbreviation || s.match.home.name} margin` : "Game total points";
}

let gamelog: Any = null;
async function joint(specs: Spec[], withNotes = false): Promise<Any> {
  const groups = new Map<number, Spec[]>();
  for (const s of specs) groups.set(s.match.id, [...(groups.get(s.match.id) || []), s]);
  let total = 1;
  const notes: Any[] = [];
  for (const [mid, ss] of groups) {
    if (ss.length === 1) { total *= legProbability(ss[0]); continue; }
    if (ss[0].sport === "football") {
      const fs = ss.map(fbMask);
      total *= sumMatrix(ss[0].matrix, (h, a) => fs.every((f) => f(h, a)));
      notes.push({ match_id: mid, method: "exact score-matrix calculation (Dixon-Coles)" });
      continue;
    }
    const qs: string[] = [], byQ: Record<string, Spec> = {};
    for (const s of ss) if (!byQ[s.quantity]) { qs.push(s.quantity); byQ[s.quantity] = s; }
    gamelog ||= await load("/__gamelog");
    const [R, cn] = nbaCorrelation(gamelog, qs, byQ);
    const L = cholesky(R), rnd = mulberry32(7), k = qs.length;
    const cuts = ss.map((s) => { const [p, high] = eventOf(s); return { q: qs.indexOf(s.quantity), high, z: high ? nppf(1 - p) : nppf(p) }; });
    let ok = 0;
    const e = new Array(k), z = new Array(k);
    for (let n = 0; n < SIMS; n++) {
      for (let i = 0; i < k; i += 2) { // Box-Muller
        const u1 = rnd() || 1e-12, u2 = rnd(), r = Math.sqrt(-2 * Math.log(u1));
        e[i] = r * Math.cos(2 * Math.PI * u2); if (i + 1 < k) e[i + 1] = r * Math.sin(2 * Math.PI * u2);
      }
      for (let i = 0; i < k; i++) { let s = 0; for (let j = 0; j <= i; j++) s += L[i][j] * e[j]; z[i] = s; }
      if (cuts.every((c) => (c.high ? z[c.q] > c.z : z[c.q] < c.z))) ok++;
    }
    total *= ok / SIMS;
    notes.push({ match_id: mid, method: `Gaussian-copula simulation (${SIMS.toLocaleString("en-US")} runs)`, correlations: cn });
  }
  return withNotes ? [total, notes] : total;
}

// ------------------------------------------------------------------ presentation (mirrors combo.py)
const fmtNum = (x: number) => String(Number(x.toFixed(4))).replace(/\.0+$/, "");
export function legLabel(s: Spec): string {
  const h = s.match.home.short_name || s.match.home.name, a = s.match.away.short_name || s.match.away.name;
  if (s.kind === "player") {
    const st = LABELS[s.stat].toLowerCase(), t = fmtNum(s.threshold);
    return s.direction !== "at_most" ? `${s.player} ${t}+ ${st}` : `${s.player} ${t} or fewer ${st}`;
  }
  if (s.market === "result") return RESULT_LABEL[s.pick].replace("{h}", h).replace("{a}", a);
  if (s.market === "total") return `${h} vs ${a}: ${s.pick} ${fmtNum(Number(s.line))} ${s.sport === "nba" ? "points" : "goals"}`;
  return s.pick === "yes" ? `${h} vs ${a}: both teams score` : `${h} vs ${a}: not both teams score`;
}
function marketP(s: Spec) {
  if (s.kind === "player") return null;
  const rows: Any[] = s.marketRows;
  if (s.market === "result") {
    const mk = s.sport === "nba" ? "moneyline" : "1x2";
    const sel: string[] = ({ home: ["home"], away: ["away"], draw: ["draw"], home_draw: ["home", "draw"], draw_away: ["draw", "away"], home_away: ["home", "away"] } as Any)[s.pick];
    const found = rows.filter((r) => r.market === mk && sel.includes(r.selection));
    const books = [...new Set(found.map((r) => r.bookmaker))].sort();
    if (!books.length) return null;
    const ps = found.filter((r) => r.bookmaker === books[0]).map((r) => r.devig_proportional);
    return ps.length === sel.length ? { probability: Math.round(ps.reduce((x, y) => x + y, 0) * 1e4) / 1e4, bookmaker: books[0] } : null;
  }
  if (s.market === "total") {
    const r = rows.find((r) => r.market === "total" && r.selection === s.pick && r.line != null && Math.abs(r.line - Number(s.line)) < 1e-9);
    return r ? { probability: r.devig_proportional, bookmaker: r.bookmaker } : null;
  }
  return null;
}
function alternatives(s: Spec): [string, Spec][] {
  const out: Spec[] = [];
  if (s.kind === "player") {
    const steps = ["threes_made", "steals", "blocks", "turnovers", "stocks"].includes(s.stat) ? [1, 2, 3] : [2, 3, 5];
    for (const d of steps) { const t = s.direction !== "at_most" ? s.threshold - d : s.threshold + d; if (t > 0) out.push({ ...s, threshold: t }); }
  } else if (s.market === "result" && s.sport === "football") {
    const alt = ({ home: "home_draw", away: "draw_away" } as Any)[s.pick];
    if (alt) out.push({ ...s, pick: alt });
  } else if (s.market === "total") {
    const step = s.sport === "football" ? 1 : 5, line = Number(s.line);
    out.push({ ...s, line: s.pick === "over" ? line - step : line + step });
  }
  return out.map((a) => [legLabel(a), a]);
}
const tier = (p: number) => (p >= 0.7 ? "likely" : p >= 0.55 ? "more likely than not" : p >= 0.45 ? "close to a coin flip" : p >= 0.25 ? "less likely than not" : p >= 0.1 ? "unlikely" : "a long shot");
const pc = (p: number) => `${Math.round(p * 100)}%`;
const r4 = (x: number) => Math.round(x * 1e4) / 1e4;

function history(s: Spec, g: Any) {
  if (!g) return null;
  const c = g.columns, vals: number[] = [];
  for (let i = 0; i < c.player_id.length; i++) if (c.player_id[i] === s.player_id && c.season[i] === g.current_season) { const v = statValue(c, i, s.stat); if (v != null) vals.push(v); }
  if (!vals.length) return null;
  const hit = vals.map((v) => (s.direction === "at_most" ? v <= s.threshold : v >= s.threshold));
  const last = hit.slice(-10);
  return { season_hits: hit.filter(Boolean).length, season_games: hit.length, last10_hits: last.filter(Boolean).length, last10_games: last.length };
}
function legPayload(s: Spec) {
  if (s.kind === "player") return { type: "player", player_id: s.player_id, stat: s.stat, threshold: s.threshold, direction: s.direction };
  return { type: "match", match_id: s.match.id, market: s.market, pick: s.pick, ...(s.line != null ? { line: s.line } : {}) };
}

export async function evaluate(legs: Any[]) {
  const specs = await resolve(legs);
  if (specs.some((s) => s.sport === "nba")) gamelog ||= await load("/__gamelog");
  const probs = specs.map(legProbability);
  const [combined, methods] = await joint(specs, true);
  const independent = probs.reduce((a, b) => a * b, 1);
  const legsOut = specs.map((s, k) => {
    const row: Any = { index: s.i, label: legLabel(s), probability: r4(probs[k]), match: s.match, market: marketP(s), kind: s.kind };
    if (s.kind === "player") Object.assign(row, { expected: s.expected, interval: s.interval, season_avg: s.season_avg, last10_avg: s.last10_avg,
      confidence: s.confidence, injury: s.injury, history: history(s, gamelog) });
    return row;
  });
  const alts: Any[] = [];
  if (specs.length > 1) for (let k = 0; k < specs.length; k++) {
    alts.push({ type: "remove", leg_index: specs[k].i, description: `Without “${legLabel(specs[k])}”`, combined_probability: r4(await joint([...specs.slice(0, k), ...specs.slice(k + 1)])) });
  }
  for (let k = 0; k < specs.length; k++) for (const [label, alt] of alternatives(specs[k])) {
    alts.push({ type: "replace", leg_index: specs[k].i, description: `“${legLabel(specs[k])}” → “${label}”`, leg_probability: r4(legProbability(alt)),
      combined_probability: r4(await joint([...specs.slice(0, k), alt, ...specs.slice(k + 1)])), leg: legPayload(alt) });
  }
  alts.sort((a, b) => b.combined_probability - a.combined_probability);
  const marketAll = legsOut.every((l) => l.market) && new Set(specs.map((s) => s.match.id)).size === specs.length
    ? r4(legsOut.reduce((a, l) => a * l.market.probability, 1)) : null;
  const ratio = independent ? combined / independent : 1;
  const lo = probs.reduce((a, p) => a * Math.max(p - 0.05, 0), 1) * ratio, hi = probs.reduce((a, p) => a * Math.min(p + 0.05, 1), 1) * ratio;
  const weakest = probs.indexOf(Math.min(...probs));

  // statistical evaluation (same rules as combo.py::_analysis)
  const pts: string[] = [];
  pts.push(`The models put the chance of all ${specs.length} outcome${specs.length > 1 ? "s" : ""} happening at ${pc(combined)}, which is ${tier(combined)}. Put another way: in about ${Math.round(combined * 10)} of 10 similar situations, all of them would land.`);
  if (specs.length > 1) {
    pts.push(`The least likely part is “${legLabel(specs[weakest])}” at ${pc(probs[weakest])}; it lowers the combination the most.`);
    const diff = combined - independent;
    if (Math.abs(diff) >= 0.01) pts.push(`Outcomes in the same game are linked: that ${diff > 0 ? "raises" : "lowers"} the combined chance from ${pc(independent)} (if they were unrelated) to ${pc(combined)}.`);
  }
  specs.forEach((s, k) => {
    if (s.kind !== "player") return;
    const gap = s.direction !== "at_most" ? s.threshold - s.expected : s.expected - s.threshold;
    const avg = s.season_avg != null ? `; season average ${s.season_avg}` : "";
    pts.push(`${s.player}: projected ${s.expected} ${LABELS[s.stat].toLowerCase()} (80% range ${fmtNum(s.interval[0])}–${fmtNum(s.interval[1])}${avg}). The line sits ${Math.abs(gap).toFixed(1)} ${gap > 0 ? "above" : "below"} the projection${gap > 0 ? " — it asks for more than a typical game." : "."}`);
    const h = legsOut[k].history;
    if (h?.season_games) {
      pts.push(`In real games this season ${s.player} reached it ${h.season_hits} of ${h.season_games} times (${h.last10_hits} of the last ${h.last10_games}).`);
      const rate = h.season_hits / h.season_games, p = legsOut[k].probability;
      if (h.season_games >= 8 && Math.abs(rate - p) >= 0.15) {
        const more = p > rate;
        pts.push(`Caution: the model (${pc(p)}) is ${more ? "more optimistic" : "more pessimistic"} than his actual record this season (${pc(rate)}). The model weighs opponent, minutes and longer history; ${more ? "if his recent form is the better guide, the real chance is lower" : "recent results suggest it may be higher"}.`);
      }
    }
    if (s.injury) pts.push(`${s.player} is on the injury report (${s.injury.status}); minutes are uncertain.`);
  });
  const better = alts.filter((a) => a.type === "replace" && a.combined_probability > combined + 0.03);
  if (better.length) pts.push(`Statistically stronger alternative: ${better[0].description} raises the combined chance to ${pc(better[0].combined_probability)}.`);
  else if (specs.length > 1) pts.push(`Leaving out “${legLabel(specs[weakest])}” would raise the combined chance to ${pc(await joint([...specs.slice(0, weakest), ...specs.slice(weakest + 1)]))}.`);
  if (marketAll != null) pts.push(`Bookmaker prices (margin removed) imply about ${pc(marketAll)} for the same outcomes, versus the model's ${pc(combined)}. Markets also price in late news the model may not have.`);
  pts.push("Reliability: player-stat projections perform about as well as a season-average baseline in walk-forward tests, so treat small differences cautiously (see the Model Accuracy Centre).");
  const verdict = combined >= 0.55 ? "Statistically solid" : combined >= 0.35 ? "Balanced risk" : combined >= 0.15 ? "Statistically weak" : "Very unlikely";

  return {
    legs: legsOut, combined_probability: r4(combined), independent_product: r4(independent), correlation_effect: r4(combined - independent),
    sensitivity_range: [r4(Math.min(lo, 1)), r4(Math.min(hi, 1))], fair_odds_decimal: combined > 0 ? Math.round((1 / combined) * 100) / 100 : null,
    market_combined_probability: marketAll, methods, alternatives: alts.slice(0, 8),
    analysis: { verdict, tier: tier(combined), points: pts, summary: pts.slice(0, 3).join(" ") },
    ai_analysis: null, ai_enabled: false, generated_at: new Date().toISOString(), disclaimer: DISCLAIMER,
  };
}
