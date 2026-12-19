// In-browser port of backend/app/services/assistant.py for the static build. Rule-based, grounded in the
// pre-computed platform data; when data is missing it says so.
import type { Any } from "./api";
import { matchHref, playerHref, teamHref } from "./links";
import { load, screener } from "./static-api";

const STAT_ALIASES: Record<string, string[]> = {
  points: ["points", "pts", "point", "scoring", "scorers"], rebounds: ["rebounds", "reb", "boards", "rebound", "rebounders"],
  assists: ["assists", "ast", "assist", "dimes", "passers"], threes_made: ["threes", "3pm", "3s", "three pointers", "3-pointers", "triples"],
  steals: ["steals", "stl"], blocks: ["blocks", "blk"], turnovers: ["turnovers", "tov"], ftm: ["free throws", "ftm"], fgm: ["field goals", "fgm"],
  pra: ["pra", "points rebounds assists", "pts+reb+ast"], pr: ["points rebounds", "pts+reb"], pa: ["points assists", "pts+ast"],
  ra: ["rebounds assists", "reb+ast"], minutes: ["minutes", "mins"], corners: ["corners", "corner"], cards: ["cards", "bookings"],
  yellow_cards: ["yellow cards", "yellows"], shots: ["shots"], shots_on_target: ["shots on target", "sot"], fouls: ["fouls"],
  offsides: ["offsides"], possession: ["possession"], passes: ["passes"], saves: ["saves"], tackles: ["tackles"], goals: ["goals", "goal"],
};
const NBA_STATS = new Set(["points", "rebounds", "assists", "threes_made", "steals", "blocks", "turnovers", "ftm", "fgm", "pra", "pr", "pa", "ra", "minutes"]);
const EXPLORER_STATS = new Set(["points", "rebounds", "assists", "threes_made", "steals", "blocks", "turnovers", "pra", "pr", "pa", "ra", "minutes"]);
const STOP = new Set(["points", "rebounds", "assists", "games", "last", "their", "which", "players", "player", "teams", "team", "season", "home",
  "away", "more", "than", "with", "show", "most", "least", "over", "under", "corners", "cards", "shots", "goals", "next", "game", "match",
  "compare", "consistent", "against", "football", "soccer", "minutes", "threes", "blocks", "steals"]);
const PRONOUNS = /\b(he|him|his|they|them|their|it|that player|that team|same)\b|^(and|what about|how about)\b/i;
const esc = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const word = (k: string) => new RegExp(`(?<!\\w)${esc(k)}(?!\\w)`);

