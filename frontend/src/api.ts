// Typed client for the Groovarr REST API (/api).

export type ItemState =
  | "pending"
  | "searching"
  | "matching"
  | "awaiting_approval"
  | "downloading"
  | "processing"
  | "completed"
  | "failed"
  | "unavailable"
  | "watching"
  | "cancelled";

export const ALL_STATES: ItemState[] = [
  "pending",
  "searching",
  "matching",
  "awaiting_approval",
  "downloading",
  "processing",
  "completed",
  "failed",
  "unavailable",
  "watching",
  "cancelled",
];

export interface UserFlags {
  v2_intro_seen: boolean;
  v2_wizard_done: boolean;
}

export interface AuthStatus {
  needs_admin: boolean;
  authenticated: boolean;
  username: string | null;
  setup_complete: boolean;
  mock: boolean;
  flags?: UserFlags;
  app_version?: string;
  upgrade_error?: string | null;
}

export interface Recommendation {
  id: number;
  kind: "artist" | "album";
  spotify_id: string;
  name: string;
  subtitle: string | null;
  image_url: string | null;
  reason: string;
  source: "listenbrainz" | "musicbrainz";
  spotify_artist_id: string | null;
}

export interface DiscoverList {
  enabled: boolean;
  items: Recommendation[];
  total: number;
  building: boolean;
  progress: { done: number; total: number } | null;
  last_run: string | null;
  dismissed_count: number;
}

export interface DashboardData {
  generated_at: string;
  version: string;
  library: { tracks: number; albums: number; artists: number; disk_bytes: number };
  queue: { counts: Partial<Record<ItemState, number>>; active: number; pending_approvals: number };
  downloads_today: number;
  health: HealthSnapshot;
  navidrome: { stale: boolean; updated_at: string | null; total_songs: number | null; last_scan: string | null; scanning: boolean };
  slskd: {
    stale: boolean;
    updated_at: string | null;
    transfer_speed_bps: number | null;
    share_status: "ok" | "scanning" | "unknown" | null;
    active_transfers: number | null;
  };
  live: {
    id: number;
    title: string;
    artists: string[];
    album: string;
    state: ItemState;
    progress: number;
    image_url: string | null;
  }[];
  attention: {
    kind: "failed" | "unavailable" | "missing" | "awaiting_approval";
    id: number;
    title: string;
    subtitle: string;
    image_url: string | null;
    state: string;
    error: string | null;
    request_id: number | null;
  }[];
  discover: {
    enabled: boolean;
    building: boolean;
    progress: { done: number; total: number } | null;
    show: boolean;
    items: Recommendation[];
  };
}

export interface AboutInfo {
  app_version: string;
  schema_version: number;
  schema_revision: string;
  first_v2_start: string | null;
  previous_version: string | null;
  backup: { path: string | null; created_at: string | null };
  upgrade_error: string | null;
  python: string;
  tools: { ffmpeg: boolean; rsgain: boolean };
}

export interface ArtistRef {
  id: string | null;
  name: string;
}

export interface Image {
  url: string;
  width: number | null;
  height: number | null;
}

export interface AlbumSimple {
  id: string;
  name: string;
  album_type: string;
  album_group: string | null;
  release_date: string | null;
  total_tracks: number;
  artists: ArtistRef[];
  images: Image[];
  image: string | null;
}

export interface TrackStatus {
  in_library: boolean;
  library_status: string | null;
  path: string | null;
  format: string | null;
  item_id: number | null;
  state: ItemState | null;
}

export interface Track {
  id: string;
  name: string;
  artists: ArtistRef[];
  album: AlbumSimple;
  duration_ms: number;
  track_number: number;
  disc_number: number;
  explicit: boolean;
  isrc: string | null;
  is_playable?: boolean;
  status?: TrackStatus;
}

export interface AlbumFull extends AlbumSimple {
  label: string | null;
  genres: string[];
  upc: string | null;
  total_discs: number;
  tracks: Track[];
}

export interface Artist {
  id: string;
  name: string;
  genres: string[];
  images: Image[];
  image: string | null;
  followers: number | null;
}

export type ReleaseCategory = "album" | "ep" | "single" | "compilation" | "appears_on";

