"use client";
import { useState } from "react";
import { Any, label, num, pct, useApi } from "@/lib/api";
import { Calibration, SimpleLine } from "@/components/charts";
import { Badge, Card, Empty, ErrorBox, Loading, Note, PageHeader, Stat, Table, Tabs } from "@/components/ui";

export default function Accuracy() {
  const [source, setSource] = useState("backtest");
  const [sport, setSport] = useState("nba");
  const { data, error, loading, reload } = useApi(`/accuracy/summary?source=${source}&sport=${sport}`);
  const [sel, setSel] = useState<string | null>(null);
  const groups: Any[] = data?.groups || [];
  const g = groups.find((x) => x.target === sel) || groups[0];
  const tl = useApi<Any[]>(g ? `/accuracy/timeline?target=${g.target}&source=${source}` : null);
  return (
    <div className="space-y-6">
      <PageHeader title="Model Accuracy Centre" kicker="Measured, not claimed">
        <Tabs value={source} onChange={setSource} tabs={[{ key: "backtest", label: "Backtest" }, { key: "live", label: "Live" }]} />
        <Tabs value={sport} onChange={(s) => { setSport(s); setSel(null); }} tabs={[{ key: "nba", label: "NBA" }, { key: "football", label: "Football" }]} />
      </PageHeader>
      <Note>Chronological evaluation only: every prediction uses data available before the event. Models are compared with simple baselines on exactly the same rows. Metrics with fewer than {data?.min_evidence ?? 30} resolved predictions are flagged as insufficient evidence.</Note>
      {loading ? <Loading label="Computing metrics" /> : error ? <ErrorBox error={error} onRetry={reload} /> : !groups.length ? <Empty>{data?.message || "No resolved predictions for this selection yet."}</Empty> : (
        <>
          <div className="flex flex-wrap gap-1.5">
            {groups.map((x) => <button key={x.target} onClick={() => setSel(x.target)} className={`rounded-md px-2.5 py-1 text-xs ${g?.target === x.target ? "bg-signal text-ink-950" : "border border-ink-700 text-ink-300"}`}>{label(x.target)}</button>)}
          </div>
          {g && <Group g={g} timeline={tl.data} />}
        </>
      )}
    </div>
  );
}

function Group({ g, timeline }: { g: Any; timeline: Any[] | null }) {
  const cat = g.kind === "categorical";
  const main = g.models.find((m: Any) => !m.baseline);
  const metricKey = cat ? "brier" : "mae";
  const tlData = Object.values((timeline || []).reduce((acc: Any, r: Any) => { (acc[r.week] ||= { week: r.week })[r.model] = r[metricKey]; return acc; }, {}));
  const tlModels = [...new Set((timeline || []).map((r) => r.model))];
  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
        <Stat label="Resolved" value={main?.n?.toLocaleString()} sub={main?.sufficient ? "sufficient evidence" : "insufficient evidence"} tone={main?.sufficient ? undefined : "amber"} />
        {cat ? <>
          <Stat label="Brier" value={num(main?.brier, 4)} sub="lower is better" tone="signal" />
          <Stat label="Log loss" value={num(main?.log_loss, 4)} />
          <Stat label="RPS" value={num(main?.rps, 4)} />
          <Stat label="Hit rate (argmax)" value={pct(main?.accuracy)} />
        </> : <>
          <Stat label="MAE" value={num(main?.mae, 3)} tone="signal" />
          <Stat label="RMSE" value={num(main?.rmse, 3)} />
          <Stat label="Bias" value={num(main?.bias, 3)} sub="mean(pred − actual)" />
          <Stat label="Interval coverage" value={pct(main?.interval_coverage)} sub={`nominal ${pct(main?.interval_nominal, 0)}`} />
        </>}
      </div>
      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Model vs baselines (same rows)">
          <Table rows={g.models} cols={[
            { key: "model", label: "Model", render: (r) => <span>{r.model} {r.baseline && <Badge>baseline</Badge>}</span> },
            { key: "n", label: "n", num: true },
            ...(cat ? [{ key: "brier", label: "Brier", num: true, render: (r: Any) => num(r.brier, 4) }, { key: "log_loss", label: "Log loss", num: true, render: (r: Any) => num(r.log_loss, 4) }, { key: "accuracy", label: "Hit", num: true, render: (r: Any) => pct(r.accuracy) }]
              : [{ key: "mae", label: "MAE", num: true, render: (r: Any) => num(r.mae, 3) }, { key: "rmse", label: "RMSE", num: true, render: (r: Any) => num(r.rmse, 3) }, { key: "threshold_brier", label: "Thr. Brier", num: true, render: (r: Any) => num(r.threshold_brier, 4) }, { key: "interval_coverage", label: "Coverage", num: true, render: (r: Any) => pct(r.interval_coverage) }]),
          ]} />
          {g.market_benchmark && (
            <div className="mt-3 text-xs text-ink-300">
              Closing-market benchmark on {g.market_benchmark.n} matches: market Brier <span className="num">{num(g.market_benchmark.market.brier, 4)}</span> vs model <span className="num">{num(g.market_benchmark.model_same_matches.brier, 4)}</span>. Lower is better; markets are a strong benchmark.
            </div>
          )}
        </Card>
        <Card title={cat ? "Calibration (all classes)" : "Threshold calibration"}>
          {main?.calibration?.length ? <Calibration bins={main.calibration} /> : <Empty>No calibration data</Empty>}
          <div className="text-xs text-ink-500">Points on the diagonal mean predicted probabilities match observed frequencies. Point size = sample count.</div>
        </Card>
      </div>
      <div className="grid gap-6 lg:grid-cols-2">
        <Card title={`${cat ? "Brier" : "MAE"} by week`}>
          {tlData.length ? <SimpleLine data={tlData as Any[]} x="week" lines={tlModels.map((m) => ({ key: m as string, name: m as string }))} /> : <Empty>No timeline</Empty>}
        </Card>
        <Card title="By competition">
          <Table rows={g.by_competition} cols={[{ key: "competition", label: "Competition" }, { key: "n", label: "n", num: true },
            ...(cat ? [{ key: "brier", label: "Brier", num: true, render: (r: Any) => num(r.brier, 4) }] : [{ key: "mae", label: "MAE", num: true, render: (r: Any) => num(r.mae, 3) }, { key: "interval_coverage", label: "Coverage", num: true, render: (r: Any) => pct(r.interval_coverage) }]),
            { key: "sufficient", label: "", render: (r) => r.sufficient ? null : <Badge tone="border-amber/40 text-amber bg-amber/10">low n</Badge> }]} />
        </Card>
      </div>
      {g.by_horizon && (
        <Card title="By prediction horizon">
          <Table rows={g.by_horizon} cols={[{ key: "horizon", label: "Hours before start" }, { key: "n", label: "n", num: true }, { key: cat ? "brier" : "mae", label: cat ? "Brier" : "MAE", num: true }]} />
        </Card>
      )}
    </div>
  );
}
