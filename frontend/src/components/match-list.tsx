"use client";
import Link from "next/link";
import { useState } from "react";
import { Any, dt, useApi } from "@/lib/api";
import { Badge, Card, ErrorBox, Loading, Select, Table, Tabs, TeamChip } from "./ui";
import { matchHref } from "@/lib/links";

export const FOOTBALL_COMPS = [
  { value: "", label: "All football" }, { value: "por.1", label: "Liga Portugal Betclic" }, { value: "eng.1", label: "Premier League" },
  { value: "esp.1", label: "La Liga" }, { value: "ger.1", label: "Bundesliga" }, { value: "ita.1", label: "Serie A" },
  { value: "fra.1", label: "Ligue 1" }, { value: "uefa.champions", label: "Champions League" }, { value: "uefa.europa", label: "Europa League" },
  { value: "uefa.europa.conf", label: "Conference League" },
];

export default function MatchList({ sport, fixedComp }: { sport?: string; fixedComp?: string }) {
  const [status, setStatus] = useState("scheduled");
  const [comp, setComp] = useState(fixedComp || "");
  const qs = new URLSearchParams({ status, limit: "150", ...(sport ? { sport } : {}), ...(comp ? { competition: comp } : {}) });
  const { data, error, loading, reload } = useApi<Any[]>(`/matches?${qs}`);
  return (
    <Card title={status === "scheduled" ? "Fixtures" : "Results"} right={
      <div className="flex gap-2">
        {sport === "football" && !fixedComp && <Select value={comp} onChange={setComp} options={FOOTBALL_COMPS} />}
        <Tabs value={status} onChange={setStatus} tabs={[{ key: "scheduled", label: "Upcoming" }, { key: "final", label: "Results" }]} />
      </div>
    }>
      {loading ? <Loading /> : error ? <ErrorBox error={error} onRetry={reload} /> : (
        <Table rows={data} empty="No matches for this filter." cols={[
          { key: "start_time", label: "Date", render: (m) => <span className="num text-xs text-ink-300">{dt(m.start_time)}</span> },
          { key: "comp", label: "Competition", render: (m) => <span className="text-xs text-ink-500">{m.competition.name}{m.season_type !== "regular" ? ` · ${m.season_type}` : ""}</span> },
          { key: "home", label: "Home", render: (m) => <TeamChip t={m.home} /> },
          { key: "score", label: "", render: (m) => m.status === "final" ? <span className="num font-semibold">{m.home_score}–{m.away_score}</span> : <span className="text-ink-500">v</span> },
          { key: "away", label: "Away", render: (m) => <TeamChip t={m.away} /> },
          { key: "go", label: "", render: (m) => <Link href={matchHref(m.id)} className="text-xs text-signal hover:underline">{m.status === "final" ? "Review" : "Analyse"} →</Link> },
          { key: "st", label: "", render: (m) => m.status !== "final" && m.status !== "scheduled" ? <Badge>{m.status}</Badge> : null },
        ]} />
      )}
    </Card>
  );
}
