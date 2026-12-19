"use client";
import Link from "next/link";
import { useState } from "react";
import { Any, dt, label, num, pct, useApi } from "@/lib/api";
import { PmfChart } from "@/components/charts";
import MarketTable from "@/components/market-table";
import SaveButton from "@/components/save-button";
import {
  Badge, Card, Confidence, Empty, ErrorBox, Factors, Loading, ModelMeta, Note, PageHeader, ProbBar, Stat, Table, Tabs, TeamChip, ThresholdTable,
} from "@/components/ui";
import { matchHref, playerHref } from "@/lib/links";

export default function MatchView({ id }: { id: string }) {
  const { data, error, loading, reload } = useApi(`/matches/${id}`);
  if (loading) return <Loading label="Running models" />;
  if (error) return <ErrorBox error={error} onRetry={reload} />;
  if (!data) return null;
  const m = data.match;
  return (
    <div className="space-y-6">
      <PageHeader title={m.sport === "nba" ? `${m.away.name} @ ${m.home.name}` : `${m.home.name} v ${m.away.name}`} kicker={`${m.competition.name} · ${dt(m.start_time)}${m.venue ? ` · ${m.venue}` : ""}`}>
        {m.status === "final" && <Badge tone="border-signal/40 text-signal bg-signal/10">Final {m.home_score}–{m.away_score}</Badge>}
        <SaveButton title={`Match: ${m.home.name} v ${m.away.name}`} kind="match_projection" payload={{ match_id: m.id, href: matchHref(m.id) }} />
      </PageHeader>
      <ModelMeta model={data.projection?.model} freshness={data.data_freshness} generated={data.generated_at} />
      {m.sport === "nba" ? <NBAMatch d={data} /> : <FootballMatch d={data} />}
      <div className="grid gap-6 lg:grid-cols-2">
        <FormCard d={data} />
        <Card title="Head to head (in database)">
          <Table rows={data.h2h?.matches} empty="No previous meetings in the ingested seasons." cols={[
            { key: "date", label: "Date", render: (r) => dt(r.date, false) }, { key: "competition", label: "Comp" },
            { key: "res", label: `${m.home.abbreviation || m.home.name}`, num: true, render: (r) => `${r.for}–${r.against}` },
            { key: "home", label: "Venue", render: (r) => (r.home ? "home" : "away") },
          ]} />
        </Card>
      </div>
      <Card title="Market intelligence (informational)"><MarketTable market={data.market} /></Card>
      {data.stored_predictions?.length > 0 && (
        <Card title="Pre-event predictions vs outcome">
          <Table rows={data.stored_predictions} cols={[
            { key: "target", label: "Target", render: (r) => label(r.target) }, { key: "source", label: "Source" },
            { key: "expected_value", label: "Expected", num: true }, { key: "actual_value", label: "Actual", num: true },
            { key: "actual_outcome", label: "Outcome" },
          ]} />
        </Card>
      )}
    </div>
  );
}

