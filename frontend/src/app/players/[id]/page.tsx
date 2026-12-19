"use client";
import { useParams } from "next/navigation";
import PlayerView from "@/components/views/players-view";

export default function Page() {
  const { id } = useParams<{ id: string }>();
  return <PlayerView id={id} />;
}
