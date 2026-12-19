"use client";
import { useParams } from "next/navigation";
import TeamView from "@/components/views/teams-view";

export default function Page() {
  const { id } = useParams<{ id: string }>();
  return <TeamView id={id} />;
}
