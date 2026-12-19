"use client";
import { useParams } from "next/navigation";
import MatchView from "@/components/views/matches-view";

export default function Page() {
  const { id } = useParams<{ id: string }>();
  return <MatchView id={id} />;
}
