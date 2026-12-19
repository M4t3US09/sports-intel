"use client";
import Link from "next/link";
import { useState } from "react";
import { Any, api, dt, matchLabel, num, pct, useApi } from "@/lib/api";
import { Button, Card, ErrorBox, Input, Loading, Note, PageHeader, Select, Table, Tabs } from "@/components/ui";
import { matchHref } from "@/lib/links";

export default function Market() {
  const [sport, setSport] = useState("nba");
  const mv = useApi(`/market/movement?sport=${sport}`);
  return (
    <div className="space-y-6">
      <PageHeader title="Market Intelligence" kicker="Implied probabilities and model comparison">
        <Tabs value={sport} onChange={setSport} tabs={[{ key: "nba", label: "NBA" }, { key: "football", label: "Football" }]} />
      </PageHeader>
      <Note tone="warn">Informational analysis only. This platform does not recommend bets, stakes or wagers. Market prices are observations, not evidence of outcomes; model estimates are computed independently from historical data.</Note>
      <div className="grid gap-6 lg:grid-cols-3">
        <Card title="Largest open → latest moves (upcoming)" className="lg:col-span-2">
          {mv.loading ? <Loading /> : mv.error ? <ErrorBox error={mv.error} /> : (
            <Table rows={mv.data?.rows} max={40} empty="No open and latest prices recorded for upcoming matches yet." cols={[
              { key: "m", label: "Match", render: (r) => <Link href={matchHref(r.match.id)} className="hover:text-signal">{matchLabel(r.match)}</Link> },
              { key: "t", label: "Start", render: (r) => <span className="text-xs text-ink-500">{dt(r.match.start_time)}</span> },
              { key: "selection", label: "Selection" },
              { key: "open_implied", label: "Open implied", num: true, render: (r) => pct(r.open_implied) },
              { key: "latest_implied", label: "Latest implied", num: true, render: (r) => pct(r.latest_implied) },
              { key: "change", label: "Move", num: true, render: (r) => <span className={r.change > 0 ? "text-signal" : r.change < 0 ? "text-rose" : ""}>{r.change > 0 ? "+" : ""}{(r.change * 100).toFixed(1)} pp</span> },
            ]} />
          )}
          <div className="mt-2 text-xs text-ink-500">Source: DraftKings lines as published in the ESPN feed. Open each match for de-vigged probabilities and the model comparison.</div>
        </Card>
        <Calculator />
      </div>
    </div>
  );
}

function Calculator() {
  const [fmt, setFmt] = useState("decimal");
  const [prices, setPrices] = useState("2.10, 3.40, 3.60");
  const [res, setRes] = useState<Any>(null);
  const [err, setErr] = useState<string | null>(null);
  async function run() {
    setErr(null);
    try {
      const p = prices.split(/[,\s]+/).filter(Boolean).map(Number);
      setRes(await api("/market/calculator", { method: "POST", body: JSON.stringify({ prices: p, format: fmt }) }));
    } catch (e: Any) { setErr(e.message); }
  }
  return (
    <Card title="Implied probability calculator">
      <div className="space-y-2">
        <Select value={fmt} onChange={setFmt} options={[{ value: "decimal", label: "Decimal odds" }, { value: "american", label: "American odds" }]} />
        <Input value={prices} onChange={(e) => setPrices(e.target.value)} className="w-full" placeholder="One price per outcome" />
        <Button tone="primary" onClick={run}>Calculate</Button>
        {err && <ErrorBox error={err} />}
        {res && (
          <>
            <Table rows={res.decimal.map((d: number, i: number) => ({ i: i + 1, d, imp: res.implied[i], p: res.devig_proportional[i], w: res.devig_power[i] }))} cols={[
              { key: "i", label: "#", num: true }, { key: "d", label: "Decimal", num: true, render: (r) => num(r.d, 2) },
              { key: "imp", label: "Implied", num: true, render: (r) => pct(r.imp) }, { key: "p", label: "No-vig prop.", num: true, render: (r) => pct(r.p) },
              { key: "w", label: "No-vig power", num: true, render: (r) => pct(r.w) },
            ]} />
            <div className="text-xs text-ink-500">Overround {pct(res.overround, 2)} · source: {res.source}</div>
          </>
        )}
      </div>
    </Card>
  );
}
