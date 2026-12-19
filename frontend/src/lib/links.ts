// Detail-page links. The normal (server) site uses /players/123; the static phone/GitHub Pages build has no
// per-id pages, so it uses /players/view?id=123 instead (NEXT_PUBLIC_STATIC=1 at build time).
export const STATIC = process.env.NEXT_PUBLIC_STATIC === "1";
export const BASE = process.env.NEXT_PUBLIC_BASE_PATH || "";

export const playerHref = (id: number | string) => (STATIC ? `/players/view?id=${id}` : `/players/${id}`);
export const matchHref = (id: number | string) => (STATIC ? `/matches/view?id=${id}` : `/matches/${id}`);
export const teamHref = (id: number | string) => (STATIC ? `/teams/view?id=${id}` : `/teams/${id}`);