export interface Release {
  key: string;
  category: ReleaseCategory;
  default_checked: boolean;
  preferred: AlbumSimple;
  editions: AlbumSimple[];
}

export interface ArtistDetail extends Artist {
  releases: Release[];
  monitored: boolean;
}

export interface Playlist {
  id: string;
  name: string;
  description: string;
  owner: string | null;
  images: Image[];
  image: string | null;
  tracks: Track[];
}

export interface SearchResult {
  link?: { kind: "track" | "album" | "artist" | "playlist"; id: string };
  artists?: Artist[];
  albums?: AlbumSimple[];
  tracks?: Track[];
}

export interface ItemSummary {
  id: number;
  request_id: number;
  position: number;
  state: ItemState;
  title: string;
  artists: string[];
  album: string;
  album_artist: string;
  track_number: number;
  disc_number: number;
  duration_ms: number;
  spotify_track_id: string;
  spotify_album_id: string | null;
  image_url: string | null;
  progress: number;
  attempts: number;
  failed_stage: string | null;
  error: string | null;
  note: string | null;
  lossy_source: boolean;
  source_format: string | null;
  next_retry_at: string | null;
  library_track_id: number | null;
  created_at: string | null;
  updated_at: string | null;
  /** Actions valid in the current state, computed by the backend. */
  actions?: string[];
}

export interface Candidate {
  id: number;
  username: string;
  filename: string;
  size: number;
  extension: string;
  bitrate: number | null;
  sample_rate: number | null;
  bit_depth: number | null;
  length: number | null;
  upload_speed: number;
  free_slot: boolean;
  queue_length: number;
  score: number;
  breakdown: Record<string, number | string[]>;
  via_album_folder: boolean;
  tried: boolean;
}

export interface HistoryEntry {
  id: number;
  state: ItemState;
  detail: string | null;
  ts: string;
}

export interface DownloadRow {
  id: number;
  username: string;
  filename: string;
  size: number;
  state: string;
  slskd_state: string | null;
  created_at: string;
  finished_at: string | null;
}

export type ItemAction = "retry" | "cancel" | "watch" | "unwatch" | "redownload" | "reject" | "remove";

export interface RequestSummary {
  id: number;
  kind: "track" | "album" | "playlist" | "artist";
  spotify_id: string | null;
  title: string;
  subtitle: string | null;
  image_url: string | null;
  destination_type: "default" | "playlist";
  playlist_folder: string | null;
  m3u8_name: string | null;
  copy_into_folder: boolean;
  source: string;
  created_at: string;
  total: number;
  done: number;
  counts: Partial<Record<ItemState, number>>;
}

export interface ItemDetail extends ItemSummary {
  isrc: string | null;
  release_date: string | null;
  total_tracks: number;
  total_discs: number;
  selected_candidate_id: number | null;
  request: RequestSummary | null;
  library_path: string | null;
  lyrics_status: string | null;
  history: HistoryEntry[];
  candidates: Candidate[];
  downloads: DownloadRow[];
  actions: (ItemAction | "approve")[];
}

export interface RequestDetail extends RequestSummary {
  items: ItemSummary[];
}

export interface QueueList {
  items: ItemSummary[];
  total: number;
  counts: Partial<Record<ItemState, number>>;
}

export interface ApprovalItem extends ItemSummary {
  candidates: Candidate[];
}

export interface MonitoredArtist {
  id: number;
  spotify_artist_id: string;
  name: string;
  image_url: string | null;
  monitored_since: string;
  last_checked: string | null;
}

export interface LibraryTrack {
  id: number;
  spotify_track_id: string;
  spotify_album_id: string | null;
  path: string;
  title: string;
  artist: string;
  album: string;
  album_artist: string;
  duration_ms: number;
  format: string | null;
  bitrate: number | null;
  lossy_source: boolean;
  status: "present" | "missing";
  adopted: boolean;
  lyrics_status: "missing" | "plain" | "synced" | "enhanced" | "instrumental";
  lyrics_next_check: string | null;
  extra_paths: string[];
  added_at: string | null;
  missing_since: string | null;
}

export interface LibraryList {
  tracks: LibraryTrack[];
  total: number;
  stats: { total: number; missing: number; lossy: number; lyrics: Record<string, number> };
}

