"use client";
// Serverless data layer for the static (GitHub Pages / iPhone) build.
// Every backend response was pre-computed by backend/app/static_export.py into data/<sha1(normalised path)>.bin,
// encrypted with a key derived from the 6-digit access code. Features that take free input (search, screener,
// combination builder, calculator, assistant, saved analyses) are computed here in the browser.
import { BASE } from "./links";
import type { Any } from "./api";

const KEY_STORE = "si_key";
let keyPromise: Promise<CryptoKey | null> | null = null;
const memo = new Map<string, Promise<Any>>();

const b64 = (s: string) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
const toB64 = (b: ArrayBuffer) => btoa(String.fromCharCode(...new Uint8Array(b)));

export class ApiError extends Error {
  status: number;
  constructor(msg: string, status = 400) { super(msg); this.status = status; }
}

async function meta(): Promise<Any> {
  const r = await fetch(`${BASE}/data/meta.json`, { cache: "no-store" });
  if (!r.ok) throw new ApiError("Data not published yet. The first scheduled update may still be running.", 503);
  return r.json();
}

async function decryptRaw(key: CryptoKey, buf: ArrayBuffer): Promise<ArrayBuffer> {
  const u = new Uint8Array(buf);
  return crypto.subtle.decrypt({ name: "AES-GCM", iv: u.slice(0, 12) }, key, u.slice(12));
}

/** Derive the key from the access code; returns false if the code is wrong. */
export async function unlock(code: string): Promise<boolean> {
  const m = await meta();
  const base = await crypto.subtle.importKey("raw", new TextEncoder().encode(code), "PBKDF2", false, ["deriveBits"]);
  const bits = await crypto.subtle.deriveBits({ name: "PBKDF2", hash: "SHA-256", salt: b64(m.salt), iterations: m.iterations }, base, 256);
  const key = await crypto.subtle.importKey("raw", bits, "AES-GCM", false, ["decrypt"]);
  try {
    const ok = new TextDecoder().decode(await decryptRaw(key, b64(m.check).buffer as ArrayBuffer));
    if (ok !== "sports-intel-ok") return false;
  } catch { return false; }
  localStorage.setItem(KEY_STORE, JSON.stringify({ k: toB64(bits), salt: m.salt, at: Date.now() }));
  keyPromise = Promise.resolve(key);
  memo.clear();
  return true;
}

export function lock() { localStorage.removeItem(KEY_STORE); keyPromise = null; memo.clear(); }

async function loadKey(): Promise<CryptoKey | null> {
  const raw = localStorage.getItem(KEY_STORE);
  if (!raw) return null;
  try {
    const { k, salt } = JSON.parse(raw);
    const m = await meta().catch(() => null);
    if (m && m.salt !== salt) { lock(); return null; } // data re-keyed (new code): ask again
    const key = await crypto.subtle.importKey("raw", b64(k), "AES-GCM", false, ["decrypt"]);
    if (m) await decryptRaw(key, b64(m.check).buffer as ArrayBuffer); // throws if the access code changed
    return key;
  } catch { lock(); return null; }
}

export function getKey() { return (keyPromise ||= loadKey()); }
export async function isUnlocked() { return !!(await getKey()); }

export function normPath(path: string): string {
  const [base, qs = ""] = path.split("?");
  const pairs = [...new URLSearchParams(qs).entries()].filter(([, v]) => v !== "").sort(([a, x], [b, y]) => (a < b ? -1 : a > b ? 1 : x < y ? -1 : x > y ? 1 : 0));
  return base + (pairs.length ? "?" + pairs.map(([k, v]) => `${k}=${v}`).join("&") : "");
}

async function fileName(path: string) {
  const h = await crypto.subtle.digest("SHA-1", new TextEncoder().encode(normPath(path)));
  return Array.from(new Uint8Array(h), (b) => b.toString(16).padStart(2, "0")).join("").slice(0, 20);
}

