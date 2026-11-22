"""SQLite 项目与数据快照存取：保存/载入/列出/删除估值项目及财报快照。

表结构：
- projects(id, name, ticker, market, created_at, updated_at, payload, snapshot_id)
- snapshots(id, ticker, market, created_at, payload)
"""
from contextlib import closing
import json
import sqlite3
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

if getattr(sys, "frozen", False):
    DEFAULT_DB_PATH = Path(sys.executable).resolve().parent / "data" / "projects.db"
else:
    DEFAULT_DB_PATH = Path(__file__).resolve().parents[2] / "data" / "projects.db"

_INITIALIZED_PATHS: set[str] = set()


def _ensure_schema(conn: sqlite3.Connection) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS projects (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            ticker TEXT NOT NULL,
            market TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            payload TEXT NOT NULL,
            snapshot_id TEXT
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS snapshots (
            id TEXT PRIMARY KEY,
            ticker TEXT NOT NULL,
            market TEXT NOT NULL,
            created_at TEXT NOT NULL,
            payload TEXT NOT NULL
        )
    """)
    # 向后兼容旧库：补加 snapshot_id 列
    cols = {row[1] for row in conn.execute("PRAGMA table_info(projects)").fetchall()}
    if "snapshot_id" not in cols:
        conn.execute("ALTER TABLE projects ADD COLUMN snapshot_id TEXT")
    conn.commit()


def init_db(db_path: Path = None) -> None:
    path = Path(db_path) if db_path else DEFAULT_DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(str(path))) as conn:
        _ensure_schema(conn)
    _INITIALIZED_PATHS.add(str(path.resolve()))


def _connect(db_path: Path = None) -> sqlite3.Connection:
    path = Path(db_path) if db_path else DEFAULT_DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    key = str(path.resolve())
    if key not in _INITIALIZED_PATHS:
        _ensure_schema(conn)
        _INITIALIZED_PATHS.add(key)
    return conn


def save_snapshot(ticker: str, market: str, payload: dict, db_path: Path = None) -> dict:
    sid = str(uuid.uuid4())
    now = datetime.now().isoformat()
    with closing(_connect(db_path)) as conn:
        with conn:
            conn.execute(
                "INSERT INTO snapshots (id, ticker, market, created_at, payload) VALUES (?, ?, ?, ?, ?)",
                (sid, ticker, market, now, json.dumps(payload, ensure_ascii=False)),
            )
        row = conn.execute("SELECT * FROM snapshots WHERE id = ?", (sid,)).fetchone()
    return _snapshot_row_to_dict(row)


def load_snapshot(snapshot_id: str, db_path: Path = None) -> Optional[dict]:
    if not snapshot_id:
        return None
    with closing(_connect(db_path)) as conn:
        row = conn.execute("SELECT * FROM snapshots WHERE id = ?", (snapshot_id,)).fetchone()
    return _snapshot_row_to_dict(row) if row else None


def save_project(
    name: str,
    ticker: str,
    market: str,
    payload: dict,
    project_id: Optional[str] = None,
    db_path: Path = None,
    snapshot: Optional[dict] = None,
    snapshot_id: Optional[str] = None,
) -> dict:
    now = datetime.now().isoformat()
    pid = project_id or str(uuid.uuid4())
    effective_snapshot_id = snapshot_id
    if snapshot is not None:
        saved_snap = save_snapshot(ticker, market, snapshot, db_path=db_path)
        effective_snapshot_id = saved_snap["id"]

    with closing(_connect(db_path)) as conn:
        with conn:
            existing = conn.execute(
                "SELECT id, snapshot_id FROM projects WHERE id = ?", (pid,)
            ).fetchone()
            if existing:
                keep_snap = effective_snapshot_id or existing["snapshot_id"]
                conn.execute(
                    "UPDATE projects SET name=?, ticker=?, market=?, updated_at=?, payload=?, snapshot_id=? WHERE id=?",
                    (name, ticker, market, now, json.dumps(payload, ensure_ascii=False), keep_snap, pid),
                )
            else:
                conn.execute(
                    "INSERT INTO projects (id, name, ticker, market, created_at, updated_at, payload, snapshot_id) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (pid, name, ticker, market, now, now, json.dumps(payload, ensure_ascii=False), effective_snapshot_id),
                )
        row = conn.execute("SELECT * FROM projects WHERE id = ?", (pid,)).fetchone()
    result = _row_to_dict(row)
    if result.get("snapshot_id"):
        snap = load_snapshot(result["snapshot_id"], db_path=db_path)
        if snap:
            result["snapshot"] = snap["payload"]
    return result


def load_project(project_id: str, db_path: Path = None) -> Optional[dict]:
    with closing(_connect(db_path)) as conn:
        row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    if not row:
        return None
    result = _row_to_dict(row)
    if result.get("snapshot_id"):
        snap = load_snapshot(result["snapshot_id"], db_path=db_path)
        if snap:
            result["snapshot"] = snap["payload"]
    return result


def list_projects(db_path: Path = None) -> list:
    with closing(_connect(db_path)) as conn:
        rows = conn.execute("SELECT * FROM projects ORDER BY updated_at DESC").fetchall()
    return [_row_to_dict(r) for r in rows]


def delete_project(project_id: str, db_path: Path = None) -> bool:
    with closing(_connect(db_path)) as conn:
        with conn:
            cur = conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
            deleted = cur.rowcount > 0
    return deleted


def _row_to_dict(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "name": row["name"],
        "ticker": row["ticker"],
        "market": row["market"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "payload": json.loads(row["payload"]),
        "snapshot_id": row["snapshot_id"],
    }


def _snapshot_row_to_dict(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "ticker": row["ticker"],
        "market": row["market"],
        "created_at": row["created_at"],
        "payload": json.loads(row["payload"]),
    }


__all__ = [
    "init_db",
    "save_snapshot",
    "load_snapshot",
    "save_project",
    "load_project",
    "list_projects",
    "delete_project",
    "DEFAULT_DB_PATH",
]