export type DirKind = "artist" | "album" | "disc" | "playlist" | "folder";
export type FileKind = "audio" | "lyrics" | "image" | "playlist" | "text" | "other";

export interface FileLibraryRef {
  id: number;
  status: "present" | "missing";
  title: string;
  artist: string;
  spotify_track_id: string;
  /** false when this file is a hardlinked copy in a playlist folder */
  primary: boolean;
}

export interface FileEntry {
  name: string;
  path: string;
  type: "dir" | "file";
  kind: DirKind | FileKind;
  size: number | null;
  files: number | null;
  mtime: number;
  library: FileLibraryRef | null;
}

export interface FolderUsage {
  path: string;
  name: string;
  kind: DirKind;
  bytes: number;
  files: number;
}

export interface FilesUsage {
  path: string;
  disk: { total: number; used: number; free: number; percent_used: number } | null;
  library: { bytes: number; files: number };
  folder: { bytes: number; files: number };
  children: FolderUsage[];
  scanned_at: number;
  scan_seconds: number;
}

export interface FileText {
  path: string;
  name: string;
  size: number;
  truncated: boolean;
  content: string;
}

export interface FileMetadata {
  path: string;
  name: string;
  size: number;
  mtime: number;
  stream: {
    codec: string;
    format: string;
    duration: number;
    bitrate: number | null;
    sample_rate: number | null;
    channels: number | null;
    bits: number | null;
    lossless: boolean;
  } | null;
  probe_error: string | null;
  info: { duration?: number; bitrate?: number | null; sample_rate?: number | null; channels?: number | null; bits?: number | null };
  tags: { key: string; value: string }[];
  pictures: number;
  lyrics: string | null;
  error: string | null;
  library: (Omit<LibraryTrack, "duration_ms" | "lyrics_next_check" | "missing_since"> & { path: string }) | null;
}

export interface DeletePreview {
  path: string;
  is_dir: boolean;
  files: number;
  bytes: number;
  library_tracks: number;
  linked_copies: number;
}

export interface DeleteResult {
  ok: boolean;
  path: string;
  deleted_files: number;
  freed_bytes: number;
  library_removed: number;
  library_updated: number;
  playlists_updated: number;
  errors: string[];
}

export const fileUrl = {
  raw: (path: string, v?: number) => `/api/files/raw${qs({ path, v })}`,
  embeddedCover: (path: string) => `/api/files/embedded-cover${qs({ path })}`,
};

export interface M3uPlaylist {
  name: string;
  file: string;
  tracks: number;
}

export interface ServiceHealth {
  name: string;
  status: "up" | "down" | "error" | "unconfigured" | "unknown";
  message: string;
  failures: number;
  last_check: number | null;
  last_ok: number | null;
  details: Record<string, unknown>;
  retry_in: number | null;
}

export interface DiskInfo {
  path: string;
  free_gb: number | null;
  total_gb: number | null;
  low: boolean;
}

export interface HealthSnapshot {
  services: Record<"slskd" | "navidrome" | "spotify", ServiceHealth>;
  disk: { low: boolean; threshold_gb: number; paths: DiskInfo[] };
  mock: boolean;
}

export interface AppStatus {
  version: string;
  health: HealthSnapshot;
  engine: {
    searches_in_flight: number;
    processing: number;
    limiter: Record<string, number>;
    search_cache_entries: number;
  } | null;
  scans: { pending: number; last_scan: Record<string, { at: number; reason: string }> } | null;
  counts: Partial<Record<ItemState, number>>;
  library_total: number;
  tools: { ffmpeg: boolean; rsgain: boolean };
}

export interface TaskInfo {
  name: string;
  title: string;
  description: string;
  enabled: boolean;
  interval_seconds: number;
  min_interval: number;
  last_run_at: string | null;
  last_finished_at: string | null;
  last_status: "ok" | "error" | "skipped" | null;
  last_duration: number | null;
  last_log: string | null;
  next_run_at: string | null;
  running: boolean;
}

export interface LogRecord {
  seq: number;
  ts: string;
  level: string;
  levelno: number;
  logger: string;
  message: string;
  item_id?: number;
  exc?: string;
  [key: string]: unknown;
}

