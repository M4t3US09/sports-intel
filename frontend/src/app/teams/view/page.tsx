"use client";
import { Suspense } from "react";
import { useSearchParams } from "next/navigation";
import { Loading } from "@/components/ui";
import TeamView from "@/components/views/teams-view";

function Inner() {
  const id = useSearchParams().get("id") || "";
  return id ? <TeamView id={id} key={id} /> : null;
}

export default function Page() {
  return <Suspense fallback={<Loading />}><Inner /></Suspense>;
}
