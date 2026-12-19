"use client";
import clsx from "clsx";
import Link from "next/link";
import { AlertTriangle, Info, Loader2, RefreshCw } from "lucide-react";
import { Any, ago, num, pct } from "@/lib/api";
import { teamHref } from "@/lib/links";

export function PageHeader({ title, kicker, children }: { title: string; kicker?: string; children?: React.ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        {kicker && <div className="mb-1 text-[11px] font-medium uppercase tracking-[0.18em] text-signal">{kicker}</div>}
        <h1 className="text-2xl font-semibold tracking-tight text-ink-100">{title}</h1>
      </div>
      <div className="flex flex-wrap items-center gap-2">{children}</div>
    </div>
  );
}

export function Card({ title, right, children, className }: { title?: React.ReactNode; right?: React.ReactNode; children: React.ReactNode; className?: string }) {
  return (
    <section className={clsx("rounded-xl border border-ink-700/70 bg-ink-900/80 p-4 shadow-[0_1px_0_rgba(255,255,255,0.03)_inset]", className)}>
      {(title || right) && (
        <header className="mb-3 flex items-center justify-between gap-3">
          <h2 className="text-[13px] font-semibold uppercase tracking-wider text-ink-300">{title}</h2>
          {right}
        </header>
      )}
      {children}
    </section>
  );
}

export function Stat({ label, value, sub, tone }: { label: string; value: React.ReactNode; sub?: React.ReactNode; tone?: "signal" | "amber" | "rose" }) {
  return (
    <div className="rounded-lg border border-ink-700/60 bg-ink-850 px-3 py-2.5">
      <div className="text-[11px] uppercase tracking-wider text-ink-500">{label}</div>
      <div className={clsx("num mt-0.5 text-xl font-semibold", tone === "signal" ? "text-signal" : tone === "amber" ? "text-amber" : tone === "rose" ? "text-rose" : "text-ink-100")}>{value}</div>
      {sub && <div className="mt-0.5 text-xs text-ink-500">{sub}</div>}
    </div>
  );
}

const confTone: Record<string, string> = {
  High: "border-signal/40 text-signal bg-signal/10", Medium: "border-amber/40 text-amber bg-amber/10",
  Low: "border-rose/40 text-rose bg-rose/10", Insufficient: "border-ink-500 text-ink-300 bg-ink-800",
};
export function Badge({ children, tone }: { children: React.ReactNode; tone?: string }) {
  return <span className={clsx("inline-flex items-center rounded-md border px-1.5 py-0.5 text-[11px] font-medium", tone || "border-ink-700 bg-ink-800 text-ink-300")}>{children}</span>;
}
export const Confidence = ({ c }: { c?: string | null }) => (c ? <Badge tone={confTone[c] || undefined}>{c} confidence</Badge> : null);

export function Loading({ label = "Loading" }: { label?: string }) {
  return (
    <div className="flex items-center gap-2 py-10 text-sm text-ink-500">
      <Loader2 className="h-4 w-4 animate-spin" /> {label}…
    </div>
  );
}
export function ErrorBox({ error, onRetry }: { error: string; onRetry?: () => void }) {
  return (
    <div className="flex items-start gap-3 rounded-lg border border-rose/30 bg-rose/5 p-3 text-sm text-rose">
      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
      <div className="flex-1">{error}</div>
      {onRetry && <button onClick={onRetry} className="flex items-center gap-1 text-xs text-ink-300 hover:text-ink-100"><RefreshCw className="h-3 w-3" />Retry</button>}
    </div>
  );
}
export function Empty({ children }: { children: React.ReactNode }) {
  return <div className="rounded-lg border border-dashed border-ink-700 p-6 text-center text-sm text-ink-500">{children}</div>;
}
export function Note({ children, tone = "info" }: { children: React.ReactNode; tone?: "info" | "warn" }) {
  return (
    <div className={clsx("flex items-start gap-2 rounded-lg border px-3 py-2 text-xs leading-relaxed", tone === "warn" ? "border-amber/30 bg-amber/5 text-amber" : "border-sky/25 bg-sky/5 text-ink-300")}>
      <Info className="mt-0.5 h-3.5 w-3.5 shrink-0" /> <div>{children}</div>
    </div>
  );
}