export interface LyricsUpgrade {
  /** pending = waiting for the user's decision (or interrupted); dismissed = declined; not_needed = fresh install */
  state: "pending" | "running" | "done" | "dismissed" | "not_needed";
  /** tracks a scan can still improve */
  eligible: number;
  /** tracks that already have word-synced lyrics */
  enhanced: number;
  total: number;
  scanned: number;
  upgraded: number;
  improved: number;
  failed: number;
  resumable?: boolean;
  /** why a scan cannot start (lyrics off, word sync off) */
  blocked: string | null;
  finished_at: string | null;
}

export type LibraryFormat = "mp3_320" | "mp3_v0" | "aac_256" | "opus_160" | "flac" | "keep" | "custom";
export type LyricsMode = "both" | "embed" | "sidecar" | "off";

export interface Settings {
  slskd_url: string;
  slskd_api_key: string;
  slskd_api_key_set: boolean;
  slskd_username: string;
  slskd_password: string;
  slskd_password_set: boolean;
  slskd_download_path: string;
  slskd_share_scan: boolean;
  slskd_search_timeout: number;
  navidrome_url: string;
  navidrome_username: string;
  navidrome_password: string;
  navidrome_password_set: boolean;
  spotify_client_id: string;
  spotify_client_secret: string;
  spotify_client_secret_set: boolean;
  spotify_market: string;
  library_format: LibraryFormat;
  custom_ffmpeg_args: string;
  custom_extension: string;
  skip_if_matching: boolean;
  transcode_jobs: number;
  folder_pattern: string;
  playlist_pattern: string;
  replaygain_enabled: boolean;
  replaygain_target: number;
  lyrics_mode: LyricsMode;
  lyrics_word_sync: boolean;
  retag_existing: boolean;
  archive_originals: boolean;
  delete_originals: boolean;
  duration_tolerance: number;
  min_lossy_bitrate: number;
  auto_threshold: number;
  floor_threshold: number;
  max_attempts: number;
  spectral_check: boolean;
  spectral_cutoff_khz: number;
  max_concurrent_searches: number;
  search_min_gap: number;
  searches_per_hour: number;
  search_burst: number;
  max_concurrent_downloads: number;
  search_cache_ttl: number;
  download_stall_minutes: number;
  min_free_gb: number;
  scan_debounce: number;
  scan_max_wait: number;
  log_level: "DEBUG" | "INFO" | "WARNING" | "ERROR";
  setup_complete: boolean;
  // v2
  discover_enabled: boolean;
  discover_refresh_hours: number;
  appearance_theme: "dark" | "light" | "system";
  appearance_reduce_effects: boolean;
  appearance_background: "adaptive" | "gradient" | "solid";
  dashboard_show_discover: boolean;
  dashboard_discover_count: number;
}

export const SECRET_FIELDS = [
  "slskd_api_key",
  "slskd_password",
  "navidrome_password",
  "spotify_client_secret",
] as const;
export type SecretField = (typeof SECRET_FIELDS)[number];

export interface SettingsPayload {
  settings: Settings;
  defaults: Settings;
  presets: Record<string, Partial<Settings>>;
  formats: { key: LibraryFormat; label: string }[];
  tokens: string[];
  sharing_note: string;
  mock: boolean;
  paths: { music: string; downloads: string; originals: string; originals_mounted: boolean };
}

export interface TestResult {
  ok: boolean;
  message: string;
  kind?: string;
  warning?: string;
  details?: Record<string, unknown>;
}

export type ServiceName = "slskd" | "navidrome" | "spotify";

export interface NewRequestBody {
  kind: "track" | "album" | "playlist" | "artist";
  spotify_id: string;
  track_ids?: string[];
  album_ids?: string[];
  destination: { type: "default" | "playlist"; playlist_folder?: string | null };
  m3u8?: string | null;
  copy_into_folder: boolean;
  monitor?: boolean;
}

// ---------------------------------------------------------------- transport

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

let unauthorizedHandler: (() => void) | null = null;
export function onUnauthorized(handler: () => void): void {
  unauthorizedHandler = handler;
}

