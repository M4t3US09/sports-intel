"use client";
import Link from "next/link";
import { useState } from "react";
import { Any, num, useApi } from "@/lib/api";
import { CompareBars } from "@/components/charts";
import { FOOTBALL_COMPS } from "@/components/match-list";
import { Card, Empty, ErrorBox, Loading, PageHeader, Select, Table, Tabs } from "@/components/ui";
import { teamHref } from "@/lib/links";

export default function Teams() {
  const [sport, setSport] = useState("nba");
  const [comp, setComp] = useState("eng.1");
  const [picked, setPicked] = useState<number[]>([]);
  const [focus, setFocus] = useState("all");
  const list = useApi<Any[]>(sport === "nba" ? "/teams?sport=nba" : `/teams?sport=football&competition=${comp}`);
  const cmp = useApi(picked.length >= 2 ? `/compare/teams?ids=${picked.join(",")}${focus === "defensive" ? "&focus=defensive" : ""}` : null);
  const toggle = (id: number) => setPicked(picked.includes(id) ? picked.filter((x) => x !== id) : picked.length < 4 ? [...picked, id] : picked);
  return (
    <div className="space-y-6">
      <PageHeader title="Team Analysis" kicker="Profiles and comparison">
        <Tabs value={sport} onChange={(s) => { setSport(s); setPicked([]); }} tabs={[{ key: "nba", label: "NBA" }, { key: "football", label: "Football" }]} />
        {sport === "football" && <Select value={comp} onChange={setComp} options={FOOTBALL_COMPS.filter((c) => c.value)} />}
      </PageHeader>
      <div className="grid gap-6 lg:grid-cols-3">
        <Card title="Teams">
          {list.loading ? <Loading /> : list.error ? <ErrorBox error={list.error} /> : (
            <div className="max-h-[560px] space-y-0.5 overflow-y-auto">
              {list.data?.map((t) => (
                <div key={t.id} className="flex items-center justify-between rounded-md px-2 py-1.5 text-sm hover:bg-ink-850">
                  <Link href={teamHref(t.id)} className="flex items-center gap-2 hover:text-signal">{t.logo && <img src={t.logo} alt="" className="h-5 w-5 object-contain" />}{t.name}</Link>
                  <input type="checkbox" checked={picked.includes(t.id)} onChange={() => toggle(t.id)} className="accent-[#3ee0a1]" title="Compare" />
                </div>
              ))}
            </div>
          )}
        </Card>
        <Card title="Team comparison" className="lg:col-span-2" right={<Tabs value={focus} onChange={setFocus} tabs={[{ key: "all", label: "All stats" }, { key: "defensive", label: "Defensive" }]} />}>
          {picked.length < 2 ? <Empty>Tick two to four teams to compare (e.g. compare defensive records of two clubs).</Empty> : cmp.loading ? <Loading /> : cmp.error ? <ErrorBox error={cmp.error} /> : cmp.data && <TeamCompare d={cmp.data} />}
        </Card>
      </div>
    </div>
  );
}

function TeamCompare({ d }: { d: Any }) {
  const teams = d.teams;
  const stats = teams[0]?.stats || [];
  return (
    <div className="space-y-4">
      <CompareBars data={stats.slice(0, 6).map((s: Any) => ({ metric: s.label, ...Object.fromEntries(teams.map((t: Any) => [t.team.name, t.stats.find((x: Any) => x.stat === s.stat)?.for_season])) }))}
        keys={teams.map((t: Any) => ({ key: t.team.name, name: t.team.name }))} />
      <Table rows={stats.map((s: Any) => ({ label: s.label, ...Object.fromEntries(teams.flatMap((t: Any) => { const r = t.stats.find((x: Any) => x.stat === s.stat); return [[`f${t.team.id}`, r?.for_season], [`a${t.team.id}`, r?.against_season]]; })) }))}
        cols={[{ key: "label", label: "Stat" }, ...teams.flatMap((t: Any) => [
          { key: `f${t.team.id}`, label: `${t.team.abbreviation || t.team.name} for`, num: true, render: (r: Any) => num(r[`f${t.team.id}`], 2) },
          { key: `a${t.team.id}`, label: "against", num: true, render: (r: Any) => num(r[`a${t.team.id}`], 2) },
        ])]} />
      {teams[0]?.focus && <div className="text-xs text-ink-500">Focus: {teams[0].focus}</div>}
    </div>
  );
}
