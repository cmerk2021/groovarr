"""Run Alembic migrations safely.

Before the first v2 migration the SQLite database is copied to
``/config/backups/pre-v2-<timestamp>.db``. If the migration fails (or turns out not to be
additive), the backup is restored, the old schema is kept, and the failure is returned so the UI
can show an error banner instead of the process crashing.
"""

from __future__ import annotations

import shutil
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from app.core.logging import get_logger

log = get_logger("migrate")
_HERE = Path(__file__).resolve().parent

Schema = dict[str, frozenset[str]]  # table -> column names


def alembic_config(db_path: Path | str) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(_HERE / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    return cfg


def upgrade_to_head(db_path: Path | str) -> None:
    command.upgrade(alembic_config(db_path), "head")


def head_revision() -> str:
    return ScriptDirectory.from_config(alembic_config(":memory:")).get_current_head() or ""


def current_revision(db_path: Path | str) -> str | None:
    """Revision stamped in the database, or None for a fresh/unstamped file."""
    p = Path(db_path)
    if not p.is_file() or p.stat().st_size == 0:
        return None
    con = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
    try:
        row = con.execute("SELECT version_num FROM alembic_version").fetchone()
        return row[0] if row else None
    except sqlite3.DatabaseError:
        return None
    finally:
        con.close()


def schema_snapshot(db_path: Path | str) -> Schema:
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        tables = [r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        return {t: frozenset(r[1] for r in con.execute(f'PRAGMA table_info("{t}")')) for t in tables}
    finally:
        con.close()


def is_additive(before: Schema, after: Schema) -> bool:
    """True when every table and column that existed before still exists afterwards."""
    return all(t in after and cols <= after[t] for t, cols in before.items())


def backup_database(db_path: Path, backups_dir: Path, stamp: str | None = None) -> Path:
    backups_dir.mkdir(parents=True, exist_ok=True)
    stamp = stamp or datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = backups_dir / f"pre-v2-{stamp}.db"
    src = sqlite3.connect(str(db_path))  # the online backup API is WAL-safe
    try:
        dst = sqlite3.connect(str(dest))
        try:
            with dst:
                src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    try:
        dest.chmod(0o600)
    except OSError:
        pass
    return dest


def restore_database(db_path: Path, backup: Path) -> None:
    for suffix in ("-wal", "-shm"):
        Path(f"{db_path}{suffix}").unlink(missing_ok=True)
    shutil.copy2(backup, db_path)


@dataclass
class UpgradeResult:
    migrated: bool = False  # a migration actually ran
    fresh: bool = False  # brand-new install, nothing to back up
    backup: Path | None = None
    error: str | None = None
    restored: bool = False
    from_revision: str | None = None
    to_revision: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None


def safe_upgrade(db_path: Path | str, backups_dir: Path | str, *, stamp: str | None = None) -> UpgradeResult:
    db_path, backups_dir = Path(db_path), Path(backups_dir)
    cur = current_revision(db_path)
    head = head_revision()
    res = UpgradeResult(from_revision=cur, to_revision=head)
    if cur == head:
        return res
    existing = db_path.is_file() and db_path.stat().st_size > 0 and bool(schema_snapshot(db_path))
    before: Schema = {}
    if existing:
        try:
            res.backup = backup_database(db_path, backups_dir, stamp)
            before = schema_snapshot(db_path)
            log.info("pre-upgrade backup written to %s", res.backup)
        except Exception as exc:  # noqa: BLE001 - never migrate without a safety net
            res.error = f"Could not back up the database before upgrading ({exc}); the upgrade was not attempted."
            log.error(res.error)
            return res
    else:
        res.fresh = True
    try:
        upgrade_to_head(db_path)
        if before and not is_additive(before, schema_snapshot(db_path)):
            raise RuntimeError("migration was not additive (a table or column disappeared)")
        res.migrated = True
    except Exception as exc:  # noqa: BLE001
        log.error("database migration failed: %s", exc)
        res.error = f"Database upgrade failed ({exc.__class__.__name__}: {exc})."
        if res.backup is not None:
            try:
                restore_database(db_path, res.backup)
                res.restored = True
                res.error += f" Your previous database was restored from {res.backup.name}."
            except OSError as rexc:
                res.error += f" Restoring {res.backup.name} also failed ({rexc}); restore it manually."
        elif res.fresh:
            for suffix in ("", "-wal", "-shm"):
                Path(f"{db_path}{suffix}").unlink(missing_ok=True)
    return res
