"use client";
import clsx from "clsx";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import {
  Activity, BarChart3, Bookmark, Bot, CalendarDays, Gauge, History, Layers, LayoutDashboard, LineChart, Menu, Search, Settings, Shield,
  Sparkles, Target, Trophy, User, Users, X,
} from "lucide-react";
import { Any, api } from "@/lib/api";
import { STATIC } from "@/lib/links";
import { isUnlocked } from "@/lib/static-api";
import AssistantChat from "./assistant-chat";
import { playerHref, teamHref } from "@/lib/links";

const NAV = [
  { href: "/", label: "Overview", icon: LayoutDashboard },
  { href: "/nba", label: "NBA Intelligence", icon: Activity },
  { href: "/football", label: "Football Intelligence", icon: Trophy },
  { href: "/players", label: "Player Analysis", icon: User },
  { href: "/teams", label: "Team Analysis", icon: Users },
  { href: "/matches", label: "Match Centre", icon: CalendarDays },
  { href: "/predictions", label: "AI Predictions", icon: Sparkles },
  { href: "/combo", label: "Combination Builder", icon: Layers },
  { href: "/explorer", label: "Statistical Explorer", icon: BarChart3 },
  { href: "/market", label: "Market Intelligence", icon: LineChart },
  { href: "/assistant", label: "AI Assistant", icon: Bot },
  { href: "/history", label: "Historical Performance", icon: History },
  { href: "/accuracy", label: "Model Accuracy", icon: Target },
  { href: "/saved", label: "Saved Analyses", icon: Bookmark },
  { href: "/settings", label: "Settings & Data", icon: Settings },
];

export default function Shell({ children }: { children: React.ReactNode }) {
  const path = usePathname();
  const [open, setOpen] = useState(false);
  const [chat, setChat] = useState(false);
  const router = useRouter();
  const [ready, setReady] = useState(!STATIC);
  useEffect(() => setOpen(false), [path]);
  useEffect(() => { // serverless build: nothing loads until this device has the access code
    if (!STATIC) return;
    if (path.startsWith("/gate")) { setReady(true); return; }
    isUnlocked().then((ok) => (ok ? setReady(true) : router.replace(`/gate?next=${encodeURIComponent(path + window.location.search)}`)));
  }, [path, router]);
  return (
    <div className="flex min-h-screen">
      <aside className={clsx("fixed inset-y-0 left-0 z-40 w-60 border-r border-ink-800 bg-ink-950/95 backdrop-blur transition-transform lg:translate-x-0", open ? "translate-x-0" : "-translate-x-full")}>
        <div className="flex h-14 items-center gap-2 border-b border-ink-800 px-4">
          <Gauge className="h-5 w-5 text-signal" />
          <span className="text-sm font-semibold tracking-tight">Sports Intelligence</span>
        </div>
        <nav className="space-y-0.5 p-2">
          {NAV.map(({ href, label, icon: I }) => {
            const active = href === "/" ? path === "/" : path.startsWith(href);
            return (
              <Link key={href} href={href} className={clsx("flex items-center gap-2.5 rounded-lg px-3 py-2 text-[13px] transition", active ? "bg-ink-800 text-ink-100" : "text-ink-300 hover:bg-ink-900 hover:text-ink-100")}>
                <I className={clsx("h-4 w-4", active ? "text-signal" : "text-ink-500")} /> {label}
              </Link>
            );
          })}
        </nav>
        <div className="absolute bottom-0 w-full border-t border-ink-800 p-3 text-[10.5px] leading-relaxed text-ink-500">
          <Shield className="mb-1 h-3.5 w-3.5" />
          Statistical research only. Estimates are probabilities, not certainties, and never betting advice.
        </div>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col lg:pl-60">
        <header className="sticky top-0 z-30 flex h-14 items-center gap-3 border-b border-ink-800 bg-ink-950/85 px-4 backdrop-blur">
          <button className="lg:hidden" onClick={() => setOpen(!open)} aria-label="Menu"><Menu className="h-5 w-5" /></button>
          <GlobalSearch />
        </header>
        <main className="grid-bg flex-1 px-4 py-6 md:px-8">{ready ? children : null}</main>
      </div>
      {path !== "/assistant" && (
        <>
          <button onClick={() => setChat(!chat)} aria-label="Assistant" className="fixed bottom-5 right-5 z-50 flex h-12 w-12 items-center justify-center rounded-full bg-signal text-ink-950 shadow-lg shadow-signal/20">
            {chat ? <X className="h-5 w-5" /> : <Bot className="h-5 w-5" />}
          </button>
          {chat && (
            <div className="fixed bottom-20 right-5 z-50 flex h-[540px] w-[min(420px,calc(100vw-2.5rem))] flex-col rounded-xl border border-ink-700 bg-ink-950 p-3 shadow-2xl">
              <div className="mb-2 text-xs font-semibold uppercase tracking-wider text-ink-300">AI Sports Assistant</div>
              <AssistantChat compact />
            </div>
          )}
        </>
      )}
    </div>
  );
}

function GlobalSearch() {
  const [q, setQ] = useState("");
  const [res, setRes] = useState<Any>(null);
  const router = useRouter();
  useEffect(() => {
    if (q.trim().length < 2) { setRes(null); return; }
    const t = setTimeout(() => api(`/search?q=${encodeURIComponent(q)}`).then(setRes).catch(() => setRes(null)), 220);
    return () => clearTimeout(t);
  }, [q]);
  const go = (href: string) => { setQ(""); setRes(null); router.push(href); };
  return (
    <div className="relative w-full max-w-xl">
      <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-ink-500" />
      <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search players, teams…" className="w-full rounded-lg border border-ink-800 bg-ink-900 py-2 pl-9 pr-3 text-sm outline-none focus:border-signal/50" />
      {res && (
        <div className="absolute mt-1 w-full overflow-hidden rounded-lg border border-ink-700 bg-ink-900 shadow-xl">
          {[...(res.players || []).map((p: Any) => ({ href: playerHref(p.id), t: p.name, s: `${p.sport.toUpperCase()} player` })),
            ...(res.teams || []).map((t: Any) => ({ href: teamHref(t.id), t: t.name, s: "Team" }))].slice(0, 10).map((r) => (
            <button key={r.href} onClick={() => go(r.href)} className="flex w-full items-center justify-between px-3 py-2 text-left text-sm hover:bg-ink-800">
              <span>{r.t}</span><span className="text-xs text-ink-500">{r.s}</span>
            </button>
          ))}
          {!res.players?.length && !res.teams?.length && <div className="px-3 py-2 text-sm text-ink-500">No matches</div>}
        </div>
      )}
    </div>
  );
}