function NBAMatch({ d }: { d: Any }) {
  const p = d.projection, m = d.match;
  return (
    <>
      <div className="grid gap-3 md:grid-cols-4">
        <Stat label={`${m.home.abbreviation} win`} value={pct(p.probabilities.home)} tone="signal" />
        <Stat label={`${m.away.abbreviation} win`} value={pct(p.probabilities.away)} />
        <Stat label="Expected margin (home)" value={num(p.expected_margin, 1)} sub={`80%: ${num(p.margin_interval_80[0], 0)} to ${num(p.margin_interval_80[1], 0)}`} />
        <Stat label="Expected total" value={num(p.expected_total, 1)} sub={`80%: ${num(p.total_interval_80[0], 0)}–${num(p.total_interval_80[1], 0)}`} />
      </div>
      <div className="grid gap-6 lg:grid-cols-3">
        <Card title="Win probability" right={<Confidence c={p.confidence} />}>
          <ProbBar items={[{ label: m.home.abbreviation, p: p.probabilities.home }, { label: m.away.abbreviation, p: p.probabilities.away, tone: "bg-sky" }]} />
          <div className="mt-4 grid grid-cols-2 gap-2 text-xs text-ink-500">
            <div>Projected {m.home.abbreviation} <span className="num text-ink-100">{num(p.home_points, 1)}</span></div>
            <div>Projected {m.away.abbreviation} <span className="num text-ink-100">{num(p.away_points, 1)}</span></div>
            <div>Net rating {m.home.abbreviation} <span className="num text-ink-100">{num(p.ratings.home.net, 1)}</span></div>
            <div>Net rating {m.away.abbreviation} <span className="num text-ink-100">{num(p.ratings.away.net, 1)}</span></div>
          </div>
        </Card>
        <Card title="Total points thresholds">
          <Table rows={Object.entries(p.total_over).map(([k, v]) => ({ k, v }))} cols={[{ key: "k", label: "Over" }, { key: "v", label: "Model prob.", num: true, render: (r) => pct(r.v) }]} />
        </Card>
        <Card title="Why the model leans this way"><Factors factors={p.factors.map((f: Any) => ({ ...f, pct: null, label: `${f.label} (${f.effect > 0 ? "+" : ""}${num(f.effect, 1)} pts)` }))} /></Card>
      </div>
      {d.players ? <PlayersTable rows={d.players} m={m} /> : d.player_box ? (
        <Card title="Box score">
          <Table rows={d.player_box} cols={["name", "minutes", "points", "rebounds", "assists", "threes_made", "steals", "blocks", "turnovers", "plus_minus"].map((k) => ({ key: k, label: label(k), num: k !== "name", render: k === "name" ? (r: Any) => <Link className="hover:text-signal" href={playerHref(r.player_id)}>{r.name}</Link> : undefined }))} />
        </Card>
      ) : d.players_error ? <Note tone="warn">Player projections unavailable: {d.players_error}</Note> : null}
    </>
  );
}

function PlayersTable({ rows, m }: { rows: Any[]; m: Any }) {
  const [team, setTeam] = useState("all");
  const r = team === "all" ? rows : rows.filter((x) => String(x.team_id) === team);
  return (
    <Card title="Player projections" right={<Tabs value={team} onChange={setTeam} tabs={[{ key: "all", label: "All" }, { key: String(m.home.id), label: m.home.abbreviation }, { key: String(m.away.id), label: m.away.abbreviation }]} />}>
      <Table rows={r} cols={[
        { key: "name", label: "Player", render: (x) => <Link href={playerHref(x.player_id)} className="hover:text-signal">{x.name}</Link> },
        { key: "injury", label: "", render: (x) => x.injury ? <Badge tone="border-amber/40 text-amber bg-amber/10">{x.injury.status}</Badge> : null },
        { key: "minutes", label: "Min", num: true }, { key: "points", label: "Pts", num: true },
        { key: "pi", label: "Pts 80%", num: true, render: (x) => `${x.points_interval[0]}–${x.points_interval[1]}` },
        { key: "rebounds", label: "Reb", num: true }, { key: "assists", label: "Ast", num: true }, { key: "threes_made", label: "3PM", num: true },
        { key: "pra", label: "PRA", num: true }, { key: "confidence", label: "Conf." },
      ]} />
      <div className="mt-2 text-xs text-ink-500">Expected values from the ensemble model (structural per-minute rates × minutes × opponent × context, plus gradient boosting). Open a player for full distributions and thresholds.</div>
    </Card>
  );
}

const FB_STATS = ["goals", "corners", "shots", "shots_on_target", "cards", "fouls", "offsides", "saves", "tackles", "passes"];

