"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { Eye, EyeOff } from "lucide-react";
import { Any, dt, label, matchLabel, num, pct, useApi } from "@/lib/api";
import { Badge, Card, Empty, ErrorBox, Freshness, Loading, Note, PageHeader, ProbBar, Stat, Table } from "@/components/ui";
import { matchHref, playerHref, teamHref } from "@/lib/links";

const WIDGETS = [
  { key: "upcoming", label: "Upcoming matches" },
  { key: "accuracy", label: "Model accuracy" },
  { key: "discoveries", label: "Discoveries" },
];

export default function Overview() {
  const { data, error, loading, reload } = useApi("/overview");
  const [hidden, setHidden] = useState<string[]>([]);
  useEffect(() => { setHidden(JSON.parse(localStorage.getItem("si_hidden_widgets") || "[]")); }, []);
  const toggle = (k: string) => {
    const n = hidden.includes(k) ? hidden.filter((x) => x !== k) : [...hidden, k];
    setHidden(n); localStorage.setItem("si_hidden_widgets", JSON.stringify(n));
  };
  if (loading && !data) return <Loading label="Building overview" />;
  if (error) return <ErrorBox error={error} onRetry={reload} />;
  if (!data) return null;
  const c = data.counts;
  return (
    <div className="space-y-6">
      <PageHeader title="Overview" kicker="Dashboard">
        <Freshness at={data.data_freshness?.nba} />
        {WIDGETS.map((w) => (
          <button key={w.key} onClick={() => toggle(w.key)} className="flex items-center gap-1 rounded-md border border-ink-700 px-2 py-1 text-[11px] text-ink-300 hover:text-ink-100">
            {hidden.includes(w.key) ? <EyeOff className="h-3 w-3" /> : <Eye className="h-3 w-3" />} {w.label}
          </button>
        ))}
      </PageHeader>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
        <Stat label="NBA games" value={c.final_matches?.nba ?? 0} sub="final, in database" />
        <Stat label="Football matches" value={c.final_matches?.football ?? 0} sub="9 competitions" />
        <Stat label="Player box scores" value={c.player_games?.toLocaleString()} />
        <Stat label="Live predictions" value={c.live_predictions?.toLocaleString()} sub={`${c.resolved_live} resolved`} tone="signal" />
        <Stat label="Current injuries" value={c.current_injuries} sub="NBA, ESPN feed" tone="amber" />
      </div>

      {!hidden.includes("upcoming") && (
        <Card title="Next 48 hours" right={<Link href="/matches" className="text-xs text-signal hover:underline">Match Centre →</Link>}>
          {!data.upcoming.length ? <Empty>No scheduled matches in the next 48 hours.</Empty> : (
            <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
              {data.upcoming.map((m: Any) => <MatchCard key={m.id} m={m} />)}
            </div>
          )}
        </Card>
      )}

      <div className="grid gap-6 lg:grid-cols-2">
        {!hidden.includes("accuracy") && (
          <Card title="Model accuracy (resolved predictions)" right={<Link href="/accuracy" className="text-xs text-signal hover:underline">Accuracy Centre →</Link>}>
            {!data.accuracy.length ? (
              <Note>No live predictions have resolved yet. Live predictions are stored before tip-off/kick-off and scored after the event. Backtest results are in the Accuracy Centre.</Note>
            ) : (
              <Table rows={data.accuracy.map((g: Any) => ({ ...g, m: g.models.find((x: Any) => !x.baseline) }))} cols={[
                { key: "target", label: "Target", render: (r) => `${r.sport.toUpperCase()} · ${label(r.target)}` },
                { key: "n", label: "n", num: true, render: (r) => r.m?.n },
                { key: "mae", label: "MAE / Brier", num: true, render: (r) => num(r.m?.mae ?? r.m?.brier, 3) },
              ]} />
            )}
          </Card>
        )}
        {!hidden.includes("discoveries") && (
          <Card title="Statistical discoveries" right={<Link href="/explorer" className="text-xs text-signal hover:underline">Explorer →</Link>}>
            <div className="space-y-3">
              {data.discoveries.map((d: Any) => (
                <div key={d.kind}>
                  <div className="text-sm font-medium">{d.title}</div>
                  <div className="text-xs text-ink-500">{d.criteria}</div>
                  <div className="mt-1 flex flex-wrap gap-1.5">
                    {d.items.slice(0, 5).map((it: Any, i: number) => (
                      <Link key={i} href={it.player_id ? playerHref(it.player_id) : teamHref(it.team_id)}><Badge>{it.name} {it.change_pct != null ? `${it.change_pct > 0 ? "+" : ""}${it.change_pct}%` : it.cv != null ? `cv ${it.cv}` : ""}</Badge></Link>
                    ))}
                  </div>
                </div>
              ))}
              <Note>Descriptive patterns from recorded data. They are not claimed to be predictive unless validated in the Accuracy Centre.</Note>
            </div>
          </Card>
        )}
      </div>
    </div>
  );
}

function MatchCard({ m }: { m: Any }) {
  const r = m.predictions?.home_win || m.predictions?.result_1x2;
  const tot = m.predictions?.total_points || m.predictions?.total_goals;
  const p = r?.probabilities || {};
  return (
    <Link href={matchHref(m.id)} className="block rounded-lg border border-ink-700/70 bg-ink-850 p-3 transition hover:border-signal/40">
      <div className="mb-2 flex items-center justify-between text-[11px] text-ink-500">
        <span>{m.competition.name}</span><span>{dt(m.start_time)}</span>
      </div>
      <div className="mb-2 text-sm font-medium">{matchLabel(m)}</div>
      {r ? (
        <ProbBar items={m.sport === "nba" ? [{ label: m.home.abbreviation, p: p.home }, { label: m.away.abbreviation, p: p.away, tone: "bg-sky" }]
          : [{ label: "Home", p: p.home }, { label: "Draw", p: p.draw }, { label: "Away", p: p.away }]} />
      ) : <div className="text-xs text-ink-500">Open for model estimate</div>}
      {tot?.expected != null && <div className="mt-2 text-xs text-ink-500">Expected total <span className="num text-ink-100">{num(tot.expected, 1)}</span> · {r?.confidence || "—"} confidence</div>}
    </Link>
  );
}
