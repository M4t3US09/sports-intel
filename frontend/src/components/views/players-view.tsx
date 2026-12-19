"use client";
import Link from "next/link";
import { useState } from "react";
import { Any, dt, label, matchLabel, num, useApi } from "@/lib/api";
import { GameLog, PmfChart } from "@/components/charts";
import SaveButton from "@/components/save-button";
import {
  Badge, Card, Confidence, Empty, ErrorBox, Factors, Loading, ModelMeta, Note, PageHeader, Stat, Table, ThresholdTable,
} from "@/components/ui";
import { matchHref, playerHref } from "@/lib/links";

const STATS = ["points", "rebounds", "assists", "threes_made", "steals", "blocks", "turnovers", "fgm", "ftm", "pra", "pr", "pa", "ra", "stocks"];
const SHORT: Record<string, string> = { points: "PTS", rebounds: "REB", assists: "AST", threes_made: "3PM", steals: "STL", blocks: "BLK", turnovers: "TOV", fgm: "FGM", ftm: "FTM", pra: "PRA", pr: "P+R", pa: "P+A", ra: "R+A", stocks: "STL+BLK" };

export default function PlayerView({ id }: { id: string }) {
  const prof = useApi(`/players/${id}`);
  if (prof.loading) return <Loading label="Loading player" />;
  if (prof.error) return <ErrorBox error={prof.error} onRetry={prof.reload} />;
  const d = prof.data;
  if (!d) return null;
  return d.sport === "nba" ? <NBAPlayer d={d} id={id} /> : <FootballPlayer d={d} />;
}