function detailToString(detail: unknown): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((d) => {
        if (d && typeof d === "object" && "msg" in d) {
          const loc = Array.isArray((d as { loc?: unknown[] }).loc)
            ? ((d as { loc: unknown[] }).loc.filter((x) => x !== "body").join("."))
            : "";
          return `${loc ? loc + ": " : ""}${String((d as { msg: unknown }).msg)}`;
        }
        return String(d);
      })
      .join("; ");
  }
  return "Request failed";
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = {};
  if (method !== "GET") {
    headers["x-groovarr-request"] = "1";
    headers["content-type"] = "application/json";
  }
  let res: Response;
  try {
    res = await fetch(`/api${path}`, {
      method,
      headers,
      credentials: "same-origin",
      body: body === undefined ? (method === "GET" ? undefined : "{}") : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "Cannot reach Groovarr. Is the server running?");
  }
  if (res.status === 401 && !path.startsWith("/auth/")) {
    unauthorizedHandler?.();
  }
  const text = await res.text();
  let data: unknown = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = text;
    }
  }
  if (!res.ok) {
    const detail =
      data && typeof data === "object" && "detail" in data ? (data as { detail: unknown }).detail : data;
    throw new ApiError(res.status, detailToString(detail) || `HTTP ${res.status}`);
  }
  return data as T;
}

const get = <T,>(p: string) => request<T>("GET", p);
const post = <T,>(p: string, b?: unknown) => request<T>("POST", p, b);
const put = <T,>(p: string, b?: unknown) => request<T>("PUT", p, b);
const patch = <T,>(p: string, b?: unknown) => request<T>("PATCH", p, b);
const del = <T,>(p: string) => request<T>("DELETE", p);

function qs(params: Record<string, string | number | boolean | null | undefined>): string {
  const u = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === "") continue;
    u.set(k, String(v));
  }
  const s = u.toString();
  return s ? `?${s}` : "";
}

type Ok = { ok: boolean };

