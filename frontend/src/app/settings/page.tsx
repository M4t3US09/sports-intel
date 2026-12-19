"use client";
import { useEffect, useState } from "react";
import { Any, api, dt, getToken, useApi } from "@/lib/api";
import { Badge, Button, Card, ErrorBox, Input, Loading, Note, PageHeader, Table } from "@/components/ui";
import { STATIC } from "@/lib/links";
import { lock } from "@/lib/static-api";

export default function Settings() {
  const prov = useApi("/meta/providers");
  const runs = useApi<Any[]>("/meta/ingestion?limit=30");
  const models = useApi<Any[]>("/meta/models");
  return (
    <div className="space-y-6">
      <PageHeader title="Settings & Data Sources" kicker="Providers, freshness, models and account" />
      <div className="grid gap-6 lg:grid-cols-3">
        {STATIC ? <><Device /><Updates /></> : <><Account /><Jobs /></>}
        <Card title="Runtime">
          {prov.data && (
            <div className="space-y-1 text-sm">
              <div>Database: <span className="num">{prov.data.settings.database}</span></div>
              <div>Cache: <span className="num">{prov.data.settings.cache}</span></div>
              <div>Scheduler: {STATIC ? "scheduled GitHub Actions job (about hourly)" : prov.data.settings.scheduler_enabled ? "enabled" : "disabled (run jobs manually)"}</div>
              <div>Assistant LLM: <span className="num">{prov.data.settings.llm_model}</span> {prov.data.providers.find((p: Any) => p.key === "anthropic")?.configured ? "" : "(not configured)"}</div>
            </div>
          )}
        </Card>
      </div>
      <Card title="Data providers">
        {prov.loading ? <Loading /> : prov.error ? <ErrorBox error={prov.error} /> : (
          <Table rows={prov.data?.providers} cols={[
            { key: "name", label: "Provider" }, { key: "kind", label: "Kind" },
            { key: "configured", label: "Status", render: (r) => r.configured ? <Badge tone="border-signal/40 text-signal bg-signal/10">active</Badge> : <Badge tone="border-amber/40 text-amber bg-amber/10">needs {r.env}</Badge> },
            { key: "notes", label: "Notes", render: (r) => <span className="text-xs text-ink-300">{r.notes}</span> },
          ]} />
        )}
        <div className="mt-3"><Note>API keys are read only by the backend from <code>backend/.env</code>; they are never sent to the browser. This page only shows whether each key is present.</Note></div>
      </Card>
      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Ingestion runs">
          {runs.loading ? <Loading /> : (
            <Table rows={runs.data} cols={[
              { key: "competition", label: "Comp." }, { key: "status", label: "Status", render: (r) => <Badge tone={r.status === "ok" ? "border-signal/40 text-signal bg-signal/10" : r.status === "failed" ? "border-rose/40 text-rose bg-rose/10" : undefined}>{r.status}</Badge> },
              { key: "finished_at", label: "Finished", render: (r) => <span className="text-xs">{dt(r.finished_at)}</span> },
              { key: "written", label: "Written", num: true }, { key: "rejected", label: "Rejected", num: true },
            ]} />
          )}
        </Card>
        <Card title="Model registry">
          {models.loading ? <Loading /> : (
            <Table rows={models.data} cols={[
              { key: "key", label: "Model", render: (r) => <span>{r.key} {r.is_baseline && <Badge>baseline</Badge>}</span> }, { key: "version", label: "v" },
              { key: "training_rows", label: "Rows", num: true }, { key: "trained_at", label: "Trained", render: (r) => <span className="text-xs">{dt(r.trained_at)}</span> },
            ]} />
          )}
        </Card>
      </div>
    </div>
  );
}

function Device() {
  return (
    <Card title="This device">
      <div className="space-y-2 text-sm text-ink-300">
        <p>No account is needed. The access code unlocks the data on this device, and saved analyses are stored on this device only.</p>
        <Button onClick={() => { lock(); window.location.reload(); }}>Lock this device</Button>
      </div>
    </Card>
  );
}

function Updates() {
  const st = useApi("/meta/jobs");
  return (
    <Card title="Automatic updates">
      <div className="space-y-1 text-sm text-ink-300">
        <div>Last update: <span className="num">{dt(st.data?.last_update)}</span></div>
        <div>Latest provider data: <span className="num">{dt(st.data?.data_freshness)}</span></div>
        <p className="text-xs text-ink-500">A scheduled GitHub job refreshes results, injuries, odds and predictions about every hour, without any computer of yours.</p>
      </div>
    </Card>
  );
}

function Account() {
  const [user, setUser] = useState<Any>(null);
  const [email, setEmail] = useState("");
  const [pw, setPw] = useState("");
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { if (getToken()) api("/auth/me").then(setUser).catch(() => localStorage.removeItem("si_token")); }, []);
  async function go(kind: "login" | "register") {
    setErr(null);
    try {
      const r = await api(`/auth/${kind}`, { method: "POST", body: JSON.stringify({ email, password: pw }) });
      localStorage.setItem("si_token", r.token); setUser(r.user); setPw("");
    } catch (e: Any) { setErr(e.message); }
  }
  return (
    <Card title="Account">
      {user ? (
        <div className="space-y-2 text-sm">
          <div>{user.email} <Badge>{user.role}</Badge></div>
          <Button onClick={() => { localStorage.removeItem("si_token"); setUser(null); }}>Sign out</Button>
        </div>
      ) : (
        <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); go("login"); }}>
          <Input value={email} onChange={(e) => setEmail(e.target.value)} placeholder="Email" className="w-full" autoComplete="username" />
          <Input value={pw} onChange={(e) => setPw(e.target.value)} type="password" placeholder="Password (8+ characters)" className="w-full" autoComplete="current-password" />
          <div className="flex gap-2"><Button type="submit" tone="primary">Sign in</Button><Button onClick={() => go("register")}>Create account</Button></div>
          {err && <ErrorBox error={err} />}
          <div className="text-xs text-ink-500">The first account created becomes admin. Browsing works without an account; saving analyses and running jobs need one.</div>
        </form>
      )}
    </Card>
  );
}

function Jobs() {
  const st = useApi("/meta/jobs");
  const [msg, setMsg] = useState<string | null>(null);
  async function run(name: string) {
    setMsg(null);
    try { await api(`/meta/jobs/${name}`, { method: "POST" }); setMsg(`Started ${name}`); st.reload(); } catch (e: Any) { setMsg(e.message); }
  }
  return (
    <Card title="Jobs (admin)">
      <div className="mb-2 text-sm">Running: <span className="num">{st.data?.running || "none"}</span></div>
      <div className="flex flex-wrap gap-2">
        {[["sync", "Sync data + predict"], ["predict", "Store predictions"], ["resolve", "Resolve outcomes"], ["backtest", "Run backtest"], ["train", "Retrain player model"]].map(([k, l]) => <Button key={k} onClick={() => run(k)}>{l}</Button>)}
      </div>
      {msg && <div className="mt-2 text-xs text-ink-300">{msg}</div>}
      {st.data?.last && <div className="mt-2 text-xs text-ink-500">Last: {st.data.last.job} {st.data.last.error ? `failed: ${st.data.last.error}` : "completed"}</div>}
    </Card>
  );
}
