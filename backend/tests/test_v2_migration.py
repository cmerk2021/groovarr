"""Upgrade safety: pre-v2 backup, restore on failure, additive-only schema changes."""

from __future__ import annotations

import sqlite3

import pytest
from alembic import command

from app.db import migrate


def make_v1_db(path, rows: int = 3) -> None:
    """A v1.1 database: migrated to 0001 only, with some data in it."""
    command.upgrade(migrate.alembic_config(path), "0001_initial")
    con = sqlite3.connect(path)
    con.execute("INSERT INTO users (username, password_hash, created_at) VALUES ('admin', 'x', '2026-01-01')")
    for i in range(rows):
        con.execute(
            "INSERT INTO blacklist (username, filename, reason, created_at) VALUES (?, ?, '', '2026-01-01')",
            (f"u{i}", f"f{i}"),
        )
    con.commit()
    con.close()


def test_backup_is_created_before_migrating_and_data_survives(tmp_path):
    db, backups = tmp_path / "groovarr.db", tmp_path / "backups"
    make_v1_db(db)
    res = migrate.safe_upgrade(db, backups, stamp="20261217-120000")
    assert res.ok and res.migrated and not res.fresh
    assert res.backup == backups / "pre-v2-20261217-120000.db"
    # the backup is the old schema with the old data; the live DB is at head with the same data
    assert migrate.current_revision(res.backup) == "0001_initial"
    assert "rec_candidates" not in migrate.schema_snapshot(res.backup)
    assert migrate.current_revision(db) == migrate.head_revision() == "0002_v2"
    con = sqlite3.connect(db)
    assert con.execute("SELECT count(*) FROM blacklist").fetchone()[0] == 3
    con.close()


def test_second_start_is_a_noop_without_another_backup(tmp_path):
    db, backups = tmp_path / "groovarr.db", tmp_path / "backups"
    make_v1_db(db)
    migrate.safe_upgrade(db, backups)
    again = migrate.safe_upgrade(db, backups)
    assert again.ok and not again.migrated and again.backup is None
    assert len(list(backups.glob("pre-v2-*.db"))) == 1


def test_fresh_install_needs_no_backup(tmp_path):
    res = migrate.safe_upgrade(tmp_path / "new.db", tmp_path / "backups")
    assert res.ok and res.fresh and res.backup is None
    assert not (tmp_path / "backups").exists() or not list((tmp_path / "backups").iterdir())


def test_failed_migration_restores_backup_and_reports_error(tmp_path, monkeypatch):
    db, backups = tmp_path / "groovarr.db", tmp_path / "backups"
    make_v1_db(db)
    before = migrate.schema_snapshot(db)

    def boom(path):
        # simulate a migration that half-applies, then fails
        con = sqlite3.connect(path)
        con.execute("CREATE TABLE app_meta (key TEXT)")
        con.execute("DROP TABLE blacklist")
        con.commit()
        con.close()
        raise RuntimeError("disk exploded")

    monkeypatch.setattr(migrate, "upgrade_to_head", boom)
    res = migrate.safe_upgrade(db, backups)
    assert not res.ok and res.restored and not res.migrated
    assert "disk exploded" in res.error and "restored" in res.error
    assert migrate.schema_snapshot(db) == before  # old schema is back, including the dropped table
    assert migrate.current_revision(db) == "0001_initial"
    con = sqlite3.connect(db)
    assert con.execute("SELECT count(*) FROM blacklist").fetchone()[0] == 3
    con.close()


def test_non_additive_migration_is_rolled_back(tmp_path, monkeypatch):
    db, backups = tmp_path / "groovarr.db", tmp_path / "backups"
    make_v1_db(db)

    def drops_a_table(path):
        migrate.command.upgrade(migrate.alembic_config(path), "head")
        con = sqlite3.connect(path)
        con.execute("DROP TABLE blacklist")
        con.commit()
        con.close()

    monkeypatch.setattr(migrate, "upgrade_to_head", drops_a_table)
    res = migrate.safe_upgrade(db, backups)
    assert not res.ok and res.restored and "not additive" in res.error
    assert "blacklist" in migrate.schema_snapshot(db)


def test_no_migration_without_a_backup(tmp_path, monkeypatch):
    db = tmp_path / "groovarr.db"
    make_v1_db(db)

    def no_backup(*a, **k):
        raise OSError("read-only file system")

    monkeypatch.setattr(migrate, "backup_database", no_backup)
    res = migrate.safe_upgrade(db, tmp_path / "backups")
    assert not res.ok and "not attempted" in res.error
    assert migrate.current_revision(db) == "0001_initial"  # untouched


def test_v2_migration_is_additive_only(tmp_path):
    """Every v1 table and column survives; v2 only adds tables."""
    db = tmp_path / "groovarr.db"
    make_v1_db(db)
    before = migrate.schema_snapshot(db)
    migrate.upgrade_to_head(db)
    after = migrate.schema_snapshot(db)
    assert migrate.is_additive(before, after)
    assert set(after) - set(before) == {"app_meta", "user_flags", "rec_candidates", "rec_dismissals", "mb_artist_cache"}
    assert all(after[t] == before[t] for t in before)  # existing tables are not even widened


def test_is_additive_detects_removed_things():
    base = {"t": frozenset({"a", "b"})}
    assert migrate.is_additive(base, {"t": frozenset({"a", "b", "c"}), "u": frozenset({"x"})})
    assert not migrate.is_additive(base, {"t": frozenset({"a"})})
    assert not migrate.is_additive(base, {})


def test_v2_migration_source_has_no_destructive_operations():
    from pathlib import Path

    src = (Path(migrate.__file__).parent / "migrations" / "versions" / "0002_v2.py").read_text()
    upgrade_body = src.split("def upgrade", 1)[1].split("def downgrade", 1)[0]
    for forbidden in ("drop_table", "drop_column", "rename_table", "alter_column", "drop_index", "batch_alter_table"):
        assert forbidden not in upgrade_body


@pytest.mark.parametrize("n", [0])
def test_v1_can_still_read_the_upgraded_db(tmp_path, n):
    """v1.1's own tables are untouched, so a rollback (old image + same DB) still works."""
    db = tmp_path / "groovarr.db"
    make_v1_db(db)
    migrate.safe_upgrade(db, tmp_path / "b")
    con = sqlite3.connect(db)
    assert con.execute("SELECT username FROM users").fetchone()[0] == "admin"
    con.close()
