import { BrowserRouter, Navigate, Route, Routes } from "react-router";

import { useAuth } from "./auth/AuthContext";
import { Layout } from "./components/Layout";
import { ApprovalsPage } from "./pages/Approvals";
import { DashboardPage } from "./pages/Dashboard";
import { EvalRunPage, EvalsPage } from "./pages/Evals";
import { KnowledgePage } from "./pages/Knowledge";
import { NewTicketPage } from "./pages/NewTicket";
import { SignInPage } from "./pages/SignIn";
import { SystemPage } from "./pages/System";
import { TicketDetailPage } from "./pages/TicketDetail";
import { TicketsPage } from "./pages/Tickets";

export function App() {
  const { session } = useAuth();
  return (
    <BrowserRouter>
      {session ? (
        <Routes>
          <Route element={<Layout />}>
            <Route index element={<DashboardPage />} />
            <Route path="tickets" element={<TicketsPage />} />
            <Route path="tickets/:id" element={<TicketDetailPage />} />
            <Route path="approvals" element={<ApprovalsPage />} />
            <Route path="new" element={<NewTicketPage />} />
            <Route path="knowledge" element={<KnowledgePage />} />
            <Route path="evals" element={<EvalsPage />} />
            <Route path="evals/:runId" element={<EvalRunPage />} />
            <Route path="system" element={<SystemPage />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Route>
        </Routes>
      ) : (
        <Routes>
          <Route path="*" element={<SignInPage />} />
        </Routes>
      )}
    </BrowserRouter>
  );
}
