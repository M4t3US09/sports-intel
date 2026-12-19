"use client";
import Link from "next/link";
import { useState } from "react";
import { Any, label, useApi } from "@/lib/api";
import { FOOTBALL_COMPS } from "@/components/match-list";
import { Badge, Button, Card, ErrorBox, Input, Loading, Note, PageHeader, Select, Table, Tabs } from "@/components/ui";
import { playerHref, teamHref } from "@/lib/links";

const NBA = ["points", "rebounds", "assists", "threes_made", "steals", "blocks", "turnovers", "pra", "pr", "pa", "ra", "minutes"].map((s) => ({ value: s, label: label(s) }));
const FB = ["corners", "goals", "shots", "shots_on_target", "cards", "fouls", "offsides", "saves", "tackles", "possession"].map((s) => ({ value: s, label: label(s) }));
const playerCol = { key: "name", label: "Player", render: (r: Any) => <Link href={playerHref(r.player_id)} className="hover:text-signal">{r.name}</Link> };

export default function Explorer() {
  const [tab, setTab] = useState("screener");
  return (
    <div className="space-y-6">
      <PageHeader title="Statistical Explorer" kicker="Filters, trends and discovery">
        <Tabs value={tab} onChange={setTab} tabs={[{ key: "screener", label: "Threshold screener" }, { key: "consistency", label: "Consistency" }, { key: "trends", label: "Trends" }, { key: "splits", label: "Home/away" }, { key: "teams", label: "Team trends" }, { key: "discover", label: "Discovery" }]} />
      </PageHeader>
      <Note>Everything here is descriptive: computed from recorded games in the current season. Trend tests (Welch t-test) flag statistically notable changes but are not claimed to predict future results unless validated in the Accuracy Centre.</Note>
      {tab === "screener" && <Screener />}
      {tab === "consistency" && <Simple path="consistency" cols={[playerCol, { key: "team", label: "Team" }, { key: "games", label: "G", num: true }, { key: "mean", label: "Avg", num: true }, { key: "std", label: "SD", num: true }, { key: "cv", label: "CV", num: true }, { key: "p10", label: "10th pct", num: true }]} />}
      {tab === "trends" && <Simple path="trends" dir cols={[playerCol, { key: "team", label: "Team" }, { key: "recent_avg", label: "Recent", num: true }, { key: "earlier_avg", label: "Earlier", num: true }, { key: "change_pct", label: "Change %", num: true }, { key: "minutes_change", label: "Δ Min", num: true }, { key: "p_value", label: "p", num: true }]} />}
      {tab === "splits" && <Simple path="home-away" cols={[playerCol, { key: "home_avg", label: "Home", num: true }, { key: "away_avg", label: "Away", num: true }, { key: "difference", label: "Diff", num: true }, { key: "home_games", label: "HG", num: true }, { key: "away_games", label: "AG", num: true }, { key: "p_value", label: "p", num: true }]} />}
      {tab === "teams" && <TeamTrends />}
      {tab === "discover" && <Discover />}
    </div>
  );
}

function Screener() {
  const [stat, setStat] = useState("points");
  const [thr, setThr] = useState("25");
  const [hits, setHits] = useState("7");
  const [n, setN] = useState("10");
  const [q, setQ] = useState(`stat=points&threshold=25&last_n=10&min_hits=7`);
  const { data, error, loading } = useApi<Any[]>(`/explorer/screener?${q}`);
  return (
    <Card title="Players reaching a threshold">
      <form className="mb-4 flex flex-wrap items-center gap-2 text-sm" onSubmit={(e) => { e.preventDefault(); setQ(`stat=${stat}&threshold=${thr}&last_n=${n}&min_hits=${hits}`); }}>
        <Select value={stat} onChange={setStat} options={NBA} /> <span className="text-ink-500">≥</span>
        <Input value={thr} onChange={(e) => setThr(e.target.value)} className="w-20" /> <span className="text-ink-500">in at least</span>
        <Input value={hits} onChange={(e) => setHits(e.target.value)} className="w-16" /> <span className="text-ink-500">of last</span>
        <Input value={n} onChange={(e) => setN(e.target.value)} className="w-16" /> <span className="text-ink-500">games</span>
        <Button type="submit" tone="primary">Run</Button>
      </form>
      {loading ? <Loading /> : error ? <ErrorBox error={error} /> : (
        <Table rows={data} empty="No players match." cols={[playerCol, { key: "team", label: "Team" }, { key: "hits", label: "Hits", num: true, render: (r) => `${r.hits}/${r.games}` }, { key: "hit_rate", label: "Rate", num: true }, { key: "average", label: "Avg", num: true }]} />
      )}
    </Card>
  );
}

function Simple({ path, cols, dir }: { path: string; cols: Any[]; dir?: boolean }) {
  const [stat, setStat] = useState("points");
  const [direction, setDirection] = useState("up");
  const { data, error, loading } = useApi<Any[]>(`/explorer/${path}?stat=${stat}${dir ? `&direction=${direction}` : ""}`);
  return (
    <Card title={label(path)} right={<div className="flex gap-2"><Select value={stat} onChange={setStat} options={NBA} />{dir && <Tabs value={direction} onChange={setDirection} tabs={[{ key: "up", label: "Rising" }, { key: "down", label: "Falling" }]} />}</div>}>
      {loading ? <Loading /> : error ? <ErrorBox error={error} /> : <Table rows={data} cols={cols} empty="Nothing notable for this stat." />}
    </Card>
  );
}

function TeamTrends() {
  const [stat, setStat] = useState("corners");
  const [side, setSide] = useState("for");
  const [comp, setComp] = useState("");
  const { data, error, loading } = useApi<Any[]>(`/explorer/team-trends?sport=football&stat=${stat}&side=${side}${comp ? `&competition=${comp}` : ""}`);
  return (
    <Card title="Football team trends (last 5 vs earlier)" right={<div className="flex gap-2"><Select value={comp} onChange={setComp} options={FOOTBALL_COMPS} /><Select value={stat} onChange={setStat} options={FB} /><Tabs value={side} onChange={setSide} tabs={[{ key: "for", label: "For" }, { key: "against", label: "Against" }]} /></div>}>
      {loading ? <Loading /> : error ? <ErrorBox error={error} /> : (
        <Table rows={data} empty="No notable changes." cols={[{ key: "name", label: "Team", render: (r: Any) => <Link href={teamHref(r.team_id)} className="hover:text-signal">{r.name}</Link> }, { key: "recent_avg", label: "Last 5", num: true }, { key: "earlier_avg", label: "Earlier", num: true }, { key: "change", label: "Change", num: true }, { key: "games", label: "G", num: true }, { key: "p_value", label: "p", num: true }]} />
      )}
    </Card>
  );
}

function Discover() {
  const { data, error, loading } = useApi<Any[]>("/explorer/discover");
  if (loading) return <Loading label="Scanning patterns" />;
  if (error) return <ErrorBox error={error} />;
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      {data?.map((d) => (
        <Card key={d.kind} title={d.title} right={<Badge>{d.sport}</Badge>}>
          <div className="mb-2 text-xs text-ink-500">Criteria: {d.criteria}</div>
          <Table rows={d.items} cols={Object.keys(d.items[0] || {}).filter((k) => !k.endsWith("_id") && k !== "note").slice(0, 6).map((k) => ({ key: k, label: label(k), num: typeof d.items[0][k] === "number", render: k === "name" ? (r: Any) => <Link href={r.player_id ? playerHref(r.player_id) : teamHref(r.team_id)} className="hover:text-signal">{r.name}</Link> : undefined }))} />
        </Card>
      ))}
    </div>
  );
}
