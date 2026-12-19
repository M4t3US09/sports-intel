import { timingSafeEqual, createHash } from "node:crypto";
import { NextRequest, NextResponse } from "next/server";
import { GATE_COOKIE, GATE_DAYS, makeToken } from "@/lib/gate";

// Brute-force protection: 5 wrong codes per visitor per 15 minutes, and 30 wrong codes in total
// per 15 minutes locks the gate for everyone until the window passes.
const WINDOW = 15 * 60 * 1000;
const PER_IP = 5;
const GLOBAL = 30;
const fails = new Map<string, number[]>();

function recent(key: string) {
  const now = Date.now();
  const list = (fails.get(key) || []).filter((t) => now - t < WINDOW);
  fails.set(key, list);
  return list;
}

const digest = (s: string) => createHash("sha256").update(s).digest();

export async function POST(req: NextRequest) {
  const code = process.env.ACCESS_CODE;
  if (!code || !process.env.ACCESS_SECRET) return NextResponse.json({ detail: "Access gate is not configured on the server." }, { status: 500 });
  const ip = req.headers.get("cf-connecting-ip") || req.headers.get("x-forwarded-for")?.split(",")[0].trim() || "local";
  if (recent(ip).length >= PER_IP || recent("*").length >= GLOBAL) {
    return NextResponse.json({ detail: "Too many attempts. Try again in 15 minutes." }, { status: 429 });
  }
  let given = "";
  try { given = String((await req.json()).code ?? ""); } catch { /* empty body */ }
  if (!/^\d{6}$/.test(given) || !timingSafeEqual(digest(given), digest(code))) {
    recent(ip).push(Date.now());
    recent("*").push(Date.now());
    await new Promise((r) => setTimeout(r, 600));
    return NextResponse.json({ detail: "Wrong code." }, { status: 401 });
  }
  const res = NextResponse.json({ ok: true });
  const https = req.headers.get("x-forwarded-proto") === "https" || req.nextUrl.protocol === "https:";
  res.cookies.set(GATE_COOKIE, await makeToken(), { httpOnly: true, sameSite: "lax", secure: https, path: "/", maxAge: GATE_DAYS * 86400 });
  return res;
}
