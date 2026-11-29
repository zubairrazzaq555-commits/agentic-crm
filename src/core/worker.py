"""Agentic CRM — Background Worker Service.

Provides an autonomous async worker loop for polling the SQLite task queue,
atomic task claiming, timeout-guarded execution via GrandparentOrchestrator,
retry management with backoff, and crash/stale-task recovery.
"""

from __future__ import annotations

import asyncio
from datetime import date, datetime
import logging
from typing import TYPE_CHECKING, Any, Dict, List, Optional
import uuid

if TYPE_CHECKING:
    from src.agents.orchestrator.orchestrator import GrandparentOrchestrator

from src.config import Settings, get_settings
from src.core.task import (
    TaskStatus,
    claim_next_task,
    get_task,
    recover_stale_tasks,
    retry_task,
    update_task_status,
)
from src.database.connection import DatabaseManager
from src.providers.router import ModelRouter

logger = logging.getLogger("agentic_crm.core.worker")


def _sanitize_for_json(data: Any) -> Any:
    """Recursively sanitize complex types (dates, datetimes, non-dict objects) for JSON serialization."""
    if isinstance(data, (datetime, date)):
        return data.isoformat()
    if isinstance(data, dict):
        return {k: _sanitize_for_json(v) for k, v in data.items() if not k.startswith("_")}
    if isinstance(data, (list, tuple, set)):
        return [_sanitize_for_json(item) for item in data]
    if hasattr(data, "to_dict") and callable(getattr(data, "to_dict")):
        return _sanitize_for_json(data.to_dict())
    if hasattr(data, "__dict__"):
        return _sanitize_for_json(
            {k: v for k, v in data.__dict__.items() if not k.startswith("_")}
        )
    return data


