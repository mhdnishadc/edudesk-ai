import { useState, type FormEvent } from "react";

import { api, ApiError } from "../api/client";
import type { Me } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { Button, ErrorState, Field, inputClass } from "../components/ui";

export function SignInPage() {
  const { signIn } = useAuth();
  const [apiKey, setApiKey] = useState("");
  const [operator, setOperator] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const session = { apiKey: apiKey.trim(), operator: operator.trim() };
    try {
      await api<Me>("/me", { session });
      signIn(session);
    } catch (err) {
      setError(
        err instanceof ApiError && err.status === 401
          ? new Error("That API key is not valid for any school.")
          : err,
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid min-h-screen place-items-center bg-gray-50 px-4">
      <div className="w-full max-w-md">
        <div className="mb-6 flex items-center gap-3">
          <span className="grid h-10 w-10 place-items-center rounded-lg bg-blue-700 text-lg font-bold text-white">
            E
          </span>
          <div>
            <h1 className="text-lg font-semibold text-gray-900">EduDesk support console</h1>
            <p className="text-sm text-gray-600">Sign in with your school's API key</p>
          </div>
        </div>
        <form
          onSubmit={submit}
          className="space-y-4 rounded-lg border border-gray-200 bg-white p-6 shadow-xs"
        >
          <Field
            label="API key"
            htmlFor="api-key"
            hint={
              <>
                Local development: <code className="rounded bg-gray-100 px-1">edudesk dev up</code>{" "}
                writes it to <code className="rounded bg-gray-100 px-1">.data/dev-credentials.json</code>.
              </>
            }
          >
            <input
              id="api-key"
              type="password"
              autoComplete="off"
              required
              value={apiKey}
              onChange={(e) => setApiKey(e.target.value)}
              placeholder="edk_…"
              className={inputClass}
            />
          </Field>
          <Field
            label="Your name or email"
            htmlFor="operator"
            hint="Recorded on every approval and reply you make, for the audit trail."
          >
            <input
              id="operator"
              required
              maxLength={200}
              value={operator}
              onChange={(e) => setOperator(e.target.value)}
              placeholder="finance.admin@school.example"
              className={inputClass}
            />
          </Field>
          {error !== null && <ErrorState error={error} />}
          <Button type="submit" disabled={busy || !apiKey || !operator} className="w-full">
            {busy ? "Checking…" : "Sign in"}
          </Button>
        </form>
        <p className="mt-4 text-center text-xs text-gray-500">
          The key is kept in this browser tab only and cleared when you close it.
        </p>
      </div>
    </div>
  );
}
