"use client";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { Send } from "lucide-react";
import { Any, api } from "@/lib/api";
import { Table } from "./ui";

const EXAMPLES = [
  "Which players scored 25+ points in 7 of their last 10 games?",
  "Most consistent rebounders",
  "Austin Reaves points next game",
  "What about assists?",
  "Compare Arsenal and Liverpool",
  "Football teams with increasing corners",
  "Show me interesting patterns",
];

type Msg = { role: "user" | "assistant"; text: string; res?: Any };

export default function AssistantChat({ compact = false }: { compact?: boolean }) {
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [sid, setSid] = useState<string | null>(null);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => { setSid(sessionStorage.getItem("si_assistant")); }, []);
  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth" }); }, [msgs]);

  async function ask(text: string) {
    if (!text.trim() || busy) return;
    setMsgs((m) => [...m, { role: "user", text }]); setQ(""); setBusy(true);
    try {
      const r = await api("/assistant/ask", { method: "POST", body: JSON.stringify({ question: text, session_id: sid }) });
      setSid(r.session_id); sessionStorage.setItem("si_assistant", r.session_id);
      setMsgs((m) => [...m, { role: "assistant", text: r.answer, res: r }]);
    } catch (e: Any) {
      setMsgs((m) => [...m, { role: "assistant", text: `Error: ${e.message}` }]);
    } finally { setBusy(false); }
  }

  return (
    <div className="flex h-full flex-col">
      <div className="flex-1 space-y-3 overflow-y-auto pr-1">
        {!msgs.length && (
          <div className="space-y-2">
            <p className="text-sm text-ink-300">Ask about players, teams, matches or patterns. Answers are computed from the platform database; nothing is invented, and estimates come with uncertainty.</p>
            <div className="flex flex-wrap gap-1.5">
              {EXAMPLES.map((e) => <button key={e} onClick={() => ask(e)} className="rounded-full border border-ink-700 px-2.5 py-1 text-xs text-ink-300 hover:border-signal/50 hover:text-ink-100">{e}</button>)}
            </div>
          </div>
        )}
        {msgs.map((m, i) => (
          <div key={i} className={m.role === "user" ? "ml-8 rounded-lg bg-ink-800 px-3 py-2 text-sm" : "mr-2 rounded-lg border border-ink-700 bg-ink-900 px-3 py-2 text-sm"}>
            <div className="whitespace-pre-wrap leading-relaxed">{m.text}</div>
            {m.res && <Extra r={m.res} compact={compact} />}
          </div>
        ))}
        {busy && <div className="text-xs text-ink-500">Computing from data…</div>}
        <div ref={end} />
      </div>
      <form onSubmit={(e) => { e.preventDefault(); ask(q); }} className="mt-3 flex gap-2">
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Ask a question…" className="flex-1 rounded-lg border border-ink-700 bg-ink-900 px-3 py-2 text-sm outline-none focus:border-signal/60" />
        <button className="rounded-lg bg-signal px-3 text-ink-950 disabled:opacity-50" disabled={busy}><Send className="h-4 w-4" /></button>
      </form>
    </div>
  );
}

function Extra({ r, compact }: { r: Any; compact: boolean }) {
  const meta = (
    <div className="mt-2 flex flex-wrap gap-2 text-[10px] text-ink-500">
      <span>intent: {r.parsed?.intent}</span>
      {r.parsed?.stat && <span>stat: {r.parsed.stat}</span>}
      {r.parsed?.entities?.length > 0 && <span>entities: {r.parsed.entities.map((e: Any) => e.name).join(", ")}</span>}
      {r.phrased_by === "llm" && <span>phrased by Claude from computed facts</span>}
      {r.link && <Link href={r.link} className="text-signal hover:underline">open details →</Link>}
    </div>
  );
  if (r.kind === "table" && Array.isArray(r.data) && !compact) {
    const keys = Object.keys(r.data[0] || {}).filter((k) => !k.endsWith("_id") && k !== "last_game").slice(0, 7);
    return <div className="mt-2">{meta}<Table rows={r.data} max={15} cols={keys.map((k) => ({ key: k, label: k.replace(/_/g, " "), num: typeof r.data[0][k] === "number" }))} /></div>;
  }
  return meta;
}
