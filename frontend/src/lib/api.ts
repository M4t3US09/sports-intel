"use client";
import { useCallback, useEffect, useState } from "react";
import { STATIC } from "./links";
import { staticApi } from "./static-api";

/* eslint-disable @typescript-eslint/no-explicit-any */
export type Any = any;

export function getToken(): string | null {
  if (STATIC) return "device"; // serverless build: no accounts, saved analyses are kept on this device
  return typeof window === "undefined" ? null : localStorage.getItem("si_token");
}

export async function api<T = Any>(path: string, init?: RequestInit): Promise<T> {
  if (STATIC) return staticApi(path, init) as Promise<T>; // serverless build: pre-computed data + in-browser features
  const t = getToken();
  const r = await fetch(`/api${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...(t ? { Authorization: `Bearer ${t}` } : {}), ...(init?.headers || {}) },
  });
  if (!r.ok) {
    let detail: Any;
    try { detail = (await r.json()).detail; } catch { /* non-JSON */ }
    throw new Error(typeof detail === "string" ? detail : r.status === 500 || r.status === 502 ? "Backend unavailable or failed (is the API running on :8000?)" : `HTTP ${r.status}`);
  }
  return r.json();
}

export function useApi<T = Any>(path: string | null) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState<boolean>(!!path);
  const load = useCallback(() => {
    if (!path) return;
    setLoading(true); setError(null);
    api<T>(path).then(setData).catch((e) => setError(e.message)).finally(() => setLoading(false));
  }, [path]);
  useEffect(() => { load(); }, [load]);
  return { data, error, loading, reload: load };
}

export const pct = (p: number | null | undefined, d = 1) => (p == null ? "—" : `${(p * 100).toFixed(d)}%`);
export const num = (x: number | null | undefined, d = 1) => (x == null || Number.isNaN(x) ? "—" : Number(x).toFixed(d));
export const dt = (s?: string | null, withTime = true) => {
  if (!s) return "—";
  const d = new Date(s.endsWith("Z") || s.includes("+") ? s : s + "Z");
  return d.toLocaleString(undefined, withTime ? { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" } : { month: "short", day: "numeric", year: "numeric" });
};
export const ago = (s?: string | null) => {
  if (!s) return "unknown";
  const ms = Date.now() - new Date(s.endsWith("Z") ? s : s + "Z").getTime();
  const h = ms / 36e5;
  return h < 1 ? `${Math.max(1, Math.round(ms / 6e4))} min ago` : h < 48 ? `${Math.round(h)} h ago` : `${Math.round(h / 24)} d ago`;
};
export function probSummary(p: Any) {
  const e = Object.entries((p || {}) as Record<string, number>);
  return e.length ? e.slice(0, 3).map(([k, v]) => `${k} ${pct(v, 0)}`).join(" · ") : "—";
}
export const label =(s: string) => s.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
export const matchLabel = (m: Any) => (m?.sport === "nba" ? `${m.away?.abbreviation || m.away?.name} @ ${m.home?.abbreviation || m.home?.name}` : `${m?.home?.name} v ${m?.away?.name}`);
