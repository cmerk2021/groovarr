import { Button, SearchField, Skeleton } from "@heroui/react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";
import { useState } from "react";
import { api } from "../api";
import { GlassCard } from "../components/glass";
import { RecommendationCard } from "../components/Recommendation";
import { useToast } from "../components/toast";
import { EmptyState, ErrorBox, PageHeader, PageLoader, Pager, ProgressBar, Spinner, Tabs } from "../components/ui";
import { relativeTime } from "../lib/format";
import { useDebounced } from "../lib/hooks";
import { Link } from "react-router-dom";

type Kind = "all" | "artist" | "album";

export function DiscoverPage() {
  const [kind, setKind] = useState<Kind>("all");
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const q = useDebounced(search, 300);
  const limit = 48;
  const qc = useQueryClient();
  const toast = useToast();
  const list = useQuery({
    queryKey: ["discover", { kind, q, offset }],
    queryFn: () => api.discover({ kind, q: q || undefined, limit, offset }),
    placeholderData: (prev) => prev,
    refetchInterval: (query) => (query.state.data?.building ? 10000 : false),
  });
  const refresh = useMutation({
    mutationFn: api.refreshDiscover,
    onSuccess: () => {
      toast.success("Discover refresh started. It runs slowly in the background.");
      qc.invalidateQueries({ queryKey: ["discover"] });
      qc.invalidateQueries({ queryKey: ["tasks"] });
    },
    onError: (e) => toast.error(e),
  });
  const d = list.data;
  return (
    <div>
      <PageHeader
        title="Discover"
        subtitle={d?.last_run ? `Last refreshed ${relativeTime(d.last_run)}` : "Suggestions based on the music you own"}
        actions={
          <Button variant="secondary" isDisabled={refresh.isPending || d?.building || d?.enabled === false} onPress={() => refresh.mutate()}>
            {refresh.isPending || d?.building ? <Spinner size={14} /> : <RefreshCw className="h-4 w-4" />} Refresh
          </Button>
        }
      />
      {list.isLoading ? (
        <PageLoader />
      ) : list.error || !d ? (
        <ErrorBox error={list.error} />
      ) : (
        <div className="space-y-4">
          {!d.enabled && (
            <GlassCard className="p-5 flex flex-wrap items-center gap-3">
              <div className="flex-1 min-w-48 text-sm text-muted">
                Discover is off. Turn it on to get a daily list of artists and albums similar to what you own. It uses
                ListenBrainz and MusicBrainz (no account needed) and resolves results on Spotify.
              </div>
              <Link to="/settings?tab=discover"><Button size="sm">Open Discover settings</Button></Link>
            </GlassCard>
          )}
          {d.enabled && d.building && (
            <GlassCard className="p-4 space-y-2">
              <div className="text-sm">
                Building your recommendations…{d.progress && d.progress.total ? ` ${d.progress.done} of ${d.progress.total} checked` : ""}
              </div>
              {d.progress && d.progress.total > 0 && <ProgressBar value={(d.progress.done / d.progress.total) * 100} label="Progress" className="max-w-md" />}
            </GlassCard>
          )}
          <div className="flex flex-wrap items-center gap-3">
            <Tabs
              label="Filter"
              tabs={[
                { key: "all", label: "All" },
                { key: "artist", label: "Artists" },
                { key: "album", label: "Albums" },
              ]}
              value={kind}
              onChange={(k) => {
                setKind(k);
                setOffset(0);
              }}
            />
            <div className="flex-1" />
            <SearchField aria-label="Filter recommendations" value={search} onChange={(v) => { setSearch(v); setOffset(0); }} className="w-full sm:w-64">
              <SearchField.Group>
                <SearchField.SearchIcon />
                <SearchField.Input placeholder="Filter by name" />
                <SearchField.ClearButton />
              </SearchField.Group>
            </SearchField>
          </div>
          {d.items.length === 0 ? (
            d.building ? (
              <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4">
                {Array.from({ length: 12 }, (_, i) => (
                  <GlassCard key={i} className="p-3 space-y-2">
                    <Skeleton className="aspect-square w-full rounded-xl" />
                    <Skeleton className="h-3 w-3/4 rounded-lg" />
                    <Skeleton className="h-3 w-1/2 rounded-lg" />
                  </GlassCard>
                ))}
              </div>
            ) : (
              <EmptyState title="No recommendations yet">
                {d.enabled ? "Add some music and run a refresh. We'll suggest more." : "Enable Discover in Settings to get suggestions."}
              </EmptyState>
            )
          ) : (
            <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4">
              {d.items.map((r) => (
                <RecommendationCard key={r.id} rec={r} />
              ))}
            </div>
          )}
          <Pager total={d.total} limit={limit} offset={offset} onChange={setOffset} />
          {d.dismissed_count > 0 && (
            <p className="text-xs text-muted">{d.dismissed_count} dismissed. You can reset dismissals in Settings → Discover.</p>
          )}
        </div>
      )}
    </div>
  );
}