function FootballMatch({ d }: { d: Any }) {
  const [stat, setStat] = useState("corners");
  const p = d.projection, m = d.match;
  if (!p) return <Note tone="warn">{d.projection_unavailable || "Projection unavailable."}</Note>;
  const g = p.goals;
  const st = p.stats[stat];
  return (
    <>
      <div className="grid gap-3 md:grid-cols-5">
        <Stat label="Home win" value={pct(g.home)} tone="signal" />
        <Stat label="Draw" value={pct(g.draw)} />
        <Stat label="Away win" value={pct(g.away)} />
        <Stat label="Expected goals (model)" value={`${num(g.home_expected, 2)} – ${num(g.away_expected, 2)}`} sub="Poisson scoring rates, not shot xG" />
        <Stat label="Both teams score" value={pct(g.btts)} sub={`Clean sheet H ${pct(g.home_clean_sheet, 0)} · A ${pct(g.away_clean_sheet, 0)}`} />
      </div>
      <div className="grid gap-6 lg:grid-cols-3">
        <Card title="1X2" right={<Confidence c={p.confidence} />}>
          <ProbBar items={[{ label: "Home", p: g.home }, { label: "Draw", p: g.draw }, { label: "Away", p: g.away }]} />
          <div className="mt-4 text-xs text-ink-500">Most likely scores</div>
          <div className="mt-1 flex flex-wrap gap-1.5">{g.top_scores.map((s: Any) => <Badge key={s.score}>{s.score} · {pct(s.p)}</Badge>)}</div>
          <div className="mt-3 text-xs text-ink-500">Sample: {p.sample.home_games} / {p.sample.away_games} matches · rest {p.rest_days.home}d / {p.rest_days.away}d</div>
        </Card>
        <Card title="Total goals">
          <ThresholdTable probs={g.total_goals} />
          <div className="mt-2 text-xs text-ink-500">Expected {num(g.expected_total, 2)} · 80% {g.total_interval_80.join("–")}</div>
        </Card>
        <Card title="Goals factors"><Factors factors={p.factors.goals} /></Card>
      </div>
      <Card title="Match statistics projections" right={
        <div className="flex flex-wrap gap-1">{FB_STATS.map((s) => <button key={s} onClick={() => setStat(s)} className={`rounded-md px-2 py-0.5 text-xs ${stat === s ? "bg-ink-700 text-ink-100" : "text-ink-500 hover:text-ink-300"}`}>{label(s)}</button>)}</div>
      }>
        {st ? (
          <div className="grid gap-6 lg:grid-cols-3">
            {(["home", "away", "total"] as const).map((side) => st[side] && (
              <div key={side}>
                <div className="mb-1 flex items-baseline justify-between">
                  <span className="text-sm">{side === "home" ? m.home.name : side === "away" ? m.away.name : "Match total"}</span>
                  <span className="num text-lg text-signal">{num(st[side].expected, 2)}</span>
                </div>
                <div className="mb-2 text-xs text-ink-500">80% range {st[side].interval?.join("–")}</div>
                <ThresholdTable probs={st[side].probabilities} />
              </div>
            ))}
          </div>
        ) : <Empty>Not available</Empty>}
        {p.factors[stat] && <div className="mt-4 max-w-xl"><Factors factors={p.factors[stat]} /></div>}
        <div className="mt-3 space-y-2"><Note>{p.xg_note}</Note>{stat === "cards" && <Note>{p.referee_note}</Note>}</div>
        <div className="mt-3 text-xs text-ink-500">Possession: {num(p.stats.possession?.home?.expected, 1)}% – {num(p.stats.possession?.away?.expected, 1)}% (ridge regression)</div>
      </Card>
    </>
  );
}

function FormCard({ d }: { d: Any }) {
  const m = d.match;
  return (
    <Card title="Recent form">
      {(["home", "away"] as const).map((s) => {
        const f = d.form?.[s];
        return (
          <div key={s} className="mb-3">
            <div className="mb-1 flex items-center justify-between text-sm"><TeamChip t={m[s]} /><span className="text-xs text-ink-500">avg {num(f?.avg_for, 1)} for · {num(f?.avg_against, 1)} against</span></div>
            <div className="flex gap-1">{(f?.results || []).map((r: Any, i: number) => (
              <span key={i} title={`${r.date?.slice(0, 10)} vs ${r.opponent} ${r.for}-${r.against}`} className={`num flex h-6 w-6 items-center justify-center rounded text-[10px] font-semibold ${r.result === "W" ? "bg-signal/20 text-signal" : r.result === "L" ? "bg-rose/20 text-rose" : "bg-ink-700 text-ink-300"}`}>{r.result}</span>
            ))}</div>
          </div>
        );
      })}
    </Card>
  );
}