export function Freshness({ at, source = "ESPN" }: { at?: string | null; source?: string }) {
  const stale = at ? Date.now() - new Date(at.endsWith("Z") ? at : at + "Z").getTime() > 36 * 36e5 : true;
  return <Badge tone={stale ? "border-amber/40 text-amber bg-amber/10" : "border-ink-700 bg-ink-800 text-ink-300"}>{source} · updated {ago(at)}{stale ? " · stale" : ""}</Badge>;
}

export function ProbBar({ items }: { items: { label: string; p: number; tone?: string }[] }) {
  const tones = ["bg-signal", "bg-ink-500", "bg-sky"];
  return (
    <div>
      <div className="flex h-2.5 overflow-hidden rounded-full bg-ink-800">
        {items.map((it, i) => <div key={it.label} className={clsx(it.tone || tones[i % 3])} style={{ width: `${Math.max(0, it.p) * 100}%` }} />)}
      </div>
      <div className="mt-1.5 flex justify-between text-xs text-ink-300">
        {items.map((it) => <span key={it.label}><span className="text-ink-500">{it.label}</span> <span className="num text-ink-100">{pct(it.p)}</span></span>)}
      </div>
    </div>
  );
}

export type Col = { key: string; label: string; render?: (r: Any) => React.ReactNode; align?: "right" | "left"; num?: boolean };
export function Table({ rows, cols, empty = "No rows", max }: { rows: Any[] | null | undefined; cols: Col[]; empty?: string; max?: number }) {
  if (!rows?.length) return <Empty>{empty}</Empty>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b border-ink-700 text-left text-[11px] uppercase tracking-wider text-ink-500">
            {cols.map((c) => <th key={c.key} className={clsx("px-2 py-2 font-medium", (c.num || c.align === "right") && "text-right")}>{c.label}</th>)}
          </tr>
        </thead>
        <tbody>
          {rows.slice(0, max || rows.length).map((r, i) => (
            <tr key={i} className="border-b border-ink-800/80 hover:bg-ink-850">
              {cols.map((c) => (
                <td key={c.key} className={clsx("px-2 py-1.5", (c.num || c.align === "right") && "num text-right")}>
                  {c.render ? c.render(r) : typeof r[c.key] === "number" ? num(r[c.key], Number.isInteger(r[c.key]) ? 0 : 2) : r[c.key] ?? "—"}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Tabs({ tabs, value, onChange }: { tabs: { key: string; label: string }[]; value: string; onChange: (k: string) => void }) {
  return (
    <div className="inline-flex rounded-lg border border-ink-700 bg-ink-900 p-0.5">
      {tabs.map((t) => (
        <button key={t.key} onClick={() => onChange(t.key)} className={clsx("rounded-md px-3 py-1 text-xs font-medium transition", value === t.key ? "bg-ink-700 text-ink-100" : "text-ink-500 hover:text-ink-300")}>
          {t.label}
        </button>
      ))}
    </div>
  );
}

export function Select({ value, onChange, options }: { value: string; onChange: (v: string) => void; options: { value: string; label: string }[] }) {
  return (
    <select value={value} onChange={(e) => onChange(e.target.value)} className="rounded-lg border border-ink-700 bg-ink-900 px-2.5 py-1.5 text-sm text-ink-100 outline-none focus:border-signal/60">
      {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
    </select>
  );
}
export function Input(props: React.InputHTMLAttributes<HTMLInputElement>) {
  return <input {...props} className={clsx("rounded-lg border border-ink-700 bg-ink-900 px-2.5 py-1.5 text-sm text-ink-100 outline-none placeholder:text-ink-500 focus:border-signal/60", props.className)} />;
}
export function Button({ children, onClick, tone = "default", disabled, type }: { children: React.ReactNode; onClick?: () => void; tone?: "default" | "primary"; disabled?: boolean; type?: "submit" | "button" }) {
  return (
    <button type={type || "button"} disabled={disabled} onClick={onClick} className={clsx("inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-medium transition disabled:opacity-50", tone === "primary" ? "bg-signal text-ink-950 hover:bg-signal/90" : "border border-ink-700 bg-ink-850 text-ink-100 hover:border-ink-500")}>
      {children}
    </button>
  );
}

export function TeamChip({ t, href = true }: { t: Any; href?: boolean }) {
  if (!t) return null;
  const inner = (
    <span className="inline-flex items-center gap-1.5">
      {t.logo && <img src={t.logo} alt="" className="h-5 w-5 object-contain" />}
      <span>{t.name}</span>
    </span>
  );
  return href ? <Link href={teamHref(t.id)} className="hover:text-signal">{inner}</Link> : inner;
}

export function Factors({ factors }: { factors: Any[] }) {
  if (!factors?.length) return <Empty>No factor breakdown</Empty>;
  const max = Math.max(...factors.map((f) => Math.abs(f.pct ?? f.effect ?? 0)), 1);
  return (
    <ul className="space-y-2">
      {factors.map((f, i) => {
        const v = f.pct ?? null;
        return (
          <li key={i} className="text-sm">
            <div className="flex items-center justify-between gap-3">
              <span className="text-ink-100">{f.label}</span>
              {v != null && <span className={clsx("num text-xs", v > 0 ? "text-signal" : v < 0 ? "text-rose" : "text-ink-500")}>{v > 0 ? "+" : ""}{num(v, 1)}%</span>}
            </div>
            {v != null && (
              <div className="mt-1 flex h-1 rounded bg-ink-800">
                <div className={clsx("h-1 rounded", v >= 0 ? "bg-signal/70" : "bg-rose/70")} style={{ width: `${(Math.abs(v) / max) * 100}%` }} />
              </div>
            )}
            {f.detail && <div className="mt-0.5 text-xs text-ink-500">{f.detail}</div>}
          </li>
        );
      })}
    </ul>
  );
}

export function ThresholdTable({ probs, hit }: { probs: Record<string, number>; hit?: Any }) {
  const keys = Object.keys(probs || {});
  if (!keys.length) return <Empty>No thresholds</Empty>;
  return (
    <Table rows={keys.map((k) => ({ k, p: probs[k], l5: hit?.last5?.[k], l10: hit?.last10?.[k], s: hit?.season?.[k] }))}
      cols={([
        { key: "k", label: "Threshold" },
        { key: "p", label: "Model prob.", num: true, render: (r) => <span className="text-signal">{pct(r.p)}</span> },
      ] as Col[]).concat(!hit ? [] : [
        { key: "l5",label: "Last 5", num: true, render: (r) => (r.l5 ? `${r.l5.hits}/${r.l5.n}` : "—") },
        { key: "l10", label: "Last 10", num: true, render: (r) => (r.l10 ? `${r.l10.hits}/${r.l10.n}` : "—") },
        { key: "s", label: "Season", num: true, render: (r) => (r.s ? `${r.s.hits}/${r.s.n}` : "—") },
      ])} />
  );
}

export function ModelMeta({ model, freshness, generated }: { model?: Any; freshness?: string | null; generated?: string | null }) {
  return (
    <div className="flex flex-wrap gap-2 text-[11px] text-ink-500">
      {model && <Badge>model {model.key} v{model.version}{model.engine ? ` · ${model.engine}` : ""}</Badge>}
      {freshness !== undefined && <Freshness at={freshness} />}
      {generated && <Badge>generated {ago(generated)}</Badge>}
    </div>
  );
}
