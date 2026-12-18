"""SQLite persistence (stdlib sqlite3 — no ORM needed on Termux).

Schema is versioned via a ``schema_migrations`` table so later phases can
migrate in place instead of recreating the database. Tables created now
(projects, tasks, providers, usage_records) are the foundation that the
agent, provider manager and cost system build on in Phases 2-3.
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = 4

_DDL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    project_id TEXT REFERENCES projects(id),
    kind TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    current_step TEXT NOT NULL DEFAULT '',
    completed_steps TEXT NOT NULL DEFAULT '[]',
    failed_steps TEXT NOT NULL DEFAULT '[]',
    provider TEXT NOT NULL DEFAULT '',
    params TEXT NOT NULL DEFAULT '{}',
    outputs TEXT NOT NULL DEFAULT '[]',
    error TEXT NOT NULL DEFAULT '',
    retry_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS providers (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'api',
    base_url TEXT NOT NULL DEFAULT '',
    is_paid INTEGER NOT NULL DEFAULT 0,
    capabilities TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL REFERENCES conversations(id),
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    meta TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS assets (
    id TEXT PRIMARY KEY,
    project_id TEXT REFERENCES projects(id),
    kind TEXT NOT NULL,
    path TEXT NOT NULL,
    prompt TEXT NOT NULL DEFAULT '',
    provider TEXT NOT NULL DEFAULT '',
    meta TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS usage_records (
    id TEXT PRIMARY KEY,
    project_id TEXT REFERENCES projects(id),
    provider_id TEXT REFERENCES providers(id),
    operation TEXT NOT NULL,
    estimated_cost_usd REAL,
    actual_cost_usd REAL,
    created_at TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Database:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.conn = sqlite3.connect(str(path))
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self._migrate()

    def _migrate(self) -> None:
        self.conn.executescript(_DDL)
        row = self.conn.execute("SELECT MAX(version) AS v FROM schema_migrations").fetchone()
        if (row["v"] or 0) < SCHEMA_VERSION:
            self.conn.execute(
                "INSERT OR IGNORE INTO schema_migrations(version, applied_at) VALUES (?, ?)",
                (SCHEMA_VERSION, _now()),
            )
        # v3: provider configuration columns (key itself is never stored,
        # only the name of the environment variable that holds it)
        cols = {r["name"] for r in self.conn.execute("PRAGMA table_info(providers)")}
        for col, ddl in {
            "model": "ALTER TABLE providers ADD COLUMN model TEXT NOT NULL DEFAULT ''",
            "api_key_env": "ALTER TABLE providers ADD COLUMN api_key_env TEXT NOT NULL DEFAULT ''",
            "enabled": "ALTER TABLE providers ADD COLUMN enabled INTEGER NOT NULL DEFAULT 1",
            "priority": "ALTER TABLE providers ADD COLUMN priority INTEGER NOT NULL DEFAULT 100",
            "input_price_per_1k": "ALTER TABLE providers ADD COLUMN input_price_per_1k REAL",
            "output_price_per_1k": "ALTER TABLE providers ADD COLUMN output_price_per_1k REAL",
        }.items():
            if col not in cols:
                self.conn.execute(ddl)
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    # --- projects -------------------------------------------------------
    def create_project(self, name: str, description: str = "") -> dict:
        pid = uuid.uuid4().hex[:12]
        now = _now()
        self.conn.execute(
            "INSERT INTO projects(id,name,description,status,created_at,updated_at) VALUES (?,?,?,?,?,?)",
            (pid, name, description, "active", now, now),
        )
        self.conn.commit()
        return self.get_project(pid)

    def get_project(self, project_id: str) -> dict | None:
        row = self.conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
        return dict(row) if row else None

    def list_projects(self) -> list[dict]:
        rows = self.conn.execute("SELECT * FROM projects ORDER BY created_at DESC").fetchall()
        return [dict(r) for r in rows]

    # --- tasks (job persistence foundation) -----------------------------
    def create_task(self, kind: str, params: dict | None = None, project_id: str | None = None) -> dict:
        tid = uuid.uuid4().hex[:12]
        now = _now()
        self.conn.execute(
            "INSERT INTO tasks(id,project_id,kind,params,created_at,updated_at) VALUES (?,?,?,?,?,?)",
            (tid, project_id, kind, json.dumps(params or {}, ensure_ascii=False), now, now),
        )
        self.conn.commit()
        return self.get_task(tid)

    def get_task(self, task_id: str) -> dict | None:
        row = self.conn.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        return dict(row) if row else None

    def list_tasks(self, status: str | None = None) -> list[dict]:
        if status:
            rows = self.conn.execute(
                "SELECT * FROM tasks WHERE status=? ORDER BY created_at DESC", (status,)
            ).fetchall()
        else:
            rows = self.conn.execute("SELECT * FROM tasks ORDER BY created_at DESC").fetchall()
        return [dict(r) for r in rows]

    def update_task(self, task_id: str, **fields) -> dict | None:
        allowed = {"status", "current_step", "completed_steps", "failed_steps",
                   "provider", "outputs", "error", "retry_count"}
        updates = {k: v for k, v in fields.items() if k in allowed}
        if not updates:
            return self.get_task(task_id)
        for key in ("completed_steps", "failed_steps", "outputs"):
            if key in updates and not isinstance(updates[key], str):
                updates[key] = json.dumps(updates[key], ensure_ascii=False)
        sets = ", ".join(f"{k}=?" for k in updates)
        self.conn.execute(
            f"UPDATE tasks SET {sets}, updated_at=? WHERE id=?",
            (*updates.values(), _now(), task_id),
        )
        self.conn.commit()
        return self.get_task(task_id)

    def unfinished_tasks(self) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM tasks WHERE status IN ('pending','running','paused','awaiting_approval','blocked','failed') ORDER BY created_at"
        ).fetchall()
        return [dict(r) for r in rows]

    # --- conversations (agent memory) -----------------------------------
    def create_conversation(self, title: str = "") -> dict:
        cid = uuid.uuid4().hex[:12]
        now = _now()
        self.conn.execute(
            "INSERT INTO conversations(id,title,created_at,updated_at) VALUES (?,?,?,?)",
            (cid, title, now, now))
        self.conn.commit()
        return {"id": cid, "title": title, "created_at": now, "updated_at": now}

    def add_message(self, conversation_id: str, role: str, content: str, meta: dict | None = None) -> dict:
        mid = uuid.uuid4().hex[:12]
        now = _now()
        self.conn.execute(
            "INSERT INTO messages(id,conversation_id,role,content,meta,created_at) VALUES (?,?,?,?,?,?)",
            (mid, conversation_id, role, content, json.dumps(meta or {}, ensure_ascii=False), now))
        self.conn.execute("UPDATE conversations SET updated_at=? WHERE id=?", (now, conversation_id))
        self.conn.commit()
        return {"id": mid, "conversation_id": conversation_id, "role": role,
                "content": content, "created_at": now}

    def list_messages(self, conversation_id: str, limit: int = 50) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM messages WHERE conversation_id=? ORDER BY created_at, rowid LIMIT ?",
            (conversation_id, limit)).fetchall()
        return [dict(r) for r in rows]

    def latest_conversation(self) -> dict | None:
        row = self.conn.execute(
            "SELECT * FROM conversations ORDER BY updated_at DESC LIMIT 1").fetchone()
        return dict(row) if row else None

    # --- providers ------------------------------------------------------
    def add_asset(self, kind: str, path: str, prompt: str = "", provider: str = "",
                  project_id: str | None = None, meta: dict | None = None) -> dict:
        aid = uuid.uuid4().hex[:12]
        self.conn.execute(
            "INSERT INTO assets(id,project_id,kind,path,prompt,provider,meta,created_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (aid, project_id, kind, path, prompt, provider,
             json.dumps(meta or {}, ensure_ascii=False), _now()))
        self.conn.commit()
        return {"id": aid, "kind": kind, "path": path, "prompt": prompt, "provider": provider}

    def list_assets(self, kind: str | None = None) -> list[dict]:
        if kind:
            rows = self.conn.execute(
                "SELECT * FROM assets WHERE kind=? ORDER BY created_at DESC", (kind,)).fetchall()
        else:
            rows = self.conn.execute("SELECT * FROM assets ORDER BY created_at DESC").fetchall()
        return [dict(r) for r in rows]

    def list_providers(self) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM providers ORDER BY category, priority, name").fetchall()
        return [dict(r) for r in rows]

    def add_provider(self, name: str, category: str, base_url: str, model: str = "",
                     api_key_env: str = "", is_paid: bool = False,
                     capabilities: list | None = None, kind: str = "openai-compatible",
                     priority: int = 100, input_price_per_1k: float | None = None,
                     output_price_per_1k: float | None = None) -> dict:
        pid = uuid.uuid4().hex[:12]
        self.conn.execute(
            "INSERT INTO providers(id,name,category,kind,base_url,is_paid,capabilities,"
            "created_at,model,api_key_env,priority,input_price_per_1k,output_price_per_1k) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (pid, name, category, kind, base_url.rstrip("/"), int(is_paid),
             json.dumps(capabilities or []), _now(), model, api_key_env, priority,
             input_price_per_1k, output_price_per_1k))
        self.conn.commit()
        return self.get_provider(pid)

    def get_provider(self, provider_id: str) -> dict | None:
        row = self.conn.execute("SELECT * FROM providers WHERE id=?", (provider_id,)).fetchone()
        if row:
            return dict(row)
        row = self.conn.execute("SELECT * FROM providers WHERE name=?", (provider_id,)).fetchone()
        return dict(row) if row else None

    def remove_provider(self, provider_id: str) -> bool:
        prov = self.get_provider(provider_id)
        if not prov:
            return False
        self.conn.execute("DELETE FROM providers WHERE id=?", (prov["id"],))
        self.conn.commit()
        return True

    def record_usage(self, provider_id: str, operation: str,
                     estimated_cost_usd: float | None = None,
                     actual_cost_usd: float | None = None,
                     project_id: str | None = None) -> dict:
        uid = uuid.uuid4().hex[:12]
        self.conn.execute(
            "INSERT INTO usage_records(id,project_id,provider_id,operation,"
            "estimated_cost_usd,actual_cost_usd,created_at) VALUES (?,?,?,?,?,?,?)",
            (uid, project_id, provider_id, operation, estimated_cost_usd,
             actual_cost_usd, _now()))
        self.conn.commit()
        return {"id": uid, "provider_id": provider_id, "operation": operation,
                "estimated_cost_usd": estimated_cost_usd, "actual_cost_usd": actual_cost_usd}

    def list_usage(self) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM usage_records ORDER BY created_at DESC").fetchall()
        return [dict(r) for r in rows]
