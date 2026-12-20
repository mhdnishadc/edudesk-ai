import { NavLink, Outlet } from "react-router";

import { useApprovals, useMe } from "../api/hooks";
import { useAuth } from "../auth/AuthContext";
import { Button, cx } from "./ui";

const NAV = [
  { to: "/", label: "Dashboard", end: true },
  { to: "/tickets", label: "Tickets" },
  { to: "/approvals", label: "Approvals" },
  { to: "/new", label: "New ticket" },
  { to: "/knowledge", label: "Knowledge base" },
  { to: "/evals", label: "Evals" },
  { to: "/system", label: "System" },
];

export function Layout() {
  const { session, signOut } = useAuth();
  const me = useMe();
  const approvals = useApprovals();
  const pending = approvals.data?.length ?? 0;

  return (
    <div className="flex min-h-screen">
      <aside className="sticky top-0 flex h-screen w-56 shrink-0 flex-col border-r border-gray-200 bg-white">
        <div className="flex items-center gap-2 px-4 py-4">
          <span className="grid h-8 w-8 place-items-center rounded-md bg-blue-700 text-sm font-bold text-white">
            E
          </span>
          <div>
            <p className="text-sm font-semibold text-gray-900">EduDesk</p>
            <p className="text-xs text-gray-500">Support console</p>
          </div>
        </div>
        <nav className="flex-1 space-y-0.5 px-2" aria-label="Main">
          {NAV.map((n) => (
            <NavLink
              key={n.to}
              to={n.to}
              end={n.end}
              className={({ isActive }) =>
                cx(
                  "flex items-center justify-between rounded-md px-3 py-2 text-sm font-medium",
                  isActive ? "bg-blue-50 text-blue-800" : "text-gray-700 hover:bg-gray-100",
                )
              }
            >
              {n.label}
              {n.to === "/approvals" && pending > 0 && (
                <span
                  className="rounded-full bg-amber-100 px-1.5 text-xs font-semibold text-amber-900"
                  aria-label={`${pending} pending`}
                >
                  {pending}
                </span>
              )}
            </NavLink>
          ))}
        </nav>
        <p className="px-4 py-3 text-xs text-gray-400">Multi-agent triage · v0.1</p>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 items-center justify-between border-b border-gray-200 bg-white px-6">
          <p className="truncate text-sm text-gray-700">
            <span className="font-semibold text-gray-900">{me.data?.name ?? me.data?.slug ?? "…"}</span>
            {me.data && <span className="ml-2 text-gray-400">{me.data.slug}</span>}
          </p>
          <div className="flex items-center gap-3 text-sm">
            <span className="text-gray-600">
              Signed in as <span className="font-medium text-gray-900">{session?.operator}</span>
            </span>
            <Button variant="secondary" onClick={signOut}>
              Sign out
            </Button>
          </div>
        </header>
        <main className="mx-auto w-full max-w-7xl flex-1 px-6 py-6">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
