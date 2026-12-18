import { Button, Input, Label, ListBox, Select } from "@heroui/react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Plus, X } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, type Recommendation } from "../api";
import { GlassCard, GlassPopover } from "./glass";
import { PreviewButton } from "./Preview";
import { useToast } from "./toast";
import { Badge, Cover, Field, Toggle } from "./ui";
import { useQueueRequest } from "./tracks";

/** Add confirm popover: destination picker, optional .m3u8, and (artists) a Monitor toggle. */
function AddPopover({ rec }: { rec: Recommendation }) {
  const navigate = useNavigate();
  const queue = useQueueRequest();
  const [open, setOpen] = useState(false);
  const [dest, setDest] = useState<"default" | "playlist">("default");
  const [folder, setFolder] = useState("");
  const [useM3u8, setUseM3u8] = useState(false);
  const [m3u8, setM3u8] = useState("");
  const [monitor, setMonitor] = useState(false);
  const isArtist = rec.kind === "artist";
  const artistId = rec.spotify_artist_id ?? rec.spotify_id;

  const confirm = () => {
    if (isArtist) {
      // artists open the discography checklist (monitor choice carried over)
      setOpen(false);
      navigate(`/artist/${artistId}${monitor ? "?monitor=1" : ""}`);
      return;
    }
    queue.mutate(
      {
        kind: "album",
        spotify_id: rec.spotify_id,
        destination: dest === "playlist" ? { type: "playlist", playlist_folder: folder.trim() } : { type: "default" },
        m3u8: useM3u8 && m3u8.trim() ? m3u8.trim() : null,
        copy_into_folder: false,
      },
      { onSuccess: () => setOpen(false) },
    );
  };

  return (
    <GlassPopover
      isOpen={open}
      onOpenChange={setOpen}
      className="w-72 space-y-3"
      trigger={
        <Button size="sm" aria-label={`Add ${rec.name}`}>
          <Plus className="h-3.5 w-3.5" /> Add
        </Button>
      }
    >
      <div className="font-medium text-sm">{isArtist ? `Add ${rec.name}` : `Queue "${rec.name}"`}</div>
      {!isArtist && (
        <>
          <Select aria-label="Destination" value={dest} onChange={(k) => setDest(k === "playlist" ? "playlist" : "default")}>
            <Label>Destination</Label>
            <Select.Trigger>
              <Select.Value />
              <Select.Indicator />
            </Select.Trigger>
            <Select.Popover>
              <ListBox>
                <ListBox.Item id="default" textValue="Default library layout">
                  Default library layout
                  <ListBox.ItemIndicator />
                </ListBox.Item>
                <ListBox.Item id="playlist" textValue="Playlist folder">
                  Playlist folder
                  <ListBox.ItemIndicator />
                </ListBox.Item>
              </ListBox>
            </Select.Popover>
          </Select>
          {dest === "playlist" && (
            <Field label="Folder name">
              <Input value={folder} onChange={(e) => setFolder(e.target.value)} placeholder="My Playlist" aria-label="Folder name" />
            </Field>
          )}
          <Toggle checked={useM3u8} onChange={setUseM3u8} label="Add to playlist (.m3u8)" />
          {useM3u8 && <Input value={m3u8} onChange={(e) => setM3u8(e.target.value)} placeholder="Playlist name" aria-label="Playlist name" />}
        </>
      )}
      {isArtist && (
        <>
          <Toggle checked={monitor} onChange={setMonitor} label="Monitor" description="Queue new albums and EPs automatically." />
          <p className="text-xs text-muted">Next you pick which releases to queue.</p>
        </>
      )}
      <div className="flex justify-end gap-2 pt-1">
        <Button variant="ghost" size="sm" onPress={() => setOpen(false)}>Cancel</Button>
        <Button size="sm" isDisabled={queue.isPending || (!isArtist && dest === "playlist" && !folder.trim())} onPress={confirm}>
          {isArtist ? "Choose releases" : "Queue album"}
        </Button>
      </div>
    </GlassPopover>
  );
}

export function RecommendationCard({ rec, onDismissed }: { rec: Recommendation; onDismissed?: () => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const dismiss = useMutation({
    mutationFn: () => api.dismissRecommendation(rec.id),
    onSuccess: () => {
      onDismissed?.();
      qc.invalidateQueries({ queryKey: ["discover"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
    onError: (e) => toast.error(e),
  });
  const href = rec.kind === "artist" ? `/artist/${rec.spotify_artist_id ?? rec.spotify_id}` : `/album/${rec.spotify_id}`;
  return (
    <GlassCard hover className="p-3 flex flex-col gap-2 pop-in w-full">
      <Link to={href} className="block">
        <Cover url={rec.image_url} size="w-full aspect-square" rounded={rec.kind === "artist" ? "rounded-full" : "rounded-xl"} />
        <div className="mt-2 font-medium truncate" title={rec.name}>{rec.name}</div>
        <div className="text-xs text-muted truncate">{rec.subtitle ?? (rec.kind === "artist" ? "Artist" : "Album")}</div>
      </Link>
      <div className="text-[11px] text-muted line-clamp-2 min-h-[2rem]" title={`${rec.reason} (via ${rec.source})`}>{rec.reason}</div>
      <div className="flex items-center gap-1">
        <AddPopover rec={rec} />
        <PreviewButton kind={rec.kind === "artist" ? "artist" : "album"} id={rec.spotify_id} label={`Preview ${rec.name}`} />
        <div className="flex-1" />
        <Badge>{rec.kind}</Badge>
        <Button isIconOnly variant="ghost" size="sm" aria-label="Not interested" isDisabled={dismiss.isPending} onPress={() => dismiss.mutate()}>
          <X className="h-3.5 w-3.5" />
        </Button>
      </div>
    </GlassCard>
  );
}