export const api = {
  // auth
  authStatus: () => get<AuthStatus>("/auth/status"),
  setupAdmin: (username: string, password: string) =>
    post<Ok & { username: string }>("/auth/setup-admin", { username, password }),
  login: (username: string, password: string) => post<Ok & { username: string }>("/auth/login", { username, password }),
  logout: () => post<Ok>("/auth/logout"),
  setFlags: (flags: Partial<UserFlags>) => put<{ flags: UserFlags }>("/auth/flags", flags),
  changePassword: (current_password: string, new_password: string) =>
    post<Ok>("/auth/change-password", { current_password, new_password }),

  // settings
  settings: () => get<SettingsPayload>("/settings"),
  saveSettings: (changes: Partial<Record<string, unknown>>) => put<SettingsPayload>("/settings", changes),
  applyPreset: (name: string) => post<SettingsPayload>(`/settings/preset/${name}`),
  previewPattern: (pattern: string) =>
    post<{ ok: boolean; error?: string; examples?: string[] }>("/settings/preview-pattern", { pattern }),
  testService: (service: ServiceName, overrides: Record<string, unknown>) =>
    post<TestResult>(`/settings/test/${service}`, { overrides }),
  completeSetup: () => post<SettingsPayload>("/setup/complete"),

  // spotify
  search: (q: string) => get<SearchResult>(`/spotify/search${qs({ q })}`),
  track: (id: string) => get<Track>(`/spotify/track/${id}`),
  album: (id: string) => get<AlbumFull>(`/spotify/album/${id}`),
  artist: (id: string) => get<ArtistDetail>(`/spotify/artist/${id}`),
  playlist: (id: string) => get<Playlist>(`/spotify/playlist/${id}`),

  // requests & queue
  createRequest: (body: NewRequestBody) =>
    post<{ request: RequestSummary | null; monitored: boolean; skipped_in_queue?: number }>("/requests", body),
  requests: (params: { limit?: number; offset?: number; active_only?: boolean } = {}) =>
    get<{ requests: RequestSummary[]; total: number }>(`/requests${qs(params)}`),
  requestDetail: (id: number) => get<RequestDetail>(`/requests/${id}`),
  deleteRequest: (id: number) => del<Ok & { cancelled: number }>(`/requests/${id}`),
  retryFailed: (id: number) => post<Ok & { retried: number }>(`/requests/${id}/retry-failed`),
  queue: (params: { state?: string; request_id?: number; q?: string; limit?: number; offset?: number }) =>
    get<QueueList>(`/queue${qs(params)}`),
  item: (id: number) => get<ItemDetail>(`/queue/${id}`),
  itemAction: (id: number, action: ItemAction) => post<Ok>(`/queue/${id}/${action}`),
  bulk: (ids: number[], action: "retry" | "cancel" | "watch" | "unwatch" | "remove") =>
    post<Ok & { done: number; skipped: number }>("/queue/bulk", { ids, action }),
  clearQueue: (states: string[]) => post<Ok & { removed: number }>("/queue/clear", { states }),

  // approvals / wanted
  approvals: () => get<{ items: ApprovalItem[] }>("/approvals"),
  approve: (itemId: number, candidateId: number) =>
    post<Ok>(`/approvals/${itemId}/approve`, { candidate_id: candidateId }),
  research: (itemId: number) => post<Ok>(`/approvals/${itemId}/research`),
  wanted: () => get<{ items: ItemSummary[]; monitored_artists: MonitoredArtist[] }>("/wanted"),
  unmonitor: (id: number) => del<Ok>(`/monitored/${id}`),
  monitor: (spotify_artist_id: string) => post<Ok>("/monitored", { spotify_artist_id }),

  // library
  library: (params: { q?: string; status?: string; lyrics?: string; lossy?: boolean; limit?: number; offset?: number }) =>
    get<LibraryList>(`/library${qs(params)}`),
  playlists: () => get<{ playlists: M3uPlaylist[] }>("/library/playlists"),
  requeue: (id: number) => post<Ok>(`/library/${id}/requeue`),
  upgrade: (id: number) => post<Ok>(`/library/${id}/upgrade`),
  forget: (id: number) => del<Ok>(`/library/${id}`),

  // word-synced lyrics upgrade
  lyricsUpgrade: () => get<LyricsUpgrade>("/lyrics/upgrade"),
  startLyricsUpgrade: () => post<LyricsUpgrade>("/lyrics/upgrade/start"),
  dismissLyricsUpgrade: () => post<LyricsUpgrade>("/lyrics/upgrade/dismiss"),

  // file browser
  filesList: (path: string) => get<{ path: string; entries: FileEntry[] }>(`/files/list${qs({ path })}`),
  filesUsage: (path: string, refresh = false) => get<FilesUsage>(`/files/usage${qs({ path, refresh: refresh || undefined })}`),
  fileText: (path: string) => get<FileText>(`/files/text${qs({ path })}`),
  fileMetadata: (path: string) => get<FileMetadata>(`/files/metadata${qs({ path })}`),
  deletePreview: (path: string) => post<DeletePreview>("/files/delete", { path, dry_run: true }),
  deleteFile: (path: string) => post<DeleteResult>("/files/delete", { path }),

  // v2: dashboard, discover, about
  dashboard: () => get<DashboardData>("/dashboard"),
  discover: (params: { kind?: string; q?: string; limit?: number; offset?: number }) =>
    get<DiscoverList>(`/discover${qs(params)}`),
  dismissRecommendation: (id: number) => post<Ok>(`/discover/${id}/dismiss`),
  resetDismissals: () => post<Ok>("/discover/dismissals/reset"),
  refreshDiscover: () => post<Ok>("/discover/refresh"),
  about: () => get<AboutInfo>("/about"),

  // system
  status: () => get<AppStatus>("/status"),
  recheck: () => post<Ok>("/status/recheck"),
  tasks: () => get<{ tasks: TaskInfo[] }>("/tasks"),
  updateTask: (name: string, body: { enabled?: boolean; interval_seconds?: number }) =>
    patch<{ tasks: TaskInfo[] }>(`/tasks/${name}`, body),
  runTask: (name: string) => post<Ok>(`/tasks/${name}/run`),
  scan: (service: "navidrome" | "slskd") => post<Ok>(`/scans/${service}`),
  logs: (params: { level?: string; item_id?: number; q?: string; limit?: number }) =>
    get<{ logs: LogRecord[] }>(`/logs${qs(params)}`),
  mockSlskd: (up: boolean) => post<Ok & { up: boolean }>("/mock/slskd", { up }),
};
