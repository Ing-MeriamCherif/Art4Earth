/**
 * Same-origin proxy to the API gateway: the browser only talks to the frontend's origin,
 * the gateway URL stays internal (GATEWAY_URL, read at runtime, e.g. http://api-gateway:4000).
 */
import type { NextRequest } from "next/server";

export const dynamic = "force-dynamic";

const ALLOWED = /^(health|stats|top|circuit|model|jessour(\/J\d{4,6})?|reports|analyses(\/[0-9a-f-]{36}(\/(decision|review))?)?|trust|auth\/(register|login|logout|me)|crops\/J\d{4,6}|art\/[a-z0-9_]+\.(png|json))$/;

async function forward(req: NextRequest, path: string[]) {
  const sub = path.join("/");
  if (!ALLOWED.test(sub)) return Response.json({ message: "not found" }, { status: 404 });
  const base = process.env.GATEWAY_URL ?? "http://localhost:4000";
  const url = `${base}/api/${sub}${req.nextUrl.search}`;
  // Server-side only (not a NEXT_PUBLIC_ variable): proves to the gateway that the call comes from this proxy.
  const headers = new Headers({ "x-internal-token": process.env.INTERNAL_TOKEN ?? "" });
  // cookie: the httpOnly session cookie, read by the gateway (never by page scripts)
  for (const h of ["content-type", "accept", "x-forwarded-for", "cookie"]) {
    const v = req.headers.get(h);
    if (v) headers.set(h, v);
  }
  try {
    const res = await fetch(url, {
      method: req.method,
      headers,
      body: req.method === "GET" ? undefined : await req.arrayBuffer(),
      signal: AbortSignal.timeout(15000),
      cache: "no-store",
    });
    const out = new Headers();
    for (const h of ["content-type", "cache-control", "retry-after"]) {
      const v = res.headers.get(h);
      if (v) out.set(h, v);
    }
    for (const c of res.headers.getSetCookie()) out.append("set-cookie", c); // login / logout
    if (sub.startsWith("auth/")) out.set("cache-control", "no-store");
    return new Response(res.status === 204 ? null : res.body, { status: res.status, headers: out });
  } catch {
    return Response.json({ message: "Service momentanément indisponible." }, { status: 503 });
  }
}

export async function GET(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  return forward(req, (await ctx.params).path);
}

export async function POST(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  return forward(req, (await ctx.params).path);
}
