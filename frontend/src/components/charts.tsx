"use client";
import {
  Bar, BarChart, CartesianGrid, Cell, Legend, Line, LineChart, ReferenceArea, ReferenceLine, ResponsiveContainer, Scatter, ScatterChart,
  Tooltip, XAxis, YAxis, ZAxis,
} from "recharts";
import { Any } from "@/lib/api";

const C = { grid: "#1c2330", axis: "#5b6478", signal: "#3ee0a1", sky: "#5db4ff", amber: "#f2b84b", rose: "#f0697a", ink: "#a3abbb" };
const tip = { contentStyle: { background: "#0c1017", border: "1px solid #222a38", borderRadius: 8, fontSize: 12 }, labelStyle: { color: "#a3abbb" } };
const axis = { stroke: C.axis, fontSize: 11, tickLine: false, axisLine: false } as const;

/** Probability mass function with the 80% interval shaded and season average marked. */
export function PmfChart({ pmf, interval, avg, height = 200 }: { pmf: [number, number][]; interval?: [number, number]; avg?: number | null; height?: number }) {
  const data = (pmf || []).map(([k, p]) => ({ k, p: +(p * 100).toFixed(2) }));
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data} margin={{ top: 8, right: 8, left: -18, bottom: 0 }}>
        <CartesianGrid stroke={C.grid} vertical={false} />
        <XAxis dataKey="k" {...axis} interval="preserveStartEnd" />
        <YAxis {...axis} unit="%" />
        <Tooltip {...tip} formatter={(v: Any) => [`${v}%`, "Probability"]} labelFormatter={(l) => `Exactly ${l}`} />
        {interval && <ReferenceArea x1={interval[0]} x2={interval[1]} fill={C.signal} fillOpacity={0.06} />}
        {avg != null && <ReferenceLine x={Math.round(avg)} stroke={C.amber} strokeDasharray="4 3" label={{ value: "season avg", fill: C.amber, fontSize: 10, position: "top" }} />}
        <Bar dataKey="p" radius={[3, 3, 0, 0]}>
          {data.map((d) => <Cell key={d.k} fill={interval && d.k >= interval[0] && d.k <= interval[1] ? C.signal : "#2b3446"} />)}
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  );
}

/** Game log line with optional projection and average reference lines. */
export function GameLog({ games, stat, projection, avg, height = 220 }: { games: Any[]; stat: string; projection?: number; avg?: number | null; height?: number }) {
  const data = (games || []).map((g) => ({ d: (g.date || "").slice(5, 10), v: g[stat], opp: g.opponent }));
  return (
    <ResponsiveContainer width="100%" height={height}>
      <LineChart data={data} margin={{ top: 8, right: 12, left: -18, bottom: 0 }}>
        <CartesianGrid stroke={C.grid} vertical={false} />
        <XAxis dataKey="d" {...axis} minTickGap={18} />
        <YAxis {...axis} />
        <Tooltip {...tip} formatter={(v: Any) => [v, stat]} labelFormatter={(l, p: Any) => `${l} vs ${p?.[0]?.payload?.opp ?? ""}`} />
        {avg != null && <ReferenceLine y={avg} stroke={C.amber} strokeDasharray="4 3" />}
        {projection != null && <ReferenceLine y={projection} stroke={C.signal} strokeDasharray="6 3" label={{ value: `proj ${projection.toFixed(1)}`, fill: C.signal, fontSize: 10, position: "insideTopRight" }} />}
        <Line type="monotone" dataKey="v" stroke={C.sky} strokeWidth={2} dot={{ r: 2.5, fill: C.sky }} activeDot={{ r: 4 }} />
      </LineChart>
    </ResponsiveContainer>
  );
}

/** Grouped bars for comparing entities across metrics. */
export function CompareBars({ data, keys, height = 260 }: { data: Any[]; keys: { key: string; name: string }[]; height?: number }) {
  const palette = [C.signal, C.sky, C.amber, C.rose];
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data} margin={{ top: 8, right: 8, left: -18, bottom: 0 }}>
        <CartesianGrid stroke={C.grid} vertical={false} />
        <XAxis dataKey="metric" {...axis} />
        <YAxis {...axis} />
        <Tooltip {...tip} cursor={{ fill: "rgba(255,255,255,0.03)" }} />
        <Legend wrapperStyle={{ fontSize: 12, color: C.ink }} />
        {keys.map((k, i) => <Bar key={k.key} dataKey={k.key} name={k.name} fill={palette[i % 4]} radius={[3, 3, 0, 0]} />)}
      </BarChart>
    </ResponsiveContainer>
  );
}

/** Reliability diagram: predicted probability vs observed frequency, point size = sample count. */
export function Calibration({ bins, height = 240 }: { bins: Any[]; height?: number }) {
  const data = (bins || []).filter((b) => b.n > 0).map((b) => ({ x: +(b.mean_predicted ?? 0).toFixed(3), y: +(b.observed ?? b.freq ?? 0).toFixed(3), n: b.n }));
  return (
    <ResponsiveContainer width="100%" height={height}>
      <ScatterChart margin={{ top: 8, right: 12, left: -18, bottom: 0 }}>
        <CartesianGrid stroke={C.grid} />
        <XAxis type="number" dataKey="x" domain={[0, 1]} {...axis} name="Predicted" />
        <YAxis type="number" dataKey="y" domain={[0, 1]} {...axis} name="Observed" />
        <ZAxis type="number" dataKey="n" range={[30, 260]} name="n" />
        <Tooltip {...tip} />
        <ReferenceLine segment={[{ x: 0, y: 0 }, { x: 1, y: 1 }]} stroke={C.axis} strokeDasharray="4 4" />
        <Scatter data={data} fill={C.signal} />
      </ScatterChart>
    </ResponsiveContainer>
  );
}

export function SimpleLine({ data, x, lines, height = 220 }: { data: Any[]; x: string; lines: { key: string; name: string; color?: string }[]; height?: number }) {
  const palette = [C.signal, C.sky, C.amber, C.rose];
  return (
    <ResponsiveContainer width="100%" height={height}>
      <LineChart data={data} margin={{ top: 8, right: 12, left: -18, bottom: 0 }}>
        <CartesianGrid stroke={C.grid} vertical={false} />
        <XAxis dataKey={x} {...axis} minTickGap={20} />
        <YAxis {...axis} />
        <Tooltip {...tip} />
        <Legend wrapperStyle={{ fontSize: 12 }} />
        {lines.map((l, i) => <Line key={l.key} dataKey={l.key} name={l.name} stroke={l.color || palette[i % 4]} strokeWidth={2} dot={false} connectNulls />)}
      </LineChart>
    </ResponsiveContainer>
  );
}
