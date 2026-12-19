"use client";
import { Any, dt, num, pct } from "@/lib/api";
import { Empty, Note, Table } from "./ui";

export default function MarketTable({ market }: { market: Any }) {
  if (!market?.available) return <Empty>No market observations for this match from the configured provider.</Empty>;
  return (
    <div className="space-y-3">
      <Table rows={market.rows} cols={[
        { key: "market", label: "Market", render: (r) => `${r.market}${r.line != null ? ` ${r.line}` : ""}` },
        { key: "selection", label: "Selection" },
        { key: "bookmaker", label: "Source", render: (r) => <span className="text-xs text-ink-500">{r.bookmaker} · {r.phase_label}</span> },
        { key: "price_decimal", label: "Decimal", num: true, render: (r) => num(r.price_decimal, 2) },
        { key: "implied", label: "Implied", num: true, render: (r) => pct(r.implied) },
        { key: "devig_proportional", label: "No-vig (prop.)", num: true, render: (r) => pct(r.devig_proportional) },
        { key: "devig_power", label: "No-vig (power)", num: true, render: (r) => pct(r.devig_power) },
        { key: "movement", label: "Open→latest", num: true, render: (r) => r.movement == null ? "—" : <span className={r.movement > 0 ? "text-signal" : r.movement < 0 ? "text-rose" : ""}>{r.movement > 0 ? "+" : ""}{(r.movement * 100).toFixed(1)} pp</span> },
        { key: "model_probability", label: "Model", num: true, render: (r) => pct(r.model_probability) },
        { key: "difference", label: "Model − market", num: true, render: (r) => r.difference == null ? "—" : `${r.difference > 0 ? "+" : ""}${(r.difference * 100).toFixed(1)} pp` },
      ]} />
      <div className="text-xs text-ink-500">Overround shown per market in the no-vig calculation; observed {dt(market.rows?.[0]?.observed_at)}. {market.note}</div>
      <Note>{market.disclaimer}</Note>
    </div>
  );
}
