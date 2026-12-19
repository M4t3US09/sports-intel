"use client";
import { Suspense } from "react";
import { useSearchParams } from "next/navigation";
import { Loading } from "@/components/ui";
import MatchView from "@/components/views/matches-view";

function Inner() {
  const id = useSearchParams().get("id") || "";
  return id ? <MatchView id={id} key={id} /> : null;
}

export default function Page() {
  return <Suspense fallback={<Loading />}><Inner /></Suspense>;
}
