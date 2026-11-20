"use client";

import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { login, logout, register, safeNext, useUser } from "@/lib/auth";

type Mode = "connexion" | "inscription";

const input = "w-full border border-[var(--line-strong)] bg-[var(--card)] px-3 py-2.5";

/** Same rules as auth-service (services/auth-service/src/auth.controller.ts, passwordProblem). */
function rules(password: string, confirm: string) {
  return [
    { ok: password.length >= 10, label: "Au moins 10 caractères" },
    { ok: /[A-Za-zÀ-ÿ]/.test(password) && /[0-9]/.test(password), label: "Des lettres et des chiffres" },
    { ok: password.length > 0 && password === confirm, label: "Les deux mots de passe sont identiques" },
  ];
}

function PasswordField({ id, label, value, onChange, autoComplete, describedBy }: {
  id: string; label: string; value: string; onChange: (v: string) => void; autoComplete: string; describedBy?: string;
}) {
  const [show, setShow] = useState(false);
  return (
    <div>
      <label htmlFor={id} className="mb-1.5 block text-sm font-bold">{label}</label>
      <div className="flex">
        <input id={id} type={show ? "text" : "password"} autoComplete={autoComplete} required value={value}
          onChange={(e) => onChange(e.target.value)} aria-describedby={describedBy} className={input} />
        <button type="button" onClick={() => setShow((v) => !v)} aria-pressed={show} aria-controls={id}
          className="border border-l-0 border-[var(--line-strong)] px-3 text-sm font-semibold">
          {show ? "Masquer" : "Afficher"}
        </button>
      </div>
    </div>
  );
}

/** Account card: "Se connecter" / "Créer un compte" tabs (URL ?mode=inscription opens the second one). */
export function AuthPanel() {
  const router = useRouter();
  const path = usePathname();
  const params = useSearchParams();
  const next = safeNext(params.get("next"));
  const user = useUser();
  const [mode, setMode] = useState<Mode>(params.get("mode") === "inscription" ? "inscription" : "connexion");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const first = useRef<HTMLInputElement>(null);

  // Focus the first field on desktop only: on a phone it would scroll the drop away and pop the keyboard open.
  useEffect(() => {
    if (window.matchMedia("(min-width: 1024px) and (pointer: fine)").matches) first.current?.focus({ preventScroll: true });
  }, [mode]);

  function switchTo(m: Mode) {
    setMode(m); setError(""); setPassword(""); setConfirm("");
    const q = new URLSearchParams(params.toString());
    if (m === "inscription") q.set("mode", "inscription"); else q.delete("mode");
    router.replace(`${path}${q.size ? `?${q}` : ""}`, { scroll: false });
  }

  const checks = rules(password, confirm);
  const canSubmit = mode === "connexion"
    ? !!email && !!password
    : name.trim().length >= 2 && !!email && checks.every((c) => c.ok);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!canSubmit) return;
    setBusy(true); setError("");
    try {
      if (mode === "connexion") await login(email, password);
      else await register(name.trim(), email, password);
      router.push(next);
      router.refresh();
    } catch (err) {
      setError((err as Error).message);
      if (mode === "connexion") setPassword("");
    } finally {
      setBusy(false);
    }
  }

  if (user) {
    return (
      <div>
        <p className="label-mono text-[12px] text-azure">Compte</p>
        <p className="font-display mt-3 text-3xl">Vous êtes connecté</p>
        <p className="mt-2 text-soft">{user.name} · {user.email}</p>
        <div className="mt-6 grid grid-cols-2 gap-2">
          <Link href={next} className="bg-ink py-3 text-center font-bold text-paper">Continuer</Link>
          <button type="button" onClick={() => logout()} className="border-2 border-ink py-3 font-bold">Se déconnecter</button>
        </div>
      </div>
    );
  }

  const tabs: { id: Mode; label: string }[] = [
    { id: "connexion", label: "Se connecter" },
    { id: "inscription", label: "Créer un compte" },
  ];

  return (
    <div>
      <div role="tablist" aria-label="Compte" className="grid grid-cols-2 gap-1 bg-[var(--bg-2)] p-1">
        {tabs.map((t) => (
          <button key={t.id} type="button" role="tab" id={`tab-${t.id}`} aria-selected={mode === t.id} aria-controls="auth-form"
            onClick={() => switchTo(t.id)}
            className={`py-2.5 text-sm font-bold transition-colors ${mode === t.id ? "bg-ink text-paper" : "hover:bg-[var(--card)]"}`}>
            {t.label}
          </button>
        ))}
      </div>

      <h1 className="font-display mt-6 text-[clamp(2rem,3.6vw,2.6rem)]">{mode === "connexion" ? "Se connecter" : "Créer un compte"}</h1>
      <p className="mt-2 text-sm text-soft">
        {mode === "connexion"
          ? "Lancez une analyse, approuvez-la et validez les digues trouvées par l'IA."
          : "Un compte analyste gratuit pour lancer des analyses et valider les digues. Vos décisions sont enregistrées à votre nom."}
      </p>

      <form id="auth-form" role="tabpanel" aria-labelledby={`tab-${mode}`} onSubmit={submit} className="mt-6 space-y-4" noValidate>
        {mode === "inscription" && (
          <div>
            <label htmlFor="name" className="mb-1.5 block text-sm font-bold">Nom complet</label>
            <input id="name" ref={first} autoComplete="name" required maxLength={80} value={name}
              onChange={(e) => setName(e.target.value)} className={input} />
          </div>
        )}
        <div>
          <label htmlFor="email" className="mb-1.5 block text-sm font-bold">Email</label>
          <input id="email" ref={mode === "connexion" ? first : undefined} type="email" autoComplete={mode === "connexion" ? "username" : "email"}
            required maxLength={254} value={email} onChange={(e) => setEmail(e.target.value)} className={input} />
        </div>
        <PasswordField id="password" label="Mot de passe" value={password} onChange={setPassword}
          autoComplete={mode === "connexion" ? "current-password" : "new-password"}
          describedBy={mode === "inscription" ? "password-rules" : undefined} />
        {mode === "inscription" && (
          <>
            <PasswordField id="confirm" label="Confirmer le mot de passe" value={confirm} onChange={setConfirm} autoComplete="new-password" />
            <ul id="password-rules" className="space-y-1 text-xs" aria-live="polite">
              {checks.map((c) => (
                <li key={c.label} className={`flex items-center gap-2 ${c.ok ? "text-leaf" : "text-soft"}`}>
                  <span aria-hidden="true" className="w-3 text-center font-bold">{c.ok ? "✓" : "·"}</span>
                  {c.label}<span className="sr-only">{c.ok ? " : respecté" : " : pas encore"}</span>
                </li>
              ))}
            </ul>
          </>
        )}

        {error && <p role="alert" className="text-sm font-semibold text-terracotta">{error}</p>}

        <button type="submit" disabled={busy || !canSubmit}
          className="w-full bg-terracotta py-3 font-bold text-white transition hover:bg-brick disabled:opacity-50">
          {busy ? (mode === "connexion" ? "Connexion…" : "Création du compte…") : mode === "connexion" ? "Se connecter" : "Créer mon compte"}
        </button>

        <p className="text-center text-sm text-soft">
          {mode === "connexion" ? "Pas encore de compte ? " : "Déjà un compte ? "}
          <button type="button" onClick={() => switchTo(mode === "connexion" ? "inscription" : "connexion")}
            className="font-semibold text-ink underline underline-offset-2">
            {mode === "connexion" ? "Créer un compte" : "Se connecter"}
          </button>
        </p>
      </form>
    </div>
  );
}
