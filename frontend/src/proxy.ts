import { NextRequest, NextResponse } from "next/server";
import { GATE_COOKIE, validToken } from "@/lib/gate";

// Every page and every /api call requires a valid access-gate cookie.
export async function proxy(req: NextRequest) {
  if (await validToken(req.cookies.get(GATE_COOKIE)?.value)) return NextResponse.next();
  const { pathname, search } = req.nextUrl;
  if (pathname.startsWith("/api/")) return NextResponse.json({ detail: "access code required" }, { status: 401 });
  const url = req.nextUrl.clone();
  url.pathname = "/gate";
  url.search = pathname === "/" ? "" : `?next=${encodeURIComponent(pathname + search)}`;
  return NextResponse.redirect(url);
}

export const config = {
  matcher: ["/((?!gate|_next/static|_next/image|favicon.ico).*)"],
};
