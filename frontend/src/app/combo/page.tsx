"use client";
import { useEffect, useMemo, useState } from "react";
import { Layers, Plus, Sparkles, Trash2 } from "lucide-react";
import { Any, api, dt, matchLabel, pct, useApi } from "@/lib/api";
import { Badge, Button, Card, Empty, ErrorBox, Input, Loading, Note, PageHeader, Select, Stat, Tabs } from "@/components/ui";
import { STATIC } from "@/lib/links";

type Leg = Any & { _label: string };

const STATS = [
  ["points", "Points"], ["rebounds", "Rebounds"], ["assists", "Assists"], ["threes_made", "3-pointers made"], ["pra", "Pts + Reb + Ast"],
  ["pr", "Pts + Reb"], ["pa", "Pts + Ast"], ["ra", "Reb + Ast"], ["steals", "Steals"], ["blocks", "Blocks"], ["stocks", "Steals + Blocks"],
  ["turnovers", "Turnovers"],
].map(([value, label]) => ({ value, label }));

const verdictTone: Record<string, string> = {
  "Statistically solid": "border-signal/40 bg-signal/10 text-signal",
  "Balanced risk": "border-sky/40 bg-sky/10 text-sky",
  "Statistically weak": "border-amber/40 bg-amber/10 text-amber",
  "Very unlikely": "border-rose/40 bg-rose/10 text-rose",
};

