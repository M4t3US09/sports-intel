"use client";
import Link from "next/link";
import { useState } from "react";
import { Any, dt, label, matchLabel, num, probSummary, useApi } from "@/lib/api";
import { Badge, Card, ErrorBox, Loading, Note, PageHeader, Select, Table, Tabs } from "@/components/ui";
import { matchHref } from "@/lib/links";

const TARGETS = [
  { value: "", label: "All targets" }, { value: "home_win", label: "NBA moneyline" }, { value: "total_points", label: "NBA total points" },
  { value: "points", label: "Player points" }, { value: "rebounds", label: "Player rebounds" }, { value: "assists", label: "Player assists" },
  { value: "pra", label: "Player PRA" }, { value: "result_1x2", label: "Football 1X2" }, { value: "total_goals", label: "Football goals" },
  { value: "total_corners", label: "Football corners" }, { value: "total_cards", label: "Football cards" }, { value: "btts", label: "BTTS" },
];


export default function Predictions() {
  const [sport, setSport] = useState("nba");
  const [target, setTarget] = useState("");
  const { data, error, loading, reload } = useApi<Any[]>(`/predictions?source=live&status=pending&sport=${sport}${target ? `&target=${target}` : ""}&limit=400`);
  return (
    <div className="space-y-6">
      <PageHeader title="AI Predictions" kicker="Stored before each event">
        <Tabs value={sport} onChange={setSport} tabs={[{ key: "nba", label: "NBA" }, { key: "football", label: "Football" }]} />
        <Select value={target} onChange={setTarget} options={TARGETS} />
      </PageHeader>
      <Note>Each row is frozen at creation time (as-of timestamp, model version, data freshness) and scored automatically after the event in Historical Performance and the Accuracy Centre. Probabilities are model estimates, not certainties.</Note>
      <Card title="Pending predictions">
        {loading ? <Loading /> : error ? <ErrorBox error={error} onRetry={reload} /> : (
          <Table rows={data} empty="No pending live predictions. An admin can run the 'predict' job in Settings." cols={[
            { key: "m", label: "Match", render: (r) => <Link href={matchHref(r.match.id)} className="hover:text-signal">{matchLabel(r.match)}</Link> },
            { key: "t", label: "Start", render: (r) => <span className="text-xs text-ink-500">{dt(r.match.start_time)}</span> },
            { key: "subject", label: "Subject", render: (r) => r.subject === "m" ? "Match" : r.subject },
            { key: "target", label: "Target", render: (r) => label(r.target) },
            { key: "expected", label: "Expected", num: true, render: (r) => num(r.expected, 2) },
            { key: "interval", label: "80% range", num: true, render: (r) => r.interval?.[0] != null ? `${num(r.interval[0], 0)}–${num(r.interval[1], 0)}` : "—" },
            { key: "p", label: "Probabilities", render: (r) => <span className="num text-xs">{probSummary(r.probabilities)}</span> },
            { key: "confidence", label: "Conf.", render: (r) => r.confidence ? <Badge>{r.confidence}</Badge> : "—" },
            { key: "model", label: "Model", render: (r) => <span className="text-xs text-ink-500">{r.model}</span> },
          ]} />
        )}
      </Card>
    </div>
  );
}
