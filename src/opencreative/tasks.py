"""Persistent task manager (Phase 2).

A task is an ordered list of steps stored in SQLite. State is saved after
every step, so killing the process (or Android killing Termux) loses
nothing: ``resume`` continues from the first incomplete step and completed
outputs are preserved. Pause/cancel are flags checked between steps.
Steps that need an AI provider stop the task as ``blocked`` with an honest
reason until Phase 3 configures one — they are never faked as done.
"""
from __future__ import annotations

import json
from typing import Callable

from .db import Database
from .planner import PROVIDER_STEPS

MAX_RETRIES = 3
TERMINAL = {"completed", "cancelled"}


class TaskManager:
    def __init__(self, db: Database, step_handlers: dict[str, Callable] | None = None):
        self.db = db
        self.handlers = step_handlers or {}

    # --- lifecycle ------------------------------------------------------
    def create(self, kind: str, plan: dict, project_id: str | None = None,
               requires_approval: bool = False) -> dict:
        task = self.db.create_task(kind, params={"plan": plan}, project_id=project_id)
        if requires_approval:
            task = self.db.update_task(task["id"], status="awaiting_approval")
        return task

    def approve(self, task_id: str) -> dict:
        task = self._require(task_id)
        if task["status"] != "awaiting_approval":
            raise ValueError(f"task {task_id} is not awaiting approval (status={task['status']})")
        return self.db.update_task(task_id, status="pending")

    def pause(self, task_id: str) -> dict:
        task = self._require(task_id)
        if task["status"] in TERMINAL:
            raise ValueError(f"task {task_id} already {task['status']}")
        return self.db.update_task(task_id, status="paused")

    def cancel(self, task_id: str) -> dict:
        task = self._require(task_id)
        if task["status"] in TERMINAL:
            raise ValueError(f"task {task_id} already {task['status']}")
        return self.db.update_task(task_id, status="cancelled")

    def _require(self, task_id: str) -> dict:
        task = self.db.get_task(task_id)
        if not task:
            raise ValueError(f"no such task: {task_id}")
        return task

    # --- execution ------------------------------------------------------
    def run(self, task_id: str) -> dict:
        """Run/resume a task from its first incomplete step."""
        task = self._require(task_id)
        if task["status"] in TERMINAL:
            return task
        if task["status"] == "awaiting_approval":
            raise ValueError(f"task {task_id} needs approval first: opencreative jobs approve {task_id}")
        if task["status"] == "paused":
            task = self.db.update_task(task_id, status="pending")

        plan = json.loads(task["params"] or "{}").get("plan", {})
        steps: list[str] = plan.get("steps", [])
        completed: list[str] = json.loads(task["completed_steps"] or "[]")
        outputs: list = json.loads(task["outputs"] or "[]")

        for step in steps:
            if step in completed:
                continue
            # Pause/cancel may have been requested from another process.
            fresh = self._require(task_id)
            if fresh["status"] in ("paused", "cancelled"):
                return fresh
            task = self.db.update_task(task_id, status="running", current_step=step)
            try:
                output = self._run_step(step, plan, task)
            except BlockedStep as exc:
                return self.db.update_task(task_id, status="blocked", error=str(exc))
            except Exception as exc:  # recorded, retryable, never swallowed
                failed = json.loads(task["failed_steps"] or "[]") + [step]
                retries = task["retry_count"] + 1
                status = "failed" if retries >= MAX_RETRIES else "pending"
                return self.db.update_task(
                    task_id, status=status, failed_steps=failed,
                    retry_count=retries, error=f"{step}: {exc}")
            completed.append(step)
            outputs.append({"step": step, "output": output})
            task = self.db.update_task(task_id, completed_steps=completed,
                                       outputs=outputs, error="")
        return self.db.update_task(task_id, status="completed", current_step="")

    def _run_step(self, step: str, plan: dict, task: dict):
        if step in self.handlers:
            return self.handlers[step](plan=plan, task=task)
        if step == "validate_plan":
            missing = plan.get("missing", [])
            if missing:
                raise BlockedStep(f"plan is missing: {', '.join(missing)}")
            return "plan ok"
        if step == "estimate_cost":
            # No provider configured yet: cost is Unknown, never invented.
            return {"estimated_cost_usd": None, "note": "Unknown — no provider configured (Phase 3)"}
        if step in PROVIDER_STEPS:
            raise BlockedStep(
                f"step '{step}' needs an AI provider — none configured yet. "
                "Provider setup arrives in Phase 3; this job will resume from here.")
        raise BlockedStep(f"step '{step}' is not implemented yet in this phase")


class BlockedStep(Exception):
    """Step cannot run yet (missing provider/implementation) — not a failure."""
