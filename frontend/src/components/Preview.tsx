import { Button, Popover } from "@heroui/react";
import { Play } from "lucide-react";
import { useId, useSyncExternalStore } from "react";

// One player at a time: opening a preview closes any other.
let active: string | null = null;
const listeners = new Set<() => void>();
const setActive = (id: string | null) => {
  active = id;
  listeners.forEach((l) => l());
};
const subscribe = (l: () => void) => {
  listeners.add(l);
  return () => {
    listeners.delete(l);
  };
};

export type PreviewKind = "track" | "album" | "artist";

/**
 * Spotify embed player in a popover. The iframe is only mounted (and lazy-loaded) while open.
 * Clips are 30 s unless the listener is logged in to Spotify in this browser. No audio is served by Groovarr.
 */
export function PreviewButton({
  kind,
  id,
  label = "Preview",
  withLabel = false,
}: {
  kind: PreviewKind;
  id: string;
  label?: string;
  withLabel?: boolean;
}) {
  const uid = useId();
  const current = useSyncExternalStore(subscribe, () => active);
  const open = current === uid;
  const height = kind === "track" ? 152 : 352;
  return (
    <Popover isOpen={open} onOpenChange={(o) => setActive(o ? uid : active === uid ? null : active)}>
      <Popover.Trigger>
        <Button variant="ghost" size="sm" isIconOnly={!withLabel} aria-label={label}>
          <Play className="h-3.5 w-3.5" />
          {withLabel && "Preview"}
        </Button>
      </Popover.Trigger>
      <Popover.Content placement="bottom" className="glass glass-strong rounded-2xl">
        <Popover.Dialog className="p-2 w-[min(22rem,calc(100vw-2rem))]" aria-label={label}>
          {open && (
            <iframe
              title={label}
              src={`https://open.spotify.com/embed/${kind}/${id}?utm_source=generator`}
              width="100%"
              height={height}
              loading="lazy"
              allow="autoplay; clipboard-write; encrypted-media; fullscreen; picture-in-picture"
              className="rounded-xl border-0"
            />
          )}
          <p className="mt-2 px-1 text-[11px] text-muted">
            Previews are 30-second clips unless you are logged in to Spotify in this browser.
          </p>
        </Popover.Dialog>
      </Popover.Content>
    </Popover>
  );
}
