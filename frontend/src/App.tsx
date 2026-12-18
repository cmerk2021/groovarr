import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { api, onUnauthorized } from "./api";
import { EventsProvider } from "./components/events";
import { Layout } from "./components/Layout";
import { EmptyState, ErrorBox, Notice, PageLoader } from "./components/ui";
import { useAppearance } from "./lib/appearance";
import { AboutPage } from "./pages/About";
import { DashboardPage } from "./pages/Dashboard";
import { AlbumPage, ArtistPage, PlaylistPage, TrackPage } from "./pages/Detail";
import { DiscoverPage } from "./pages/Discover";
import { FilesPage } from "./pages/Files";
import { HomePage } from "./pages/Home";
import { LibraryPage } from "./pages/Library";
import { QueuePage } from "./pages/Queue";
import { SettingsPage } from "./pages/Settings";
import { LoginPage, SetupPage } from "./pages/Setup";
import { LogsPage, TasksPage } from "./pages/System";
import { ApprovalsPage, WantedPage } from "./pages/Wanted";

/** Keeps the locally cached appearance in sync with the server-side settings (other devices, wizard). */
function AppearanceSync() {
  const { set } = useAppearance();
  const settings = useQuery({ queryKey: ["settings"], queryFn: api.settings, staleTime: 5 * 60_000 });
  const s = settings.data?.settings;
  useEffect(() => {
    if (!s) return;
    set({ theme: s.appearance_theme, reduce: s.appearance_reduce_effects, background: s.appearance_background });
  }, [s?.appearance_theme, s?.appearance_reduce_effects, s?.appearance_background]); // eslint-disable-line react-hooks/exhaustive-deps
  return null;
}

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
  const banner = a.upgrade_error ? (
    <div className="max-w-xl mx-auto px-4 pt-6">
      <Notice kind="bad" title="The v2 upgrade could not be completed">
        {a.upgrade_error} Groovarr kept your previous database, so everything still works as in v1.
      </Notice>
    </div>
  ) : null;
  if (a.needs_admin)
    return (
      <>
        {banner}
        <SetupPage auth={a} />
      </>
    );
  if (!a.authenticated)
    return (
      <>
        {banner}
        <Routes>
          <Route path="*" element={<LoginPage />} />
        </Routes>
      </>
    );
  if (!a.setup_complete) return <SetupPage auth={a} />;

  return (
    <EventsProvider enabled>
      <AppearanceSync />
      <Routes>
        <Route path="/setup" element={<SetupPage auth={a} />} />
        <Route path="/login" element={<Navigate to="/" replace />} />
        <Route
          path="*"
          element={
            <Layout auth={a}>
              <Routes>
                <Route path="/" element={<DashboardPage />} />
                <Route path="/add" element={<HomePage />} />
                <Route path="/discover" element={<DiscoverPage />} />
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
                <Route path="/about" element={<AboutPage />} />
                <Route path="*" element={<EmptyState title="Page not found" />} />
              </Routes>
            </Layout>
          }
        />
      </Routes>
    </EventsProvider>
  );
}
