"""SQLAlchemy ORM models."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class Base(DeclarativeBase):
    type_annotation_map = {dict[str, Any]: JSON, list[Any]: JSON}


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AuthSession(Base):
    __tablename__ = "auth_sessions"
    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime)


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text)  # JSON-encoded; Fernet token for secrets
    is_secret: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class Request(Base):
    """A user action (track/album/playlist/artist) that expanded into queue items."""

    __tablename__ = "requests"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))  # track|album|playlist|artist
    spotify_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    title: Mapped[str] = mapped_column(String(512))
    subtitle: Mapped[str | None] = mapped_column(String(512), nullable=True)
    image_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    destination_type: Mapped[str] = mapped_column(String(16), default="default")  # default|playlist
    playlist_folder: Mapped[str | None] = mapped_column(String(255), nullable=True)
    m3u8_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    copy_into_folder: Mapped[bool] = mapped_column(Boolean, default=False)
    source: Mapped[str] = mapped_column(String(16), default="user")  # user|monitor
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    items: Mapped[list[Item]] = relationship(back_populates="request", cascade="all, delete-orphan")


class Item(Base):
    """One track in the queue."""

    __tablename__ = "items"
    id: Mapped[int] = mapped_column(primary_key=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("requests.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    state: Mapped[str] = mapped_column(String(24), index=True, default="pending")
    priority: Mapped[int] = mapped_column(Integer, default=100)  # lower = sooner

    # Spotify metadata snapshot (source of truth for tags and paths)
    spotify_track_id: Mapped[str] = mapped_column(String(64), index=True)
    spotify_album_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(512))
    artists: Mapped[list[Any]] = mapped_column(JSON, default=list)
    artist_ids: Mapped[list[Any]] = mapped_column(JSON, default=list)
    album: Mapped[str] = mapped_column(String(512), default="")
    album_artist: Mapped[str] = mapped_column(String(512), default="")
    track_number: Mapped[int] = mapped_column(Integer, default=1)
    disc_number: Mapped[int] = mapped_column(Integer, default=1)
    total_tracks: Mapped[int] = mapped_column(Integer, default=1)
    total_discs: Mapped[int] = mapped_column(Integer, default=1)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    isrc: Mapped[str | None] = mapped_column(String(32), nullable=True)
    release_date: Mapped[str | None] = mapped_column(String(16), nullable=True)
    explicit: Mapped[bool] = mapped_column(Boolean, default=False)
    image_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)

    # Processing state
    failed_stage: Mapped[str | None] = mapped_column(String(32), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    album_search_done: Mapped[bool] = mapped_column(Boolean, default=False)
    prepared: Mapped[bool] = mapped_column(Boolean, default=False)
    selected_candidate_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_watch_retry: Mapped[bool] = mapped_column(Boolean, default=False)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    watch_since: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    lossy_source: Mapped[bool] = mapped_column(Boolean, default=False)
    source_format: Mapped[str | None] = mapped_column(String(64), nullable=True)
    library_track_id: Mapped[int | None] = mapped_column(
        ForeignKey("library_tracks.id", ondelete="SET NULL"), nullable=True
    )
    note: Mapped[str | None] = mapped_column(Text, nullable=True)  # user-facing info, e.g. "already in library"
    force_download: Mapped[bool] = mapped_column(Boolean, default=False)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    request: Mapped[Request] = relationship(back_populates="items")
    history: Mapped[list[ItemHistory]] = relationship(
        back_populates="item", cascade="all, delete-orphan", order_by="ItemHistory.id"
    )
    candidates: Mapped[list[Candidate]] = relationship(
        back_populates="item", cascade="all, delete-orphan", order_by="Candidate.score.desc()"
    )
    downloads: Mapped[list[Download]] = relationship(
        back_populates="item", cascade="all, delete-orphan", order_by="Download.id"
    )
    library_track: Mapped[LibraryTrack | None] = relationship(foreign_keys=[library_track_id])

    __table_args__ = (Index("ix_items_state_priority", "state", "priority", "id"),)


class ItemHistory(Base):
    __tablename__ = "item_history"
    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id", ondelete="CASCADE"), index=True)
    state: Mapped[str] = mapped_column(String(24))
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    item: Mapped[Item] = relationship(back_populates="history")


class Candidate(Base):
    """A scored Soulseek file for an item."""

    __tablename__ = "candidates"
    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id", ondelete="CASCADE"), index=True)
    username: Mapped[str] = mapped_column(String(255))
    filename: Mapped[str] = mapped_column(Text)
    size: Mapped[int] = mapped_column(Integer, default=0)
    extension: Mapped[str] = mapped_column(String(16), default="")
    bitrate: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sample_rate: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bit_depth: Mapped[int | None] = mapped_column(Integer, nullable=True)
    length: Mapped[int | None] = mapped_column(Integer, nullable=True)
    upload_speed: Mapped[int] = mapped_column(Integer, default=0)
    free_slot: Mapped[bool] = mapped_column(Boolean, default=False)
    queue_length: Mapped[int] = mapped_column(Integer, default=0)
    score: Mapped[float] = mapped_column(Float, default=0)
    breakdown: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    via_album_folder: Mapped[bool] = mapped_column(Boolean, default=False)
    tried: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    item: Mapped[Item] = relationship(back_populates="candidates")


class Download(Base):
    """A transfer Groovarr requested from slskd. Used for resync and cleanup."""

    __tablename__ = "downloads"
    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id", ondelete="CASCADE"), index=True)
    candidate_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    username: Mapped[str] = mapped_column(String(255))
    filename: Mapped[str] = mapped_column(Text)
    size: Mapped[int] = mapped_column(Integer, default=0)
    transfer_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    state: Mapped[str] = mapped_column(String(32), default="requested")  # requested|active|done|failed|cleaned
    slskd_state: Mapped[str | None] = mapped_column(String(64), nullable=True)
    local_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    item: Mapped[Item] = relationship(back_populates="downloads")


class Blacklist(Base):
    __tablename__ = "blacklist"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(255))
    filename: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    __table_args__ = (UniqueConstraint("username", "filename", name="uq_blacklist_source"),)


class LibraryTrack(Base):
    """A file in /music that Groovarr knows about."""

    __tablename__ = "library_tracks"
    id: Mapped[int] = mapped_column(primary_key=True)
    spotify_track_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    spotify_album_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    path: Mapped[str] = mapped_column(Text)  # relative to the music root
    title: Mapped[str] = mapped_column(String(512), default="")
    artist: Mapped[str] = mapped_column(String(512), default="")
    album: Mapped[str] = mapped_column(String(512), default="")
    album_artist: Mapped[str] = mapped_column(String(512), default="")
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    format: Mapped[str | None] = mapped_column(String(32), nullable=True)
    bitrate: Mapped[int | None] = mapped_column(Integer, nullable=True)
    lossy_source: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(16), default="present", index=True)
    adopted: Mapped[bool] = mapped_column(Boolean, default=False)
    lyrics_status: Mapped[str] = mapped_column(String(16), default="missing")  # missing|plain|synced|enhanced|instrumental
    lyrics_checked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    lyrics_next_check: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    extra_paths: Mapped[list[Any]] = mapped_column(JSON, default=list)  # hardlinked copies in playlist folders
    added_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    missing_since: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class SpotifyCache(Base):
    __tablename__ = "spotify_cache"
    key: Mapped[str] = mapped_column(String(255), primary_key=True)
    data: Mapped[dict[str, Any]] = mapped_column(JSON)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime, index=True)


class MonitoredArtist(Base):
    __tablename__ = "monitored_artists"
    id: Mapped[int] = mapped_column(primary_key=True)
    spotify_artist_id: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(512))
    image_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    known_album_ids: Mapped[list[Any]] = mapped_column(JSON, default=list)
    monitored_since: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_checked: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class TaskState(Base):
    __tablename__ = "tasks"
    name: Mapped[str] = mapped_column(String(64), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    interval_seconds: Mapped[int] = mapped_column(Integer)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_status: Mapped[str | None] = mapped_column(String(16), nullable=True)  # ok|error|skipped
    last_duration: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_log: Mapped[str | None] = mapped_column(Text, nullable=True)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


# --------------------------------------------------------------------------- v2 (additive)

class AppMeta(Base):
    """Key/value facts about this install: app version, schema version, upgrade backup, discover progress."""

    __tablename__ = "app_meta"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class UserFlag(Base):
    """Per-admin boolean flags (e.g. the "Welcome to v2" intro was seen)."""

    __tablename__ = "user_flags"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[bool] = mapped_column(Boolean, default=False)


class RecCandidate(Base):
    """A cached, already Spotify-resolved recommendation (artist or album)."""

    __tablename__ = "rec_candidates"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(8))  # artist|album
    spotify_id: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(512))
    subtitle: Mapped[str | None] = mapped_column(String(512), nullable=True)  # album: the artist name
    image_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    spotify_artist_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reason: Mapped[str] = mapped_column(String(512), default="")
    reason_artist: Mapped[str | None] = mapped_column(String(512), nullable=True)
    source: Mapped[str] = mapped_column(String(16), default="listenbrainz")
    score: Mapped[float] = mapped_column(Float, default=0.0)
    run_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    __table_args__ = (UniqueConstraint("kind", "spotify_id", name="uq_rec_kind_spotify"),)


class RecDismissal(Base):
    """"Not interested": never suggest this artist/album again (until the user resets dismissals)."""

    __tablename__ = "rec_dismissals"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(8))
    spotify_id: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(512), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    __table_args__ = (UniqueConstraint("kind", "spotify_id", name="uq_dismiss_kind_spotify"),)


class MbArtistCache(Base):
    """Artist name -> MusicBrainz id lookups (so the daily task rarely repeats them)."""

    __tablename__ = "mb_artist_cache"
    name_key: Mapped[str] = mapped_column(String(255), primary_key=True)
    mbid: Mapped[str | None] = mapped_column(String(40), nullable=True)
    checked_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