async function gunzipJson(buf: ArrayBuffer): Promise<Any> {
  const stream = new Blob([buf]).stream().pipeThrough(new DecompressionStream("gzip"));
  return JSON.parse(await new Response(stream).text());
}

/** Load a pre-computed response. */
export function load(path: string): Promise<Any> {
  const k = normPath(path);
  if (!memo.has(k)) {
    const p = (async () => {
      const key = await getKey();
      if (!key) throw new ApiError("access code required", 401);
      const r = await fetch(`${BASE}/data/${await fileName(k)}.bin`);
      if (r.status === 404) throw new ApiError("Not available in the latest data update.", 404);
      if (!r.ok) throw new ApiError(`Could not load data (HTTP ${r.status}).`, r.status);
      const data = await gunzipJson(await decryptRaw(key, await r.arrayBuffer()));
      if (data && typeof data === "object" && "__error" in data) throw new ApiError(data.__error, data.__status || 400);
      return data;
    })();
    p.catch(() => memo.delete(k));
    memo.set(k, p);
  }
  return memo.get(k)!;
}

// ------------------------------------------------------------------------------------------ in-browser features
type Index = { players: Any[][]; teams: Any[][] };
const index = () => load("/__index") as Promise<Index>;

async function playerSearch(q: string, sport: string | null, limit: number) {
  const low = q.toLowerCase();
  const idx = await index();
  return idx.players.filter((p) => p[1].toLowerCase().includes(low) && (!sport || p[2] === sport))
    .sort((a, b) => (a[1] < b[1] ? -1 : 1)).slice(0, Math.min(limit, 100))
    .map(([id, name, sp, position, team_id, headshot]) => ({ id, name, sport: sp, position, team_id, headshot }));
}

export async function teamDict(id: number) {
  const t = (await index()).teams.find((x) => x[0] === id);
  return t ? { id: t[0], name: t[1], short_name: t[2], abbreviation: t[3], logo: t[5], color: t[6] } : null;
}

async function search(q: string) {
  const low = q.toLowerCase();
  const idx = await index();
  return {
    entities: [],
    players: await playerSearch(q, null, 8),
    teams: idx.teams.filter((t) => t[1].toLowerCase().includes(low)).slice(0, 8)
      .map((t) => ({ id: t[0], name: t[1], short_name: t[2], abbreviation: t[3], logo: t[5], color: t[6] })),
  };
}

/** Port of analytics.insights.nba_screener (current season, games played). */
export async function screener(stat: string, threshold: number, lastN: number, minHits: number | null, minGames = 5) {
  const g = await load("/__gamelog");
  const c = g.columns;
  const by = new Map<number, { v: number[]; date: string; team: number }>();
  for (let i = 0; i < c.player_id.length; i++) {
    if (c.season[i] !== g.current_season) continue;
    const v = statValue(c, i, stat);
    if (v == null) continue;
    const e = by.get(c.player_id[i]) || { v: [], date: "", team: 0 };
    e.v.push(v); e.date = c.date[i]; e.team = c.team_id[i];
    by.set(c.player_id[i], e);
  }
  const rows: Any[] = [];
  for (const [pid, e] of by) {
    const rec = e.v.slice(-lastN);
    if (rec.length < Math.min(minGames, lastN)) continue;
    const hits = rec.filter((x) => x >= threshold).length;
    if (minHits != null && hits < minHits) continue;
    const avg = rec.reduce((a, b) => a + b, 0) / rec.length;
    rows.push({ player_id: pid, name: g.names[pid], team: g.team_abbr[e.team], games: rec.length, hits,
      hit_rate: Math.round((hits / rec.length) * 1000) / 1000, average: Math.round(avg * 100) / 100, last_game: e.date });
  }
  return rows.sort((a, b) => b.hits - a.hits || b.average - a.average).slice(0, 100);
}

const COMBOS: Record<string, string[]> = { pra: ["points", "rebounds", "assists"], pr: ["points", "rebounds"], pa: ["points", "assists"],
  ra: ["rebounds", "assists"], stocks: ["steals", "blocks"] };