function PlayerLegForm({ onAdd }: { onAdd: (l: Leg) => void }) {
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<Any[]>([]);
  const [player, setPlayer] = useState<Any>(null);
  const [stat, setStat] = useState("points");
  const [threshold, setThreshold] = useState("25");
  const [direction, setDirection] = useState("at_least");
  useEffect(() => {
    if (player || q.trim().length < 2) { setHits([]); return; }
    const t = setTimeout(() => api(`/players/search?sport=nba&limit=8&q=${encodeURIComponent(q.trim())}`).then(setHits).catch(() => setHits([])), 200);
    return () => clearTimeout(t);
  }, [q, player]);
  const statLabel = STATS.find((s) => s.value === stat)?.label.toLowerCase();
  return (
    <div className="space-y-3">
      <div className="relative">
        <Input placeholder="Search NBA player (e.g. Ja Morant)" value={player ? player.name : q} className="w-full"
          onChange={(e) => { setPlayer(null); setQ(e.target.value); }} />
        {hits.length > 0 && (
          <div className="absolute z-20 mt-1 w-full overflow-hidden rounded-lg border border-ink-700 bg-ink-900 shadow-xl">
            {hits.map((h) => (
              <button key={h.id} onClick={() => { setPlayer(h); setHits([]); }} className="block w-full px-3 py-2 text-left text-sm hover:bg-ink-800">
                {h.name} <span className="text-ink-500">{h.position}</span>
              </button>
            ))}
          </div>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Select value={stat} onChange={setStat} options={STATS} />
        <Select value={direction} onChange={setDirection} options={[{ value: "at_least", label: "or higher" }, { value: "at_most", label: "or lower" }]} />
        <Input type="number" min={0} step={1} value={threshold} onChange={(e) => setThreshold(e.target.value)} className="w-20" />
      </div>
      <Button tone="primary" disabled={!player || threshold === ""} onClick={() => onAdd({
        type: "player", player_id: player.id, stat, threshold: Number(threshold), direction,
        _label: `${player.name} ${threshold}${direction === "at_least" ? "+" : " or fewer"} ${statLabel}`,
      })}><Plus className="h-4 w-4" /> Add</Button>
    </div>
  );
}

function MatchLegForm({ onAdd }: { onAdd: (l: Leg) => void }) {
  const [sport, setSport] = useState("football");
  const { data: matches } = useApi<Any[]>(`/matches?status=scheduled&limit=200&sport=${sport}`);
  const [mid, setMid] = useState("");
  const [mk, setMk] = useState("result");
  const [pick, setPick] = useState("home");
  const [line, setLine] = useState("2.5");
  const m = matches?.find((x) => String(x.id) === mid);
  useEffect(() => { setMid(""); setMk("result"); setPick("home"); setLine(sport === "nba" ? "224.5" : "2.5"); }, [sport]);
  const upcoming = useMemo(() => (matches || []).filter((x) => new Date(x.start_time).getTime() > Date.now()), [matches]);
  const h = m?.home?.short_name || m?.home?.name || "Home", a = m?.away?.short_name || m?.away?.name || "Away";
  const picks = mk === "result"
    ? (sport === "nba" ? [["home", `${h} win`], ["away", `${a} win`]]
      : [["home", `${h} win`], ["draw", "Draw"], ["away", `${a} win`], ["home_draw", `${h} win or draw`], ["draw_away", `${a} win or draw`], ["home_away", "No draw"]])
    : mk === "total" ? [["over", "Over"], ["under", "Under"]] : [["yes", "Yes"], ["no", "No"]];
  useEffect(() => { setPick(picks[0][0]); }, [mk]); // eslint-disable-line react-hooks/exhaustive-deps
  const pickLabel = picks.find((p) => p[0] === pick)?.[1] || pick;
  const desc = mk === "result" ? pickLabel : mk === "total" ? `${h} v ${a}: ${pickLabel.toLowerCase()} ${line} ${sport === "nba" ? "points" : "goals"}`
    : `${h} v ${a}: both teams score — ${pickLabel.toLowerCase()}`;
  return (
    <div className="space-y-3">
      <Tabs tabs={[{ key: "football", label: "Football" }, { key: "nba", label: "NBA" }]} value={sport} onChange={setSport} />
      <select value={mid} onChange={(e) => setMid(e.target.value)} className="w-full rounded-lg border border-ink-700 bg-ink-900 px-2.5 py-1.5 text-sm text-ink-100 outline-none focus:border-signal/60">
        <option value="">Choose a match…</option>
        {upcoming.map((x) => <option key={x.id} value={x.id}>{dt(x.start_time)} · {matchLabel(x)} · {x.competition?.name}</option>)}
      </select>
      <div className="flex flex-wrap items-center gap-2">
        <Select value={mk} onChange={setMk} options={[{ value: "result", label: "Result" }, { value: "total", label: sport === "nba" ? "Total points" : "Total goals" },
          ...(sport === "football" ? [{ value: "btts", label: "Both teams score" }] : [])]} />
        <Select value={pick} onChange={setPick} options={picks.map(([value, label]) => ({ value, label }))} />
        {mk === "total" && <Input type="number" step={sport === "nba" ? 1 : 0.5} value={line} onChange={(e) => setLine(e.target.value)} className="w-24" />}
      </div>
      <Button tone="primary" disabled={!m} onClick={() => onAdd({
        type: "match", match_id: m.id, market: mk, pick, ...(mk === "total" ? { line: Number(line) } : {}), _label: desc,
      })}><Plus className="h-4 w-4" /> Add</Button>
    </div>
  );
}

export default function ComboPage() {
  const [tab, setTab] = useState("player");
  const [legs, setLegs] = useState<Leg[]>([]);
  const [res, setRes] = useState<Any>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function analyse(list: Leg[] = legs) {
    setBusy(true); setErr(null);
    try {
      const body = { legs: list.map(({ _label, ...l }) => l) }; // eslint-disable-line @typescript-eslint/no-unused-vars
      setRes(await api("/combo/evaluate", { method: "POST", body: JSON.stringify(body) }));
    } catch (e) { setErr((e as Error).message); setRes(null); }
    finally { setBusy(false); }
  }
  const add = (l: Leg) => { setLegs((x) => [...x, l]); setRes(null); };
  const remove = (i: number) => { setLegs((x) => x.filter((_, k) => k !== i)); setRes(null); };
  function applyAlternative(a: Any) {
    const next = legs.map((l, k) => (k === a.leg_index ? { ...a.leg, _label: a.description.split("→")[1]?.trim().replace(/[“”]/g, "") || l._label } : l));
    setLegs(next); analyse(next);
  }

  return (
    <div>
      <PageHeader title="Combination Builder" kicker="Probability that several outcomes all happen" />
      <div className="grid gap-4 lg:grid-cols-[minmax(0,380px)_1fr]">
        <div className="space-y-4">
          <Card title="Add an outcome">
            <div className="mb-3"><Tabs tabs={[{ key: "player", label: "Player stat" }, { key: "match", label: "Match" }]} value={tab} onChange={setTab} /></div>
            {tab === "player" ? <PlayerLegForm onAdd={add} /> : <MatchLegForm onAdd={add} />}
          </Card>
          <Card title={`Your combination (${legs.length})`} right={<Layers className="h-4 w-4 text-ink-500" />}>
            {!legs.length ? <Empty>Add two or more outcomes, e.g. a player reaching a points line and a team winning or drawing.</Empty> : (
              <ul className="space-y-2">
                {legs.map((l, i) => (
                  <li key={i} className="flex items-center justify-between gap-2 rounded-lg border border-ink-700/70 bg-ink-850 px-3 py-2 text-sm">
                    <span>{l._label}</span>
                    <button aria-label="Remove" onClick={() => remove(i)} className="text-ink-500 hover:text-rose"><Trash2 className="h-4 w-4" /></button>
                  </li>
                ))}
              </ul>
            )}
            <div className="mt-3"><Button tone="primary" disabled={!legs.length || busy} onClick={() => analyse()}><Sparkles className="h-4 w-4" /> {busy ? "Analysing…" : "Analyse combination"}</Button></div>
          </Card>
        </div>

        <div className="space-y-4">
          {err && <ErrorBox error={err} />}
          {busy && <Loading label="Running the models" />}
          {!res && !busy && !err && <Card><Empty>Results appear here: the combined probability, each part&apos;s probability, how they interact, and a statistical evaluation.</Empty></Card>}
          {res && !busy && <Results r={res} onUse={applyAlternative} />}
        </div>
      </div>
    </div>
  );
}

function Results({ r, onUse }: { r: Any; onUse: (a: Any) => void }) {
  const a = r.analysis;
  return (
    <>
      <Card title="Result" right={<Badge tone={verdictTone[a.verdict]}>{a.verdict}</Badge>}>
        <div className="grid gap-3 sm:grid-cols-4">
          <Stat label="Chance all happen" value={pct(r.combined_probability)} tone="signal" sub={`range ${pct(r.sensitivity_range[0], 0)}–${pct(r.sensitivity_range[1], 0)}`} />
          <Stat label="If unrelated" value={pct(r.independent_product)} sub={r.correlation_effect ? `linking ${r.correlation_effect > 0 ? "+" : ""}${pct(r.correlation_effect)}` : "no same-game link"} />
          <Stat label="Equivalent odds" value={r.fair_odds_decimal ?? "—"} sub="1 ÷ probability" />
          <Stat label="Market view" value={pct(r.market_combined_probability)} sub={r.market_combined_probability == null ? "not available for all parts" : "bookmaker, margin removed"} />
        </div>
        <p className="mt-3 text-[11px] text-ink-500">Range: how the result moves if each part&apos;s probability is off by 5 points either way.</p>
      </Card>

      <Card title={<span className="flex items-center gap-1.5"><Sparkles className="h-4 w-4 text-signal" /> Statistical evaluation</span>}>
        {r.ai_analysis && <p className="mb-3 whitespace-pre-line text-sm leading-relaxed text-ink-100">{r.ai_analysis}</p>}
        <ul className="space-y-2 text-sm leading-relaxed text-ink-300">
          {a.points.map((p: string, i: number) => <li key={i} className="flex gap-2"><span className="text-signal">•</span><span>{p}</span></li>)}
        </ul>
        {!r.ai_enabled && !STATIC && <p className="mt-3 text-[11px] text-ink-500">Written by the platform&apos;s analysis engine from the model outputs. Add an Anthropic API key in backend/.env to also get a Claude-written review.</p>}
      </Card>

      <Card title="Each part">
        <div className="space-y-2">
          {r.legs.map((l: Any) => (
            <div key={l.index} className="rounded-lg border border-ink-700/70 bg-ink-850 p-3 text-sm">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-medium">{l.label}</span>
                <span className="num text-signal">{pct(l.probability)}</span>
              </div>
              <div className="mt-1 h-1.5 overflow-hidden rounded bg-ink-800"><div className="h-full bg-signal" style={{ width: `${Math.round(l.probability * 100)}%` }} /></div>
              <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-ink-500">
                <span>{matchLabel(l.match)} · {dt(l.match.start_time)}</span>
                {l.kind === "player" && <span>Projected {l.expected} (80%: {l.interval?.[0]}–{l.interval?.[1]})</span>}
                {l.history && <span>Reached this season: {l.history.season_hits}/{l.history.season_games} · last 10: {l.history.last10_hits}/{l.history.last10_games}</span>}
                {l.market && <span>Market: {pct(l.market.probability)} ({l.market.bookmaker})</span>}
                {l.injury && <span className="text-amber">Injury report: {l.injury.status}</span>}
              </div>
            </div>
          ))}
        </div>
      </Card>

      {r.alternatives?.length > 0 && (
        <Card title="Alternatives">
          <div className="space-y-1.5">
            {r.alternatives.map((x: Any, i: number) => (
              <div key={i} className="flex flex-wrap items-center justify-between gap-2 rounded-lg px-2 py-1.5 text-sm hover:bg-ink-850">
                <span className="text-ink-300">{x.description}</span>
                <span className="flex items-center gap-3">
                  <span className={x.combined_probability > r.combined_probability ? "num text-signal" : "num text-ink-500"}>{pct(x.combined_probability)}</span>
                  {x.type === "replace" && <button onClick={() => onUse(x)} className="text-xs text-sky hover:underline">Use</button>}
                </span>
              </div>
            ))}
          </div>
        </Card>
      )}

      <Card title="How it was calculated">
        <ul className="space-y-1 text-xs text-ink-500">
          <li>Parts in different games are treated as independent and multiplied.</li>
          {r.methods.map((m: Any, i: number) => (
            <li key={i}>Same-game parts (match {m.match_id}): {m.method}
              {m.correlations?.map((c: Any, k: number) => <span key={k} className="block pl-3">{c.between.join(" ↔ ")}: correlation {c.correlation} from {c.shared_games} past games</span>)}
            </li>
          ))}
        </ul>
        <div className="mt-3"><Note>{r.disclaimer}</Note></div>
      </Card>
    </>
  );
}
