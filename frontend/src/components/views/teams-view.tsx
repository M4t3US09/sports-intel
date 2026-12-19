"use client";
import Link from "next/link";
import { useState } from "react";
import { Any, dt, num, useApi } from "@/lib/api";
import { SimpleLine } from "@/components/charts";
import MatchList from "@/components/match-list";
import SaveButton from "@/components/save-button";
import { Card, ErrorBox, Loading, PageHeader, Stat, Table } from "@/components/ui";
import { matchHref, playerHref, teamHref } from "@/lib/links";

export default function TeamView({ id }: { id: string }) {
  const { data: d, error, loading, reload } = useApi(`/teams/${id}`);
  const [stat, setStat] = useState<string | null>(null);
  if (loading) return <Loading />;
  if (error) return <ErrorBox error={error} onRetry={reload} />;
  if (!d) return null;
  const t = d.team, nba = t.sport === "nba";
  const s = stat || (nba ? "points" : "goals");
  const series = d.games.map((g: Any) => ({ d: g.date.slice(5, 10), for: g[s] ?? g.for, against: g[`${s}_against`] ?? g.against }));
  return (
    <div className="space-y-6">
      <PageHeader title={t.name} kicker={`${nba ? "NBA" : "Football"} · ${d.games_in_db} matches in database · ${d.competitions.join(", ")}`}>
        {t.logo && <img src={t.logo} alt="" className="h-10 w-10 object-contain" />}
        <SaveButton title={`Team: ${t.name}`} kind="team" payload={{ team_id: t.id, href: teamHref(t.id) }} />
      </PageHeader>
      {d.summary && (
        <div className="grid grid-cols-3 gap-3 md:w-1/2">
          {nba ? <>
            <Stat label="Offensive rating" value={num(d.summary.off_rating, 1)} sub="pts / 100 poss" />
            <Stat label="Defensive rating" value={num(d.summary.def_rating, 1)} sub="lower is better" />
            <Stat label="Pace" value={num(d.summary.pace, 1)} sub="poss / game" />
          </> : Object.entries(d.summary).slice(0, 3).map(([k, v]: Any) => <Stat key={k} label={k.replace(/_/g, " ")}
            value={v && typeof v === "object" ? `${v.w ?? "—"}W · ${v.d ?? "—"}D · ${v.l ?? "—"}L` : k === "clean_sheets" ? num(v, 0) : num(v, 2)} />)}
        </div>
      )}
      <div className="grid gap-6 lg:grid-cols-3">
        <Card title="Team statistics (for / against)" className="lg:col-span-2">
          <Table rows={d.stats} cols={[
            { key: "label", label: "Stat", render: (r) => <button onClick={() => setStat(r.stat)} className={r.stat === s ? "text-signal" : "hover:text-signal"}>{r.label}</button> },
            { key: "for_season", label: "For", num: true }, { key: "for_last5", label: "L5", num: true }, { key: "for_home", label: "Home", num: true },
            { key: "for_away", label: "Away", num: true }, { key: "against_season", label: "Against", num: true }, { key: "against_last5", label: "L5 ag.", num: true },
          ]} />
        </Card>
        <Card title={`Trend: ${s}`}>
          <SimpleLine data={series} x="d" lines={[{ key: "for", name: "For" }, { key: "against", name: "Against", color: "#f0697a" }]} />
          {d.roster?.length > 0 && (
            <div className="mt-4">
              <div className="mb-1 text-xs uppercase tracking-wider text-ink-500">Roster (from box scores)</div>
              <div className="flex flex-wrap gap-1.5">{d.roster.map((p: Any) => <Link key={p.id} href={playerHref(p.id)} className="rounded border border-ink-700 px-1.5 py-0.5 text-xs hover:border-signal/50">{p.name}</Link>)}</div>
            </div>
          )}
        </Card>
      </div>
      <Card title="Results">
        <Table rows={[...d.games].reverse().slice(0, 15)} cols={[
          { key: "date", label: "Date", render: (g) => <Link className="hover:text-signal" href={matchHref(g.match_id)}>{dt(g.date, false)}</Link> },
          { key: "opponent", label: "Opponent", render: (g) => `${g.home ? "vs" : "@"} ${g.opponent}` }, { key: "competition", label: "Comp" },
          { key: "score", label: "Score", num: true, render: (g) => `${g.for}–${g.against}` },
        ]} />
      </Card>
      <MatchList sport={nba ? "nba" : "football"} key={t.id} />
    </div>
  );
}