function NBAPlayer({ d, id }: { d: Any; id: string }) {
  const proj = useApi(`/players/${id}/projection`);
  const [stat, setStat] = useState("points");
  const p = d.player;
  if (!d.windows) return <><PageHeader title={p.name} kicker="NBA player" /><Empty>{d.message}</Empty></>;
  const pr = proj.data?.projection;
  const s = pr?.projections?.[stat];
  const w = d.windows;
  return (
    <div className="space-y-6">
      <PageHeader title={p.name} kicker={`NBA · ${p.team?.name || "Free agent"} · ${p.position || ""} ${p.jersey ? `#${p.jersey}` : ""}`}>
        {d.injury && <Badge tone="border-amber/40 text-amber bg-amber/10">{d.injury.status}: {d.injury.detail?.slice(0, 60)}</Badge>}
        <SaveButton title={`Player: ${p.name} ${stat}`} kind="player_projection" payload={{ player_id: p.id, stat, href: playerHref(p.id) }} />
      </PageHeader>
      <div className="flex flex-wrap gap-1">
        {STATS.map((k) => <button key={k} onClick={() => setStat(k)} className={`rounded-md px-2.5 py-1 text-xs font-medium ${stat === k ? "bg-signal text-ink-950" : "border border-ink-700 text-ink-300 hover:text-ink-100"}`}>{SHORT[k]}</button>)}
      </div>

      <Card title={proj.data?.match ? `Next game: ${matchLabel(proj.data.match)} · ${dt(proj.data.match.start_time)}` : "Next game"} right={s && <Confidence c={s.confidence} />}>
        {proj.loading ? <Loading label="Projecting" /> : proj.error ? <ErrorBox error={proj.error} /> : !pr ? <Empty>{proj.data?.message}</Empty> : (
          <div className="space-y-4">
            <div className="grid gap-3 md:grid-cols-5">
              <Stat label={`Projected ${SHORT[stat]}`} value={num(s.expected, 1)} sub={`80% range ${s.interval[0]}–${s.interval[1]}`} tone="signal" />
              <Stat label="Season avg" value={num(s.season_avg, 1)} sub={s.season_avg ? `${s.expected >= s.season_avg ? "+" : ""}${num(s.expected - s.season_avg, 1)} vs projection` : undefined} />
              <Stat label="Last 10 avg" value={num(s.last10_avg, 1)} />
              <Stat label="Projected minutes" value={num(pr.minutes_projection, 1)} sub={pr.back_to_back ? "back-to-back" : `${pr.rest_days} rest days`} />
              <Stat label="Spread (sd)" value={num(s.std, 1)} sub={s.distribution?.replace(/_/g, " ")} />
            </div>
            <div className="grid gap-6 lg:grid-cols-3">
              <div className="lg:col-span-2">
                <div className="mb-1 text-xs text-ink-500">Probability distribution (green = 80% interval)</div>
                <PmfChart pmf={s.pmf} interval={s.interval} avg={s.season_avg} />
              </div>
              <div>
                <div className="mb-2 text-xs text-ink-500">Why {s.expected >= (s.season_avg ?? 0) ? "above" : "below"} the season average</div>
                <Factors factors={s.factors} />
              </div>
            </div>
            <ThresholdTable probs={s.probabilities} hit={s.hit_rates} />
            {s.teammate_adjustment?.length > 0 && <Note>Teammate availability: {s.teammate_adjustment.map((t: Any) => t.note || t.name).join("; ")}</Note>}
            <ModelMeta model={pr.model} freshness={pr.data_freshness} generated={pr.generated_at} />
          </div>
        )}
      </Card>

      <div className="grid gap-6 lg:grid-cols-3">
        <Card title={`${SHORT[stat]} game log`} className="lg:col-span-2">
          <GameLog games={d.games.slice(-30)} stat={stat} projection={s?.expected} avg={w.season?.[stat]} />
        </Card>
        <Card title="Role & usage">
          <div className="grid grid-cols-2 gap-2">
            <Stat label="Min (last 5)" value={num(d.role.minutes_last5, 1)} sub={`season ${num(d.role.minutes_season, 1)}`} />
            <Stat label="Usage % (L10)" value={num(d.role.usage_rate_last10, 1)} sub={`season ${num(d.role.usage_rate_season, 1)}`} />
            <Stat label="Starts (last 5)" value={`${Math.round(d.role.starter_share_last5 * 100)}%`} />
            <Stat label="Consistency (cv)" value={num(d.consistency?.[stat]?.cv, 2)} sub={d.consistency?.[stat] ? `p10 ${d.consistency[stat].p10} · p90 ${d.consistency[stat].p90}` : "lower is steadier"} />
          </div>
          {d.trend?.[stat] && <div className="mt-3 text-xs text-ink-500">Last-10 slope {num(d.trend[stat].slope_per_game, 2)}/game (p={d.trend[stat].p_value}); descriptive only.</div>}
        </Card>
      </div>

      <Card title="Averages by window and split">
        <Table rows={[...Object.entries(w).map(([k, v]: Any) => ({ k: label(k), ...v })), ...Object.entries(d.splits).map(([k, v]: Any) => ({ k: label(k), ...v }))]}
          cols={[{ key: "k", label: "Window / split" }, { key: "games", label: "G", num: true }, { key: "minutes", label: "MIN", num: true },
            ...["points", "rebounds", "assists", "threes_made", "steals", "blocks", "turnovers", "pra"].map((k) => ({ key: k, label: SHORT[k], num: true }))]} />
        <div className="mt-2 text-xs text-ink-500">Defence tiers use the pre-game opponent points-allowed factor (terciles of this season&apos;s opponents).</div>
      </Card>

      <Card title="Recent games">
        <Table rows={[...d.games].reverse().slice(0, 20)} cols={[
          { key: "date", label: "Date", render: (g) => <Link href={matchHref(g.match_id)} className="hover:text-signal">{g.date.slice(0, 10)}</Link> },
          { key: "opponent", label: "Opp", render: (g) => `${g.home ? "vs" : "@"} ${g.opponent}` }, { key: "minutes", label: "MIN", num: true },
          ...["points", "rebounds", "assists", "threes_made", "steals", "blocks", "turnovers", "pra", "plus_minus"].map((k) => ({ key: k, label: SHORT[k] || "+/-", num: true })),
        ]} />
      </Card>
    </div>
  );
}

function FootballPlayer({ d }: { d: Any }) {
  const p = d.player;
  return (
    <div className="space-y-6">
      <PageHeader title={p.name} kicker={`Football · ${p.team?.name || ""} · ${p.position || ""}`} />
      <Note>Football player projections are not modelled (per-player event data is sparse in the provider feed). Recorded match statistics are shown below; xG/xA are not available from the configured provider.</Note>
      <div className="text-xs text-ink-500">{d.appearances} appearances · {d.starts} starts. {d.note}</div>
      {d.per_game && <div className="grid grid-cols-2 gap-3 md:grid-cols-5">{Object.entries(d.per_game).slice(0, 12).map(([k, v]: Any) => <Stat key={k} label={`${label(k)} / app.`} sub={`total ${d.totals?.[k] ?? "—"}`} value={typeof v === "number" ? num(v, 2) : String(v)} />)}</div>}
      <Card title="Match log">
        <Table rows={d.games || d.matches} cols={Object.keys((d.games || d.matches || [{}])[0] || {}).filter((k) => !k.endsWith("_id")).slice(0, 12).map((k) => ({ key: k, label: label(k) }))} />
      </Card>
    </div>
  );
}
