"use client";
import { useState } from "react";
import MatchList from "@/components/match-list";
import { PageHeader, Tabs } from "@/components/ui";

export default function Matches() {
  const [sport, setSport] = useState("nba");
  return (
    <div className="space-y-6">
      <PageHeader title="Match Centre" kicker="Fixtures, results and match analysis">
        <Tabs value={sport} onChange={setSport} tabs={[{ key: "nba", label: "NBA" }, { key: "football", label: "Football" }]} />
      </PageHeader>
      <MatchList key={sport} sport={sport} />
    </div>
  );
}
