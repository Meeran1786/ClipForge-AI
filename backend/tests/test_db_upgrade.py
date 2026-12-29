"""Upgrading an existing database: a checked backup first (including changes still in the WAL file),
then only new tables and nullable columns; every existing row and setting is kept."""

from __future__ import annotations

import json
import sqlite3

from sqlalchemy import create_engine
from sqlalchemy.engine import URL

from clipforge.db import backup_database, make_engine, make_session_factory, pending_changes
from clipforge.models import Base, ChannelStat, Setting, VideoStat

WEIGHTS = {"entertainment": 0.1628, "emotion": 0.1008, "surprise": 0.1008, "retention": 0.2171, "context": 0.0775,
           "replay": 0.0775, "standalone": 0.0698, "hook": 0.1163, "audio_quality": 0.0388, "visual_quality": 0.0388}
OUTREACH = {"sender_name": "Sam", "auto_send": True, "daily_limit": 5}


def old_database(path):
    """A database as an earlier version made it: no analytics tables, and clips without the newest column."""
    old = [t for t in Base.metadata.sorted_tables if t.name not in ("video_stats", "channel_stats")]
    eng = create_engine(URL.create("sqlite", database=str(path)))
    Base.metadata.create_all(eng, tables=old)
    eng.dispose()
    con = sqlite3.connect(path)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute('ALTER TABLE clips DROP COLUMN title_overlay')
    con.execute("INSERT INTO settings(key, value) VALUES ('score_weights', ?)", (json.dumps(WEIGHTS),))
    con.execute("INSERT INTO settings(key, value) VALUES ('outreach', ?)", (json.dumps(OUTREACH),))
    con.execute("INSERT INTO projects(title, source_kind, rights_status, options, created_at, updated_at, status) "
                "VALUES ('My stream', 'local', 'own', '{}', '2026-11-01', '2026-11-01', 'ready')")
    con.execute("INSERT INTO clips(project_id, status, created_at, score, youtube) "
                "VALUES (1, 'exported', '2026-11-02', 82, '{\"video_id\": \"vidA\"}')")
    con.commit()
    return con  # left open, so the rows above are still only in the WAL file


def test_an_older_database_is_backed_up_then_upgraded_without_losing_anything(tmp_path):
    path = tmp_path / "clipforge.db"
    writer = old_database(path)
    assert (tmp_path / "clipforge.db-wal").stat().st_size > 0  # the rows are in the WAL, not yet in the file
    changes = pending_changes(path)
    assert {"video_stats", "channel_stats", "clips.title_overlay"} <= set(changes)

    engine = make_engine(path)
    backups = list((tmp_path / "backups").glob("clipforge-*-before-upgrade.db"))
    assert len(backups) == 1
    b = sqlite3.connect(backups[0])
    assert json.loads(b.execute("SELECT value FROM settings WHERE key='score_weights'").fetchone()[0]) == WEIGHTS
    assert b.execute("SELECT COUNT(*) FROM clips").fetchone()[0] == 1
    assert "video_stats" not in {r[0] for r in b.execute("SELECT name FROM sqlite_master")}  # taken before
    b.close()

    with make_session_factory(engine)() as s:
        assert s.get(Setting, "score_weights").value == WEIGHTS  # the owner's weights, exactly
        assert s.get(Setting, "outreach").value == OUTREACH  # old keys kept, auto_send included (never read)
        assert s.query(VideoStat).count() == 0 and s.query(ChannelStat).count() == 0
    con = sqlite3.connect(path)
    assert con.execute("SELECT title, rights_status FROM projects").fetchall() == [("My stream", "own")]
    assert con.execute("SELECT score, youtube, title_overlay FROM clips").fetchall() == [
        (82, '{"video_id": "vidA"}', None)]
    con.close()
    assert pending_changes(path) == []
    engine.dispose()
    writer.close()

    make_engine(path).dispose()  # up to date now: no second backup
    assert len(list((tmp_path / "backups").glob("*.db"))) == 1


def test_a_new_database_needs_no_backup(tmp_path):
    path = tmp_path / "fresh.db"
    make_engine(path).dispose()
    assert pending_changes(path) == [] and not (tmp_path / "backups").exists()


def test_backup_copies_are_never_overwritten(tmp_path):
    path = tmp_path / "clipforge.db"
    old_database(path).close()
    a, b = backup_database(path, "x"), backup_database(path, "x")
    assert a != b and a.is_file() and b.is_file()
