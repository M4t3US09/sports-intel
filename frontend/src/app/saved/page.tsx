"use client";
import Link from "next/link";
import { Trash2 } from "lucide-react";
import { Any, api, dt, getToken, useApi } from "@/lib/api";
import { Badge, Card, Empty, ErrorBox, Loading, PageHeader, Table } from "@/components/ui";

export default function Saved() {
  const signedIn = typeof window !== "undefined" && !!getToken();
  const { data, error, loading, reload } = useApi<Any[]>(signedIn ? "/saved" : null);
  return (
    <div className="space-y-6">
      <PageHeader title="Saved Analyses" kicker="Your bookmarks" />
      <Card>
        {!signedIn ? <Empty>Sign in under <Link href="/settings" className="text-signal">Settings</Link> to save and revisit analyses.</Empty>
          : loading ? <Loading /> : error ? <ErrorBox error={error} onRetry={reload} /> : (
            <Table rows={data} empty="Nothing saved yet. Use the Save button on a match, player or team page." cols={[
              { key: "title", label: "Title", render: (r) => r.payload?.href ? <Link href={r.payload.href} className="hover:text-signal">{r.title}</Link> : r.title },
              { key: "kind", label: "Type", render: (r) => <Badge>{r.kind.replace(/_/g, " ")}</Badge> },
              { key: "created_at", label: "Saved", render: (r) => <span className="text-xs text-ink-500">{dt(r.created_at)}</span> },
              { key: "x", label: "", render: (r) => <button onClick={() => api(`/saved/${r.id}`, { method: "DELETE" }).then(reload)} aria-label="Delete" className="text-ink-500 hover:text-rose"><Trash2 className="h-4 w-4" /></button> },
            ]} />
          )}
      </Card>
    </div>
  );
}