type Ent = { type: "player" | "team"; id: number; sport: string; name: string };
let names: Map<string, Ent[]> | null = null;
async function entityIndex() {
  if (names) return names;
  const idx = await load("/__index");
  names = new Map();
  const add = (k: string, e: Ent) => { const key = k.toLowerCase(); names!.set(key, [...(names!.get(key) || []), e]); };
  for (const p of idx.players) add(p[1], { type: "player", id: p[0], sport: p[2], name: p[1] });
  for (const t of idx.teams) for (const nm of new Set([t[1], t[2]].filter(Boolean))) add(nm, { type: "team", id: t[0], sport: t[4], name: t[1] });
  return names;
}
function ratio(a: string, b: string) { // difflib-like similarity via Levenshtein
  const m = a.length, n = b.length;
  if (!m || !n) return 0;
  const d = Array.from({ length: m + 1 }, (_, i) => [i, ...new Array(n).fill(0)]);
  for (let j = 1; j <= n; j++) d[0][j] = j;
  for (let i = 1; i <= m; i++) for (let j = 1; j <= n; j++) d[i][j] = Math.min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
  return 1 - d[m][n] / Math.max(m, n);
}
async function findEntities(text: string): Promise<Ent[]> {
  const idx = await entityIndex();
  const low = text.toLowerCase().replace(/[^\w\s'.-]/g, " ");
  const found: Ent[] = [], used: string[] = [];
  const keys = [...idx.keys()];
  for (const key of keys.filter((k) => k.length > 3 && low.includes(k)).sort((a, b) => b.length - a.length)) {
    if (!word(key).test(low) || used.some((u) => u.includes(key))) continue;
    used.push(key); found.push(idx.get(key)![0]);
  }
  if (!found.length) {
    const words = low.split(/\s+/).filter(Boolean);
    const grams: string[] = [];
    for (const k of [3, 2, 1]) for (let i = 0; i + k <= words.length; i++) grams.push(words.slice(i, i + k).join(" "));
    for (const g of grams) {
      if (g.length < 4 || STOP.has(g)) continue;
      let best = "", score = 0.86;
      for (const k of keys) { if (Math.abs(k.length - g.length) > 3) continue; const r = ratio(g, k); if (r >= score) { score = r; best = k; } }
      if (!best && g.length > 4) { const c = keys.filter((k) => k.split(" ").pop() === g); if (c.length === 1) best = c[0]; }
      if (best && !used.includes(best)) { used.push(best); found.push(idx.get(best)![0]); }
      if (found.length >= 2) break;
    }
  }
  return found;
}
function findStat(text: string) {
  const low = text.toLowerCase();
  let best: [string, number] | null = null;
  for (const [stat, al] of Object.entries(STAT_ALIASES)) for (const a of al) if (word(a).test(low) && (!best || a.length > best[1])) best = [stat, a.length];
  return best?.[0] || null;
}

async function parse(q: string, ctx: Any) {
  const low = q.toLowerCase().trim();
  let ents = await findEntities(q);
  let stat = findStat(q);
  const followup = PRONOUNS.test(low);
  if (!ents.length && followup) ents = ctx.entities || [];
  if (!stat && followup) stat = ctx.stat || null;
  const nums = [...low.matchAll(/(\d+(?:\.\d+)?)\+?/g)].map((m) => Number(m[1]));
  const mHits = low.match(/(\d+)\s*(?:of|out of|\/)\s*(?:the|their|his)?\s*last\s*(\d+)/);
  const mLast = low.match(/last\s*(\d+)/);
  const tm = low.match(/(\d+(?:\.\d+)?)\s*\+|(?:over|at least|more than)\s*(\d+(?:\.\d+)?)/);
  let threshold: number | null = tm ? Number(tm[1] || tm[2]) : null;
  if (threshold == null && nums.length && stat && !mHits) threshold = nums[0] !== (mLast ? Number(mLast[1]) : -1) ? nums[0] : null;
  const p: Any = { intent: "unknown", sport: null, entities: ents, stat, threshold, last_n: mHits ? Number(mHits[2]) : mLast ? Number(mLast[1]) : null,
    min_hits: mHits ? Number(mHits[1]) : null, direction: /declin|decreas|worse|drop|fall|down/.test(low) ? "down" : "up" };
  const sports = new Set(ents.map((e) => e.sport));
  p.sport = sports.size === 1 ? [...sports][0] : (stat && NBA_STATS.has(stat)) || low.includes("nba") ? "nba"
    : stat || /football|soccer|league|liga/.test(low) ? "football" : null;
  if (/\b(compare|vs\.?|versus)\b/.test(low) && ents.length >= 2) p.intent = "compare";
  else if (/discover|pattern|interesting|anomal|insight/.test(low)) p.intent = "discover";
  else if (/consistent|consistency|reliable|volatil/.test(low)) p.intent = "consistency";
  else if (/trend|improv|declin|increas|decreas|form|hot|cold/.test(low) && !ents.length) p.intent = "trend";
  else if (/why|explain|reason/.test(low) && ents.length) p.intent = "explain";
  else if (ents.length && /project|expect|predict|estimate|how many|tonight|next (game|match)|probabilit|chance/.test(low)) p.intent = ents[0].type === "team" ? "match_estimate" : "projection";
  else if (!ents.length && (threshold != null || mHits) && stat) p.intent = "screener";
  else if (ents.length) p.intent = "profile";
  if (followup && p.intent === "profile" && ["projection", "match_estimate", "explain"].includes(ctx.intent)) p.intent = ctx.intent;
  return p;
}

const fmtRows = (rows: Any[], cols: string[], n = 8) => rows.slice(0, n).map((r) => "• " + cols.filter((c) => r[c] != null).map((c) => `${c}: ${r[c]}`).join(", ")).join("\n");
const text = (answer: string) => ({ kind: "text", data: null, answer });
const label = (m: Any) => (m.sport === "nba" ? `${m.away.name} @ ${m.home.name}` : `${m.home.name} v ${m.away.name}`);

async function execute(p: Any): Promise<Any> {
  const { intent: it, entities: ents, stat } = p;
  if (it === "screener") {
    if (p.sport === "football" || !NBA_STATS.has(stat)) return text("Threshold screening is available for NBA player stats. For football use the Statistical Explorer team filters.");
    const rows = await screener(stat, p.threshold ?? 10, p.last_n || 10, p.min_hits);
    const cond = `${stat} ≥ ${p.threshold} in at least ${p.min_hits || "most"} of last ${p.last_n || 10} games`;
    return { kind: "table", data: rows, answer: `${rows.length} NBA players with ${cond} (current season, games played only).` + (rows.length ? "\n" + fmtRows(rows, ["name", "team", "hits", "games", "hit_rate", "average"]) : "") };
  }
  if (it === "consistency") {
    const s = stat && EXPLORER_STATS.has(stat) ? stat : "points";
    const rows = await load(`/explorer/consistency?stat=${s}`);
    return { kind: "table", data: rows, answer: `Most consistent players by ${s} (lowest coefficient of variation, last 15 games):\n` + fmtRows(rows, ["name", "team", "mean", "std", "cv"]) };
  }
  if (it === "trend") {
    if (p.sport === "football" || (stat && !NBA_STATS.has(stat))) {
      const s = stat || "corners";
      const rows = ((await load(`/explorer/team-trends?sport=football&stat=${s}&side=for`).catch(() => [])) as Any[]).filter((r) => (r.change > 0) === (p.direction === "up"));
      return { kind: "table", data: rows, answer: `Football teams whose ${s} changed most vs season (descriptive; Welch t-test, not validated as predictive):\n` + fmtRows(rows, ["name", "recent_avg", "earlier_avg", "change", "p_value"]) };
    }
    const s = stat && EXPLORER_STATS.has(stat) ? stat : "points";
    const rows = await load(`/explorer/trends?stat=${s}&direction=${p.direction}`);
    return { kind: "table", data: rows, answer: `Players trending ${p.direction} in ${s} (last 10 vs prior games; descriptive only):\n` + fmtRows(rows, ["name", "team", "recent_avg", "earlier_avg", "change_pct", "p_value"]) };
  }
  if (it === "discover") {
    const rows: Any[] = await load("/explorer/discover");
    return { kind: "discoveries", data: rows, answer: "Statistical discoveries (descriptive patterns; none are claimed predictive unless validated):\n" + rows.slice(0, 8).map((r) => `• ${r.title}: ` + r.items.slice(0, 4).map((i: Any) => i.name).join(", ")).join("\n") };
  }
  if (!ents.length) return text("I couldn't identify a player, team or stat in that question. Try e.g. 'Which players scored 25+ points in 7 of their last 10 games?', 'Compare Jokic and Embiid', or 'Arsenal corners'.");
  const e = ents[0];
  if (it === "compare") {
    const same = ents.filter((x: Ent) => x.type === e.type);
    if (e.type === "player" && e.sport === "nba") {
      const rows: Any[] = [];
      for (const x of same) {
        const d = await load(`/players/${x.id}`).catch(() => null);
        const w = d?.windows?.season || d?.windows?.["season"] || null;
        rows.push({ name: x.name, games: w?.games ?? null, points: w?.points ?? null, rebounds: w?.rebounds ?? null, assists: w?.assists ?? null,
          threes_made: w?.threes_made ?? null, minutes: w?.minutes ?? null });
      }
      return { kind: "table", data: rows, answer: `Season averages for ${same.map((x: Ent) => x.name).join(", ")}. Open each profile for recent form and splits.` };
    }
    return { kind: "text", data: null, answer: `Side-by-side comparison of ${same.map((x: Ent) => x.name).join(" and ")} is on the Team Analysis page in this version.`,
      link: e.type === "team" ? teamHref(e.id) : playerHref(e.id) };
  }
  if ((it === "projection" || it === "explain") && e.type === "player") {
    if (e.sport !== "nba") return { kind: "profile", data: null, answer: `Player-level projections are NBA-only. Open ${e.name}'s recorded football profile.`, link: playerHref(e.id) };
    const pj = await load(`/players/${e.id}/projection`).catch(() => null);
    if (!pj?.match) return text(`No scheduled game found for ${e.name} in the ingested schedule.`);
    const pr = pj.projection;
    if (!pr) return text(`${e.name} is not projected for the next game (${label(pj.match)}) — listed out or no recent minutes.`);
    const s = stat || "points", st = pr.projections[s];
    const lines = [`Model estimate for ${e.name} — ${label(pj.match)} (${pj.match.start_time.slice(0, 10)} UTC):`];
    if (st) {
      lines.push(`${s}: expected ${st.expected.toFixed(1)} (80% range ${st.interval[0]}–${st.interval[1]}), season avg ${st.season_avg}, last 10 ${st.last10_avg}.`);
      for (const f of (st.factors || []).slice(0, 5)) lines.push(`• ${f.label}: ${f.pct >= 0 ? "+" : ""}${Number(f.pct).toFixed(1)}% (${f.detail})`);
    }
    lines.push(`Confidence: ${st ? st.confidence : "n/a"}. Model ${pr.model.key} v${pr.model.version}, data as of ${pr.data_freshness}. Estimates are probabilistic, not certainties.`);
    return { kind: "projection", data: pr, answer: lines.join("\n"), link: playerHref(e.id) };
  }
  if (it === "match_estimate" && e.type === "team") {
    const list: Any[] = await load(`/matches?status=scheduled&limit=200&sport=${e.sport === "nba" ? "nba" : "football"}`).catch(() => []);
    const m = list.filter((x) => x.home.id === e.id || x.away.id === e.id).sort((a, b) => (a.start_time < b.start_time ? -1 : 1))[0];
    if (!m) return text(`No scheduled match found for ${e.name}.`);
    return { kind: "match", data: null, answer: `Model estimate for ${label(m)} — open the Match Centre for full probabilities, thresholds and market comparison.`, link: matchHref(m.id) };
  }
  if (e.type === "player") return { kind: "profile", data: null, answer: `Profile for ${e.name}.`, link: playerHref(e.id) };
  return { kind: "team", data: null, answer: `Team profile for ${e.name}.`, link: teamHref(e.id) };
}

export async function ask(question: string, sessionId: string | null) {
  const sid = sessionId || Math.random().toString(36).slice(2);
  const ctxKey = `si_ctx_${sid}`;
  const ctx = JSON.parse(sessionStorage.getItem(ctxKey) || "{}");
  const parsed = await parse(question, ctx);
  let result: Any;
  try { result = await execute(parsed); } catch (ex) { result = text(`I couldn't compute that from the available data (${(ex as Error).message}).`); }
  sessionStorage.setItem(ctxKey, JSON.stringify({ entities: parsed.entities.length ? parsed.entities : ctx.entities || [], stat: parsed.stat || ctx.stat, intent: parsed.intent }));
  return { session_id: sid, parsed, ...result };
}
