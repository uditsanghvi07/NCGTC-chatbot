import type { ReactNode } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { ChatApp } from "./components/ChatApp";
import { getToken } from "../../admin/src/api";
import { Layout } from "../../admin/src/components/Layout";
import { DocumentsPage } from "../../admin/src/pages/Documents";
import { LoginPage } from "../../admin/src/pages/Login";
import { SessionDetailPage } from "../../admin/src/pages/SessionDetail";
import { SessionsPage } from "../../admin/src/pages/Sessions";
import { staffTo } from "../../admin/src/staffPath";

function RequireAuth({ children }: { children: ReactNode }) {
  if (!getToken()) return <Navigate to={staffTo("/login")} replace />;
  return children;
}

/**
 * One app, one port: chat at / and staff admin as the next page at /staff.
 */
export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<ChatApp />} />
        <Route path="/staff/login" element={<LoginPage />} />
        <Route
          path="/staff"
          element={
            <RequireAuth>
              <Layout />
            </RequireAuth>
          }
        >
          <Route index element={<Navigate to={staffTo("/sessions")} replace />} />
          <Route path="sessions" element={<SessionsPage />} />
          <Route path="sessions/:sessionId" element={<SessionDetailPage />} />
          <Route path="documents" element={<DocumentsPage />} />
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </BrowserRouter>
  );
}