export function statValue(c: Any, i: number, stat: string): number | null {
  const parts = COMBOS[stat] || [stat];
  let s = 0;
  for (const p of parts) { const v = c[p]?.[i]; if (v == null) return null; s += v; }
  return s;
}

function calculator(prices: number[], fmt: string) {
  const dec = prices.map((p) => (fmt === "american" ? 1 + (p > 0 ? p / 100 : 100 / Math.abs(p)) : p));
  if (!dec.length || dec.some((d) => !(d > 1))) throw new ApiError("decimal prices must be > 1");
  const inv = dec.map((d) => 1 / d);
  const s = inv.reduce((a, b) => a + b, 0);
  let power = inv;
  if (dec.length > 1 && Math.abs(s - 1) > 1e-9) { // solve sum(x^k) = 1 by bisection on [0.2, 5]
    const f = (k: number) => inv.reduce((a, x) => a + x ** k, 0) - 1;
    let lo = 0.2, hi = 5;
    if (f(lo) * f(hi) > 0) power = inv.map((x) => x / s);
    else { for (let i = 0; i < 100; i++) { const mid = (lo + hi) / 2; if (f(lo) * f(mid) <= 0) hi = mid; else lo = mid; } power = inv.map((x) => x ** ((lo + hi) / 2)); }
  }
  return { decimal: dec, implied: inv, overround: s - 1, devig_proportional: inv.map((x) => x / s), devig_power: power, source: "user input" };
}

// saved analyses live on this device
const SAVED = "si_saved";
const savedList = (): Any[] => JSON.parse(localStorage.getItem(SAVED) || "[]");

export async function staticApi(path: string, init?: RequestInit): Promise<Any> {
  const method = (init?.method || "GET").toUpperCase();
  const body = init?.body ? JSON.parse(String(init.body)) : {};
  const [base, qs = ""] = path.split("?");
  const q = new URLSearchParams(qs);

  if (base === "/players/search") return playerSearch(q.get("q") || "", q.get("sport"), Number(q.get("limit") || 20));
  if (base === "/search") return search(q.get("q") || "");
  if (base === "/explorer/screener") {
    return screener(q.get("stat") || "points", Number(q.get("threshold") || 20), Number(q.get("last_n") || 10),
      q.get("min_hits") ? Number(q.get("min_hits")) : null);
  }
  if (base === "/market/calculator") return calculator(body.prices || [], body.format || "decimal");
  if (base === "/combo/evaluate") return (await import("./combo-engine")).evaluate(body.legs || []);
  if (base === "/assistant/ask") return (await import("./assistant-engine")).ask(body.question || "", body.session_id || null);
  if (base === "/saved") {
    if (method === "POST") {
      const row = { id: Date.now(), ...body, created_at: new Date().toISOString() };
      localStorage.setItem(SAVED, JSON.stringify([row, ...savedList()]));
      return row;
    }
    return savedList();
  }
  if (base.startsWith("/saved/") && method === "DELETE") {
    const id = Number(base.split("/")[2]);
    localStorage.setItem(SAVED, JSON.stringify(savedList().filter((r) => r.id !== id)));
    return { ok: true };
  }
  if (base === "/auth/me") throw new ApiError("Accounts are not used in this version; saved analyses stay on this device.", 401);
  if (base.startsWith("/auth/")) throw new ApiError("Accounts are not used in this version; saved analyses stay on this device.", 400);
  if (base === "/meta/jobs") {
    const m = await load("/__meta");
    return { static: true, last_update: m.generated_at, data_freshness: m.data_freshness, note: m.refresh, jobs: {} };
  }
  if (base.startsWith("/meta/jobs/")) throw new ApiError("Data updates run automatically every hour on GitHub; manual jobs are not available here.", 400);
  if (method !== "GET") throw new ApiError("Not available in this version.", 400);
  return load(path);
}
