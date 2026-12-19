"use client";
import { useState } from "react";
import { Bookmark, Check } from "lucide-react";
import { Any, api, getToken } from "@/lib/api";

export default function SaveButton({ title, kind, payload }: { title: string; kind: string; payload: Any }) {
  const [state, setState] = useState<"idle" | "saved" | "error">("idle");
  const [msg, setMsg] = useState("");
  async function save() {
    if (!getToken()) { setState("error"); setMsg("Sign in under Settings to save analyses"); return; }
    try {
      await api("/saved", { method: "POST", body: JSON.stringify({ title, kind, payload }) });
      setState("saved");
    } catch (e: Any) { setState("error"); setMsg(e.message); }
  }
  return (
    <span className="inline-flex items-center gap-2">
      <button onClick={save} className="inline-flex items-center gap-1.5 rounded-lg border border-ink-700 bg-ink-850 px-3 py-1.5 text-xs hover:border-ink-500">
        {state === "saved" ? <Check className="h-3.5 w-3.5 text-signal" /> : <Bookmark className="h-3.5 w-3.5" />} {state === "saved" ? "Saved" : "Save"}
      </button>
      {state === "error" && <span className="text-xs text-amber">{msg}</span>}
    </span>
  );
}
