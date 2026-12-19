"use client";
import Link from "next/link";
import { Any, dt, useApi } from "@/lib/api";
import MatchList from "@/components/match-list";
import { Badge, Card, ErrorBox, Loading, PageHeader, Table } from "@/components/ui";
import { playerHref } from "@/lib/links";

export default function NBA() {
  const inj = useApi<Any[]>("/nba/injuries");
  const scr = useApi<Any[]>("/explorer/screener?stat=points&threshold=25&last_n=10&min_hits=7");
  return (
    <div className="space-y-6">
      <PageHeader title="NBA Intelligence" kicker="Regular season · play-in · playoffs" />
      <MatchList sport="nba" />
      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Scorers: 25+ points in 7 of last 10" right={<Link href="/explorer" className="text-xs text-signal hover:underline">Explorer →</Link>}>
          {scr.loading ? <Loading /> : scr.error ? <ErrorBox error={scr.error} /> : (
            <Table rows={scr.data} max={12} cols={[
              { key: "name", label: "Player", render: (r) => <Link href={playerHref(r.player_id)} className="hover:text-signal">{r.name}</Link> },
              { key: "team", label: "Team" }, { key: "hits", label: "Hits", num: true, render: (r) => `${r.hits}/${r.games}` }, { key: "average", label: "Avg", num: true },
            ]} />
          )}
        </Card>
        <Card title="Injury report (ESPN)">
          {inj.loading ? <Loading /> : inj.error ? <ErrorBox error={inj.error} /> : (
            <div className="max-h-[420px] overflow-y-auto">
              <Table rows={inj.data} cols={[
                { key: "name", label: "Player", render: (r) => <Link href={playerHref(r.player_id)} className="hover:text-signal">{r.name}</Link> },
                { key: "team", label: "Team" },
                { key: "status", label: "Status", render: (r) => <Badge tone={r.status === "Out" ? "border-rose/40 text-rose bg-rose/10" : "border-amber/40 text-amber bg-amber/10"}>{r.status}</Badge> },
                { key: "reported_at", label: "Reported", render: (r) => <span className="text-xs text-ink-500">{dt(r.reported_at)}</span> },
              ]} />
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}
