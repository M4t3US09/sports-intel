// Access-gate session tokens: "<expiry-ms>.<hmac>" signed with ACCESS_SECRET + ACCESS_CODE,
// so changing the code in .env.local signs everyone out. Uses Web Crypto (works in proxy and route handlers).
export const GATE_COOKIE = "si_gate";
export const GATE_DAYS = 30;

const enc = new TextEncoder();

async function hmac(data: string): Promise<string> {
  const secret = `${process.env.ACCESS_SECRET || ""}:${process.env.ACCESS_CODE || ""}`;
  const key = await crypto.subtle.importKey("raw", enc.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const sig = await crypto.subtle.sign("HMAC", key, enc.encode(data));
  return Array.from(new Uint8Array(sig), (b) => b.toString(16).padStart(2, "0")).join("");
}

export async function makeToken(): Promise<string> {
  const exp = String(Date.now() + GATE_DAYS * 864e5);
  return `${exp}.${await hmac(exp)}`;
}

export async function validToken(token: string | undefined): Promise<boolean> {
  if (!token || !process.env.ACCESS_SECRET || !process.env.ACCESS_CODE) return false;
  const [exp, sig] = token.split(".");
  if (!exp || !sig || Number(exp) < Date.now()) return false;
  const expected = await hmac(exp);
  if (expected.length !== sig.length) return false;
  let diff = 0;
  for (let i = 0; i < sig.length; i++) diff |= expected.charCodeAt(i) ^ sig.charCodeAt(i);
  return diff === 0;
}
