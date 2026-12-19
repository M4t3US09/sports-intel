"use client";
import AssistantChat from "@/components/assistant-chat";
import { Card, Note, PageHeader } from "@/components/ui";

export default function Assistant() {
  return (
    <div className="space-y-6">
      <PageHeader title="AI Sports Assistant" kicker="Natural-language search, grounded in platform data" />
      <div className="grid gap-6 lg:grid-cols-3">
        <Card className="h-[70vh] lg:col-span-2"><AssistantChat /></Card>
        <div className="space-y-3">
          <Note>The assistant parses your question into a structured query (player, team, stat, threshold, window), runs it against the database and models, and returns the computed answer. Follow-ups like &quot;what about assists?&quot; reuse the previous context.</Note>
          <Note>If an Anthropic API key is configured on the backend, Claude can help parse unusual phrasing and rephrase answers, using only the computed facts. Without a key the rule-based engine is used. No data is invented either way.</Note>
          <Note tone="warn">The assistant never gives betting picks, stakes or wagering instructions.</Note>
        </div>
      </div>
    </div>
  );
}
