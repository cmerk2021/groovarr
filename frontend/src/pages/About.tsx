import { Button } from "@heroui/react";
import { useQuery } from "@tanstack/react-query";
import { Play } from "lucide-react";
import type { ReactNode } from "react";
import { api } from "../api";
import { GlassCard } from "../components/glass";
import { Badge, ErrorBox, Notice, PageHeader, PageLoader } from "../components/ui";
import { openWelcome } from "../components/Welcome";
import { absoluteTime } from "../lib/format";

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-wrap justify-between gap-2 py-2 border-b border-separator last:border-0">
      <dt className="text-sm text-muted">{label}</dt>
      <dd className="text-sm font-medium text-right break-all">{children}</dd>
    </div>
  );
}

export function AboutPage() {
  const q = useQuery({ queryKey: ["about"], queryFn: api.about });
  if (q.isLoading) return <PageLoader />;
  if (q.error || !q.data) return <ErrorBox error={q.error} />;
  const a = q.data;
  return (
    <div className="max-w-2xl space-y-4">
      <PageHeader
        title="About Groovarr"
        subtitle="Soulseek (slskd) to Navidrome music acquisition and library manager"
        actions={
          <Button variant="secondary" onPress={() => openWelcome("intro")}>
            <Play className="h-4 w-4" /> Replay the v2 intro
          </Button>
        }
      />
      {a.upgrade_error && (
        <Notice kind="bad" title="The v2 database upgrade failed">
          {a.upgrade_error} Groovarr restored your backup and kept the old schema. See the README for the rollback guide.
        </Notice>
      )}
      <GlassCard className="p-5">
        <dl>
          <Row label="App version">{a.app_version}</Row>
          <Row label="Schema version">
            {a.schema_version} <span className="text-muted">({a.schema_revision})</span>
          </Row>
          <Row label="First v2 start">{a.first_v2_start ? absoluteTime(a.first_v2_start) : "–"}</Row>
          <Row label="Upgraded from">{a.previous_version ?? "fresh install"}</Row>
          <Row label="Pre-upgrade backup">
            {a.backup.path ? (
              <>
                <span className="font-mono text-xs">{a.backup.path}</span>
                {a.backup.created_at && <div className="text-xs text-muted">{absoluteTime(a.backup.created_at)}</div>}
              </>
            ) : (
              "none"
            )}
          </Row>
          <Row label="Python">{a.python}</Row>
          <Row label="Tools">
            <span className="flex gap-1.5 justify-end">
              <Badge tone={a.tools.ffmpeg ? "green" : "red"}>ffmpeg</Badge>
              <Badge tone={a.tools.rsgain ? "green" : "red"}>rsgain</Badge>
            </span>
          </Row>
        </dl>
      </GlassCard>
    </div>
  );
}
