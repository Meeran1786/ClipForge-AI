"""SQLite engine and session factory."""

from __future__ import annotations

import logging
import sqlite3
from datetime import datetime
from pathlib import Path

from sqlalchemy import Engine, create_engine, event, inspect, text
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session, sessionmaker

from .models import Base

log = logging.getLogger(__name__)


def pending_changes(db_path: Path) -> list[str]:
    """Tables and columns the code has that an existing database lacks (read only; changes nothing).
    A database that does not exist yet, or has no tables, needs no backup and gives []."""
    if not Path(db_path).is_file():
        return []
    con = sqlite3.connect(str(db_path), timeout=30)
    try:
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not tables:
            return []
        out = []
        for table in Base.metadata.sorted_tables:
            if table.name not in tables:
                out.append(table.name)
                continue
            have = {r[1] for r in con.execute(f'PRAGMA table_info("{table.name}")')}
            out += [f"{table.name}.{c.name}" for c in table.columns if c.name not in have]
        return out
    finally:
        con.close()


def backup_database(db_path: Path, label: str = "backup") -> Path:
    """A complete copy of the database in `backups/` beside it, taken with SQLite's own backup API, so
    changes still in the WAL file are included. The copy is checked (integrity and row counts) before
    it is trusted; a bad copy raises and nothing else happens."""
    db_path = Path(db_path)
    dest_dir = db_path.parent / "backups"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{db_path.stem}-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{label}.db"
    n = 1
    while dest.exists():
        n += 1
        dest = dest.with_name(f"{dest.stem}-{n}.db")
    src = sqlite3.connect(str(db_path), timeout=30)
    dst = sqlite3.connect(str(dest))
    try:
        src.backup(dst)
        tables = [r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        for t in tables:
            a = src.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
            b = dst.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
            if a != b:
                raise RuntimeError(f"Backup of {db_path} is incomplete ({t}: {b} of {a} rows); nothing was changed.")
        if dst.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError(f"Backup of {db_path} failed its integrity check; nothing was changed.")
    finally:
        dst.close()
        src.close()
    return dest


def make_engine(db_path: Path) -> Engine:
    # Before the schema of an existing database is changed, a checked backup is taken; if that fails,
    # the app does not start rather than change an unbacked-up database.
    changes = pending_changes(db_path)
    if changes:
        dest = backup_database(db_path, "before-upgrade")
        log.info("Database backed up to %s before adding: %s", dest, ", ".join(changes))
    engine = create_engine(
        URL.create("sqlite", database=str(db_path)),
        connect_args={"check_same_thread": False, "timeout": 30},
    )

    @event.listens_for(engine, "connect")
    def _pragmas(dbapi_conn, _record):  # noqa: ANN001
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA synchronous=NORMAL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    Base.metadata.create_all(engine)
    add_missing_columns(engine)
    return engine


def add_missing_columns(engine: Engine) -> list[str]:
    """Bring an older database up to date with columns added since it was made.

    Later phases only ever add nullable columns, which SQLite can do in place,
    so existing projects keep working after an update. Returns what was added.
    """
    added: list[str] = []
    inspector = inspect(engine)
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            existing = {c["name"] for c in inspector.get_columns(table.name)}
            for column in table.columns:
                if column.name in existing:
                    continue
                if not column.nullable:
                    raise RuntimeError(
                        f"Cannot add required column {table.name}.{column.name} to an existing database"
                    )
                col_type = column.type.compile(dialect=engine.dialect)
                conn.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN "{column.name}" {col_type}'))
                added.append(f"{table.name}.{column.name}")
    return added


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(engine, expire_on_commit=False)
