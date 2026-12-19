"use client";
import { useEffect, useRef, useState } from "react";
import { Gauge, Lock } from "lucide-react";
import { useRouter } from "next/navigation";
import { STATIC } from "@/lib/links";
import { unlock } from "@/lib/static-api";

export default function Gate() {
  const router = useRouter();
  const [digits, setDigits] = useState<string[]>(Array(6).fill(""));
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const refs = useRef<(HTMLInputElement | null)[]>([]);
  useEffect(() => { refs.current[0]?.focus(); }, []);

  async function submit(code: string) {
    setBusy(true); setErr(null);
    try {
      const next = new URLSearchParams(window.location.search).get("next");
      const target = next && next.startsWith("/") && !next.startsWith("//") ? next : "/";
      if (STATIC) { // serverless build: the code is the decryption key for the data
        let ok = false;
        try { ok = await unlock(code); } catch (e) { setErr((e as Error).message); setDigits(Array(6).fill("")); return; }
        if (ok) { router.replace(target); return; }
        await new Promise((r) => setTimeout(r, 600));
        setErr("Wrong code.");
        setDigits(Array(6).fill(""));
        refs.current[0]?.focus();
        return;
      }
      const r = await fetch("/gate/verify", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ code }) });
      if (r.ok) {
        window.location.href = target;
        return;
      }
      setErr((await r.json().catch(() => ({}))).detail || "Wrong code.");
      setDigits(Array(6).fill(""));
      refs.current[0]?.focus();
    } finally { setBusy(false); }
  }

  function setAt(i: number, v: string) {
    const clean = v.replace(/\D/g, "");
    if (clean.length > 1) { // pasted the whole code
      const d = clean.slice(0, 6).split("");
      const full = [...d, ...Array(6 - d.length).fill("")];
      setDigits(full);
      if (d.length === 6) submit(d.join(""));
      else refs.current[d.length]?.focus();
      return;
    }
    const n = [...digits]; n[i] = clean; setDigits(n);
    if (clean && i < 5) refs.current[i + 1]?.focus();
    if (clean && n.every((x) => x)) submit(n.join(""));
  }

  return (
    <div className="fixed inset-0 z-[100] flex items-center justify-center bg-ink-950 grid-bg px-4">
      <div className="w-full max-w-sm rounded-2xl border border-ink-700 bg-ink-900 p-8 text-center shadow-2xl">
        <div className="mx-auto mb-4 flex h-12 w-12 items-center justify-center rounded-full bg-signal/10"><Gauge className="h-6 w-6 text-signal" /></div>
        <h1 className="text-lg font-semibold">Sports Intelligence</h1>
        <p className="mt-1 flex items-center justify-center gap-1.5 text-sm text-ink-500"><Lock className="h-3.5 w-3.5" /> Enter the 6-digit access code</p>
        <form className="mt-6 flex justify-center gap-2" onSubmit={(e) => { e.preventDefault(); if (digits.every((d) => d)) submit(digits.join("")); }}>
          {digits.map((d, i) => (
            <input key={i} ref={(el) => { refs.current[i] = el; }} value={d} inputMode="numeric" autoComplete="one-time-code" maxLength={6} disabled={busy}
              aria-label={`Digit ${i + 1}`}
              onChange={(e) => setAt(i, e.target.value)}
              onKeyDown={(e) => { if (e.key === "Backspace" && !d && i > 0) refs.current[i - 1]?.focus(); }}
              className="num h-12 w-11 rounded-lg border border-ink-700 bg-ink-850 text-center text-xl outline-none focus:border-signal/70" />
          ))}
        </form>
        {err && <p className="mt-4 text-sm text-rose">{err}</p>}
        <p className="mt-6 text-[11px] text-ink-500">Private platform. Access is limited to invited users.</p>
      </div>
    </div>
  );
}
