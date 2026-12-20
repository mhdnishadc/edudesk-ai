import { useQueryClient } from "@tanstack/react-query";
import { createContext, use, useCallback, useEffect, useMemo, useState, type ReactNode } from "react";

import { onUnauthorized } from "../api/client";
import { clearSession, loadSession, saveSession, type Session } from "./session";

interface AuthValue {
  session: Session | null;
  signIn: (s: Session) => void;
  signOut: () => void;
}

const AuthContext = createContext<AuthValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<Session | null>(loadSession);
  const qc = useQueryClient();

  const signOut = useCallback(() => {
    clearSession();
    qc.clear();
    setSession(null);
  }, [qc]);

  const signIn = useCallback(
    (s: Session) => {
      saveSession(s);
      qc.clear();
      setSession(s);
    },
    [qc],
  );

  // Any 401 (revoked key, wrong tenant) sends the operator back to sign-in.
  useEffect(() => onUnauthorized(signOut), [signOut]);

  const value = useMemo(() => ({ session, signIn, signOut }), [session, signIn, signOut]);
  return <AuthContext value={value}>{children}</AuthContext>;
}

export function useAuth(): AuthValue {
  const ctx = use(AuthContext);
  if (!ctx) throw new Error("useAuth outside AuthProvider");
  return ctx;
}
