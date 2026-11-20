"use client";

import { useEffect, useSyncExternalStore } from "react";
import type { AuthUser } from "./contracts";

/**
 * Signed-in user, shared by every component (navbar, /connexion, /analyser).
 * The session token lives in an httpOnly cookie that scripts cannot read: we only ask /api/auth/me who we are.
 * undefined = not checked yet, null = signed out.
 */
let current: AuthUser | null | undefined;
let loading: Promise<void> | null = null;
const listeners = new Set<() => void>();

function set(u: AuthUser | null) {
  current = u;
  listeners.forEach((l) => l());
}

export function refreshUser(): Promise<void> {
  loading ??= fetch("/api/auth/me", { cache: "no-store" })
    .then((r) => (r.ok ? r.json() : { user: null }))
    .then((d: { user: AuthUser | null }) => set(d.user ?? null))
    .catch(() => set(null))
    .finally(() => { loading = null; });
  return loading;
}

export async function login(email: string, password: string): Promise<AuthUser> {
  const res = await fetch("/api/auth/login", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ email, password }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    if (res.status === 400) throw new Error("Saisissez une adresse email valide et votre mot de passe.");
    throw new Error(data?.message ?? `Erreur ${res.status}`);
  }
  set(data.user);
  return data.user;
}

/** Creates an account (role "analyst") and signs it in. Server messages are already in French. */
export async function register(name: string, email: string, password: string): Promise<AuthUser> {
  const res = await fetch("/api/auth/register", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ name, email, password }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data?.message ?? `Erreur ${res.status}`);
  set(data.user);
  return data.user;
}

export async function logout() {
  await fetch("/api/auth/logout", { method: "POST" }).catch(() => undefined);
  set(null);
}

/** Current user; triggers the first check on mount. */
export function useUser(): AuthUser | null | undefined {
  const u = useSyncExternalStore(
    (l) => { listeners.add(l); return () => listeners.delete(l); },
    () => current,
    () => undefined,
  );
  useEffect(() => { if (current === undefined) void refreshUser(); }, []);
  return u;
}

/** Only same-site paths after login (no open redirect to another domain). */
export function safeNext(next: string | null | undefined): string {
  return next && next.startsWith("/") && !next.startsWith("//") && !next.startsWith("/\\") ? next : "/analyse";
}
