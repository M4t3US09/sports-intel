"use client";
import Link from "next/link";
import { useState } from "react";
import { Any, dt, label, matchLabel, num, probSummary, useApi } from "@/lib/api";
import { Badge, Card, ErrorBox, Loading, Note, PageHeader, Select, Stat, Table, Tabs } from "@/components/ui";
import { matchHref } from "@/lib/links";

export default function History() {
  const [source, setSource] = useState("live");
  const [sport, setSport] = useState("nba");
  const [target, setTarget] = useState("points");
  const { data, error, loading, reload } = useApi<Any[]>(`/predictions?source=${source}&status=resolved&sport=${sport}&target=${target}&limit=500`);
  const rows = data || [];
  const withVal = rows.filter((r) => r.actual != null && r.expected != null);
  const mae = withVal.length ? withVal.reduce((a, r) => a + Math.abs(r.expected - r.actual), 0) / withVal.length : null;
  const cov = withVal.filter((r) => r.interval?.[0] != null);
  const inside = cov.length ? cov.filter((r) => r.actual >= r.interval[0] && r.actual <= r.interval[1]).length / cov.length : null;
  const targets = sport === "nba" ? ["points", "rebounds", "assists", "threes_made", "pra", "total_points", "home_win"] : ["total_goals", "total_corners", "total_cards", "total_shots", "result_1x2", "btts"];
  return (
    <div className="space-y-6">
      <PageHeader title="Historical Performance" kicker="Predictions vs what happened">
        <Tabs value={source} onChange={setSource} tabs={[{ key: "live", label: "Live (pre-event)" }, { key: "backtest", label: "Walk-forward backtest" }]} />
        <Tabs value={sport} onChange={(s) => { setSport(s); setTarget(s === "nba" ? "points" : "total_goals"); }} tabs={[{ key: "nba", label: "NBA" }, { key: "football", label: "Football" }]} />
        <Select value={target} onChange={setTarget} options={targets.map((t) => ({ value: t, label: label(t) }))} />
      </PageHeader>
      {source === "backtest" && <Note>Backtest rows were generated with a strict as-of cutoff: models were refit using only data before each window, then scored on the following matches. They are labelled separately from live predictions.</Note>}
      <div className="grid grid-cols-3 gap-3 md:w-2/3">
        <Stat label="Resolved shown" value={rows.length} />
        <Stat label="MAE (shown rows)" value={num(mae, 2)} />
        <Stat label="80% interval coverage" value={inside == null ? "—" : `${(inside * 100).toFixed(0)}%`} sub="target ≈ 80%" tone={inside != null && Math.abs(inside - 0.8) < 0.06 ? "signal" : "amber"} />
      </div>
      <Card title="Resolved predictions">
        {loading ? <Loading /> : error ? <ErrorBox error={error} onRetry={reload} /> : (
          <Table rows={rows} max={200} empty={source === "live" ? "No live predictions have resolved yet for this target. They resolve automatically after the game is final and data is synced." : "No backtest rows for this target."} cols={[
            { key: "m", label: "Match", render: (r) => <Link href={matchHref(r.match.id)} className="hover:text-signal">{matchLabel(r.match)}</Link> },
            { key: "d", label: "Date", render: (r) => <span className="text-xs text-ink-500">{dt(r.match.start_time, false)}</span> },
            { key: "subject", label: "Subject", render: (r) => r.subject === "m" ? "Match" : r.subject },
            { key: "expected", label: "Expected", num: true, render: (r) => r.expected != null ? num(r.expected, 1) : probSummary(r.probabilities) },
            { key: "interval", label: "80% range", num: true, render: (r) => r.interval?.[0] != null ? `${num(r.interval[0], 0)}–${num(r.interval[1], 0)}` : "—" },
            { key: "actual", label: "Actual", num: true, render: (r) => r.actual ?? r.outcome ?? "—" },
            { key: "in", label: "", render: (r) => r.interval?.[0] != null && r.actual != null ? (r.actual >= r.interval[0] && r.actual <= r.interval[1] ? <Badge tone="border-signal/40 text-signal bg-signal/10">in range</Badge> : <Badge tone="border-rose/40 text-rose bg-rose/10">outside</Badge>) : null },
            { key: "model", label: "Model", render: (r) => <span className="text-xs text-ink-500">{r.model}</span> },
          ]} />
        )}
      </Card>
    </div>
  );
}