class Worker:
    """Asynchronous background worker polling and executing queued CRM tasks.

    Responsibilities:
    - Poll the persistent SQLite queue for PENDING tasks.
    - Atomically claim tasks so concurrent workers cannot duplicate work.
    - Execute tasks through GrandparentOrchestrator and ModelRouter.
    - Enforce per-task execution timeouts.
    - Manage task retries and maximum failure limits.
    - Sweep and recover stale/orphaned RUNNING tasks on startup.
    - Support graceful shutdown without corrupting or abandoning active tasks.
    """

    def __init__(
        self,
        db: DatabaseManager,
        orchestrator: Optional[GrandparentOrchestrator] = None,
        router: Optional[ModelRouter] = None,
        settings: Optional[Settings] = None,
        worker_id: Optional[str] = None,
        poll_interval: Optional[float] = None,
        task_timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
        retry_backoff_base: Optional[float] = None,
        stale_threshold: Optional[float] = None,
    ) -> None:
        """Initialize the background worker.

        Args:
            db: Initialized DatabaseManager instance.
            orchestrator: GrandparentOrchestrator instance. If None, created with router.
            router: ModelRouter instance for intelligent model selection.
            settings: Optional Settings override.
            worker_id: Unique worker string ID. If None, generated automatically.
            poll_interval: Queue polling interval in seconds.
            task_timeout: Maximum execution duration for a single task in seconds.
            max_retries: Maximum retry ceiling before marking a task FAILED.
            retry_backoff_base: Base backoff multiplier in seconds for retries.
            stale_threshold: Threshold in seconds to classify an abandoned task as stale.
        """
        self.db = db
        self.router = router
        if orchestrator is not None:
            self.orchestrator = orchestrator
        else:
            from src.agents.orchestrator.orchestrator import GrandparentOrchestrator
            self.orchestrator = GrandparentOrchestrator(router=router)
        self.settings = settings or get_settings()

        self.worker_id = worker_id or f"worker-{uuid.uuid4().hex[:8]}"
        self.poll_interval = (
            poll_interval
            if poll_interval is not None
            else self.settings.worker_poll_interval
        )
        self.task_timeout = (
            task_timeout
            if task_timeout is not None
            else self.settings.worker_task_timeout
        )
        self.max_retries = (
            max_retries
            if max_retries is not None
            else self.settings.worker_max_retries
        )
        self.retry_backoff_base = (
            retry_backoff_base
            if retry_backoff_base is not None
            else self.settings.worker_retry_backoff_base
        )
        self.stale_threshold = (
            stale_threshold
            if stale_threshold is not None
            else self.settings.worker_stale_task_threshold
        )

        self._stop_event = asyncio.Event()
        self._running = False
        self._loop_task: Optional[asyncio.Task[None]] = None
        self._current_task_id: Optional[str] = None

        # Metrics & diagnostics
        self.tasks_processed: int = 0
        self.tasks_succeeded: int = 0
        self.tasks_failed: int = 0
        self.tasks_retried: int = 0

    @property
    def is_running(self) -> bool:
        """Whether the worker background loop is active."""
        return self._running

    @property
    def current_task_id(self) -> Optional[str]:
        """ID of the task currently being executed by this worker, if any."""
        return self._current_task_id

    async def recover_stale_tasks(
        self,
        force_recovery: bool = False,
    ) -> List[Dict[str, Any]]:
        """Recover abandoned RUNNING tasks from prior crashes or terminations.

        Args:
            force_recovery: If True, recovers all RUNNING tasks regardless of elapsed age.

        Returns:
            List of recovered task dictionaries.
        """
        threshold = 0.0 if force_recovery else self.stale_threshold
        logger.info(
            "Worker %s scanning for stale tasks (threshold=%.1fs, max_retries=%d)",
            self.worker_id,
            threshold,
            self.max_retries,
        )
        recovered = await recover_stale_tasks(
            self.db,
            stale_threshold_seconds=threshold,
            max_retries=self.max_retries,
        )
        if recovered:
            logger.info("Worker %s recovered %d stale task(s)", self.worker_id, len(recovered))
        return recovered

    async def execute_claimed_task(self, task: Dict[str, Any]) -> Dict[str, Any]:
        """Execute a single claimed task through the orchestrator with timeout and retry guards.

        Args:
            task: Task dictionary in RUNNING status (claimed from queue).

        Returns:
            Updated task dictionary after completion or retry/failure.
        """
        task_id = task["id"]
        task_type = task["task_type"]
        raw_payload = task.get("payload") or {}
        payload = dict(raw_payload) if isinstance(raw_payload, dict) else {"data": raw_payload}

        payload["_db"] = self.db
        payload["db_url"] = self.db.database_url
        if self.router is not None and "_router" not in payload:
            payload["_router"] = self.router

        self._current_task_id = task_id
        self.tasks_processed += 1
        logger.info("Worker %s started task %s ('%s')", self.worker_id, task_id, task_type)

        try:
            # Wrap execution in timeout
            orch_state = await asyncio.wait_for(
                self.orchestrator.aexecute(
                    task_id=task_id,
                    task_type=task_type,
                    input_payload=payload,
                ),
                timeout=self.task_timeout,
            )

            execution_status = orch_state.get("execution_status", "FAILED")
            sanitized_state = _sanitize_for_json(orch_state)

            if execution_status == "SUCCESS":
                await update_task_status(
                    self.db,
                    task_id,
                    TaskStatus.COMPLETED,
                    result=sanitized_state,
                )
                self.tasks_succeeded += 1
                logger.info("Worker %s completed task %s successfully", self.worker_id, task_id)
            else:
                err_msg = (
                    orch_state.get("error_message")
                    or (
                        orch_state.get("delegation_result", {})
                        .get("sales_agent_result", {})
                        .get("handler_result", {})
                        .get("error")
                    )
                    or "Orchestrator execution returned FAILED status"
                )
                logger.warning(
                    "Worker %s task %s execution returned FAILED: %s",
                    self.worker_id,
                    task_id,
                    err_msg,
                )
                updated = await retry_task(
                    self.db,
                    task_id,
                    error=err_msg,
                    max_retries=self.max_retries,
                )
                if updated["status"] == TaskStatus.PENDING.value:
                    self.tasks_retried += 1
                else:
                    self.tasks_failed += 1

        except asyncio.TimeoutError:
            timeout_err = f"Task timed out after {self.task_timeout}s"
            logger.error("Worker %s task %s timed out", self.worker_id, task_id)
            updated = await retry_task(
                self.db,
                task_id,
                error=timeout_err,
                max_retries=self.max_retries,
            )
            if updated["status"] == TaskStatus.PENDING.value:
                self.tasks_retried += 1
            else:
                self.tasks_failed += 1

        except Exception as exc:
            logger.error(
                "Worker %s unexpected error executing task %s: %s",
                self.worker_id,
                task_id,
                exc,
                exc_info=True,
            )
            updated = await retry_task(
                self.db,
                task_id,
                error=f"Unhandled exception: {exc}",
                max_retries=self.max_retries,
            )
            if updated["status"] == TaskStatus.PENDING.value:
                self.tasks_retried += 1
            else:
                self.tasks_failed += 1

        finally:
            self._current_task_id = None

        final_task = await get_task(self.db, task_id)
        assert final_task is not None
        return final_task

    async def process_one(self) -> Optional[Dict[str, Any]]:
        """Attempt to claim and execute one task from the queue.

        Returns:
            Executed task dictionary, or None if the queue was empty.
        """
        task = await claim_next_task(self.db, worker_id=self.worker_id)
        if task is None:
            return None
        return await self.execute_claimed_task(task)

    async def run(self) -> None:
        """Run the worker polling loop until stopped.

        Gracefully sweeps stale tasks on startup, polls the queue at
        configured intervals, and exits cleanly when stop() is called.
        """
        self._running = True
        self._stop_event.clear()
        logger.info("Worker %s started polling loop (interval=%.2fs)", self.worker_id, self.poll_interval)

        # 1. Startup recovery sweep
        try:
            await self.recover_stale_tasks()
        except Exception as exc:
            logger.warning("Worker %s startup recovery error: %s", self.worker_id, exc)

        # 2. Main polling loop
        try:
            while not self._stop_event.is_set():
                try:
                    task = await self.process_one()
                    if task is not None:
                        # Processed a task; immediately check for more without sleeping
                        continue
                except asyncio.CancelledError:
                    logger.info("Worker %s received cancellation signal", self.worker_id)
                    break
                except Exception as exc:
                    logger.error("Worker %s loop error during task claim: %s", self.worker_id, exc)

                # Queue was empty or error occurred; wait for poll interval or stop signal
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=self.poll_interval)
                except asyncio.TimeoutError:
                    # Timeout is normal when stop_event is not set
                    pass

        finally:
            self._running = False
            logger.info(
                "Worker %s stopped. (Processed: %d, Succeeded: %d, Failed: %d, Retried: %d)",
                self.worker_id,
                self.tasks_processed,
                self.tasks_succeeded,
                self.tasks_failed,
                self.tasks_retried,
            )

    async def start(self) -> asyncio.Task[None]:
        """Start the worker running as a background asyncio task.

        Returns:
            The background asyncio.Task.
        """
        if self._running:
            raise RuntimeError(f"Worker {self.worker_id} is already running.")
        self._running = True
        self._loop_task = asyncio.create_task(self.run())
        return self._loop_task

    async def stop(self, wait: bool = True) -> None:
        """Signal the worker to stop gracefully.

        Args:
            wait: If True, waits for the background task to complete before returning.
        """
        logger.info("Signaling worker %s to stop gracefully...", self.worker_id)
        self._stop_event.set()
        if wait and self._loop_task is not None:
            await self._loop_task
            self._loop_task = None
