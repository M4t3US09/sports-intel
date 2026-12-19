"use client";
import { useState } from "react";
import { Any, useApi } from "@/lib/api";
import MatchList, { FOOTBALL_COMPS } from "@/components/match-list";
import { Card, ErrorBox, Loading, Note, PageHeader, Select, Table, TeamChip } from "@/components/ui";

export default function Football() {
  const [comp, setComp] = useState("por.1");
  const st = useApi<Any>(`/football/standings?competition=${comp}`);
  return (
    <div className="space-y-6">
      <PageHeader title="Football Intelligence" kicker="Domestic leagues and UEFA competitions">
        <Select value={comp} onChange={setComp} options={FOOTBALL_COMPS.filter((c) => c.value)} />
      </PageHeader>
      <div className="grid gap-6 xl:grid-cols-5">
        <div className="xl:col-span-3"><MatchList sport="football" fixedComp={comp} key={comp} /></div>
        <Card title="Table" className="xl:col-span-2">
          {st.loading ? <Loading /> : st.error ? <ErrorBox error={st.error} /> : (
            <>
              <Table rows={st.data?.rows?.map((r: Any, i: number) => ({ ...r, pos: i + 1 }))} cols={[
                { key: "pos", label: "#", num: true }, { key: "team", label: "Team", render: (r) => <TeamChip t={r.team} /> },
                { key: "p", label: "P", num: true }, { key: "w", label: "W", num: true }, { key: "d", label: "D", num: true }, { key: "l", label: "L", num: true },
                { key: "gd", label: "GD", num: true }, { key: "pts", label: "Pts", num: true },
              ]} />
              <div className="mt-2"><Note>{st.data?.note}</Note></div>
            </>
          )}
        </Card>
      </div>
    </div>
  );
}
