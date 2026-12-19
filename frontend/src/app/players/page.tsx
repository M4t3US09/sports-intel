"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { X } from "lucide-react";
import { Any, api, num, useApi } from "@/lib/api";
import { CompareBars } from "@/components/charts";
import { Card, Empty, ErrorBox, Input, Loading, PageHeader, Table } from "@/components/ui";
import { playerHref } from "@/lib/links";

const KEYS = ["points", "rebounds", "assists", "threes_made", "steals", "blocks", "turnovers", "pra", "minutes"];

export default function Players() {
  const [q, setQ] = useState("");
  const [res, setRes] = useState<Any[]>([]);
  const [picked, setPicked] = useState<Any[]>([]);
  useEffect(() => {
    if (q.length < 2) { setRes([]); return; }
    const t = setTimeout(() => api(`/players/search?q=${encodeURIComponent(q)}&limit=30`).then(setRes).catch(() => setRes([])), 200);
    return () => clearTimeout(t);
  }, [q]);
  const ids = picked.map((p) => p.id).join(",");
  const cmp = useApi(picked.length >= 2 ? `/compare/players?ids=${ids}` : null);
  return (
    <div className="space-y-6">
      <PageHeader title="Player Analysis" kicker="Search, profile and compare" />
      <div className="grid gap-6 lg:grid-cols-3">
        <Card title="Find a player">
          <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Type a name (NBA or football)…" className="w-full" />
          <div className="mt-3 max-h-[420px] space-y-1 overflow-y-auto">
            {res.map((p) => (
              <div key={p.id} className="flex items-center justify-between rounded-md px-2 py-1.5 text-sm hover:bg-ink-850">
                <Link href={playerHref(p.id)} className="flex items-center gap-2 hover:text-signal">
                  {p.headshot && <img src={p.headshot} alt="" className="h-6 w-6 rounded-full object-cover" />}{p.name}
                  <span className="text-[10px] uppercase text-ink-500">{p.sport}</span>
                </Link>
                {p.sport === "nba" && <button onClick={() => !picked.find((x) => x.id === p.id) && picked.length < 4 && setPicked([...picked, p])} className="text-xs text-signal">+ compare</button>}
              </div>
            ))}
            {q.length >= 2 && !res.length && <div className="text-sm text-ink-500">No players found</div>}
          </div>
        </Card>
        <Card title="Comparison (NBA, current season)" className="lg:col-span-2">
          <div className="mb-3 flex flex-wrap gap-2">
            {picked.map((p) => <span key={p.id} className="inline-flex items-center gap-1 rounded-md border border-ink-700 px-2 py-0.5 text-xs">{p.name}<button onClick={() => setPicked(picked.filter((x) => x.id !== p.id))}><X className="h-3 w-3" /></button></span>)}
          </div>
          {picked.length < 2 ? <Empty>Add two to four NBA players to compare averages, recent form and splits.</Empty> : cmp.loading ? <Loading /> : cmp.error ? <ErrorBox error={cmp.error} /> : cmp.data && (
            <>
              <CompareBars data={["points", "rebounds", "assists", "pra"].map((k) => ({ metric: k.toUpperCase(), ...Object.fromEntries(cmp.data.players.map((p: Any) => [p.name, p.season?.[k]])) }))}
                keys={cmp.data.players.map((p: Any) => ({ key: p.name, name: p.name }))} />
              <Table rows={KEYS.map((k) => ({ k, ...Object.fromEntries(cmp.data.players.flatMap((p: Any) => [[`${p.player_id}s`, p.season?.[k]], [`${p.player_id}r`, p.recent?.[k] ?? p[`last${cmp.data.window}`]?.[k]]])) }))}
                cols={[{ key: "k", label: "Stat" }, ...cmp.data.players.flatMap((p: Any) => [
                  { key: `${p.player_id}s`, label: `${p.name.split(" ").slice(-1)[0]} season`, num: true, render: (r: Any) => num(r[`${p.player_id}s`], 1) },
                  { key: `${p.player_id}r`, label: `last ${cmp.data.window}`, num: true, render: (r: Any) => num(r[`${p.player_id}r`], 1) },
                ])]} />
            </>
          )}
        </Card>
      </div>
    </div>
  );
}
