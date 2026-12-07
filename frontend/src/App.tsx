import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { api, onUnauthorized } from "./api";
import { EventsProvider } from "./components/events";
import { Layout } from "./components/Layout";
import { EmptyState, ErrorBox, PageLoader } from "./components/ui";
import { AlbumPage, ArtistPage, PlaylistPage, TrackPage } from "./pages/Detail";
import { FilesPage } from "./pages/Files";
import { HomePage } from "./pages/Home";
import { LibraryPage } from "./pages/Library";
import { QueuePage } from "./pages/Queue";
import { SettingsPage } from "./pages/Settings";
import { LoginPage, SetupPage } from "./pages/Setup";
import { LogsPage, TasksPage } from "./pages/System";
import { ApprovalsPage, WantedPage } from "./pages/Wanted";

export function App() {
  const qc = useQueryClient();
  const auth = useQuery({ queryKey: ["auth"], queryFn: api.authStatus, staleTime: 60000 });

  useEffect(() => {
    onUnauthorized(() => qc.invalidateQueries({ queryKey: ["auth"] }));
  }, [qc]);

  if (auth.isLoading) return <PageLoader />;
  if (auth.error || !auth.data)
    return (
      <div className="max-w-lg mx-auto mt-20 px-4">
        <ErrorBox error={auth.error ?? "No response"} title="Cannot reach Groovarr" />
      </div>
    );

  const a = auth.data;
  if (a.needs_admin) return <SetupPage auth={a} />;
  if (!a.authenticated)
    return (
      <Routes>
        <Route path="*" element={<LoginPage />} />
      </Routes>
    );
  if (!a.setup_complete) return <SetupPage auth={a} />;

  return (
    <EventsProvider enabled>
      <Routes>
        <Route path="/setup" element={<SetupPage auth={a} />} />
        <Route path="/login" element={<Navigate to="/" replace />} />
        <Route
          path="*"
          element={
            <Layout username={a.username} mock={a.mock}>
              <Routes>
                <Route path="/" element={<HomePage />} />
                <Route path="/artist/:id" element={<ArtistPage />} />
                <Route path="/album/:id" element={<AlbumPage />} />
                <Route path="/track/:id" element={<TrackPage />} />
                <Route path="/playlist/:id" element={<PlaylistPage />} />
                <Route path="/queue" element={<QueuePage />} />
                <Route path="/approvals" element={<ApprovalsPage />} />
                <Route path="/wanted" element={<WantedPage />} />
                <Route path="/library" element={<LibraryPage />} />
                <Route path="/files" element={<FilesPage />} />
                <Route path="/tasks" element={<TasksPage />} />
                <Route path="/logs" element={<LogsPage />} />
                <Route path="/settings" element={<SettingsPage />} />
                <Route path="*" element={<EmptyState title="Page not found" />} />
              </Routes>
            </Layout>
          }
        />
      </Routes>
    </EventsProvider>
  );
}
