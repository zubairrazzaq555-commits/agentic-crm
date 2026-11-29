"""Tests for Milestone 6.1 — Background Worker Loop, Timeouts & Crash Recovery.

Covers:
1. Atomic task claiming with priority and compare-and-swap.
2. Concurrent worker claiming without race conditions or duplicate execution.
3. Worker execution of CRM tasks via GrandparentOrchestrator to COMPLETED status.
4. Execution timeout handling and retry incrementing.
5. Max retry ceiling enforcement resulting in FAILED status.
6. Startup recovery of stale/orphaned RUNNING tasks.
7. Startup recovery when retries are already exhausted.
8. Background polling loop and graceful shutdown.
9. Integration with ModelRouter and dynamic model execution.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict
import pytest

from src.agents.orchestrator.orchestrator import GrandparentOrchestrator
from src.config import Settings
from src.core.task import (
    TaskStatus,
    claim_next_task,
    enqueue_task,
    get_task,
    recover_stale_tasks,
    retry_task,
    update_task_status,
)
from src.core.worker import Worker
from src.database.connection import DatabaseManager
from src.providers.base import ModelDescriptor, ModelTier, TaskComplexity
from src.providers.manager import ProviderManager
from src.providers.mock_provider import MockProvider
from src.providers.router import ModelRouter


# ===========================================================================
# Fixtures
# ===========================================================================

@pytest.fixture()
async def db(tmp_path: Path) -> DatabaseManager:
    """Provide an isolated, initialized DatabaseManager."""
    db_file = tmp_path / "test_worker.db"
    url = f"sqlite+aiosqlite:///{db_file.as_posix()}"
    manager = DatabaseManager(url)
    await manager.init_db()
    yield manager
    await manager.dispose()


@pytest.fixture()
def mock_router() -> ModelRouter:
    """Provide a configured ModelRouter with mock providers."""
    pm = ProviderManager()
    descriptor = ModelDescriptor(
        model_id="mock-slm",
        tier=ModelTier.SLM_SMALL,
        is_local=True,
        supports_structured_output=True,
        ram_required_mb=1000,
        supported_complexities={TaskComplexity.EXTRACTION, TaskComplexity.CLASSIFICATION, TaskComplexity.REASONING},
    )
    mock_prov = MockProvider(
        name="mock-slm",
        model_name="mock-slm",
        descriptor=descriptor,
        custom_response={
            "classify": '{"domain": "sales", "confidence": 0.95}',
            "intent": '{"category": "lead_management", "operation": "create_lead", "params": {"first_name": "Bob", "last_name": "Stone", "company": "StoneCorp"}}',
            "default": "MOCK_WORKER_RESPONSE",
        },
    )
    pm.register(mock_prov)
    settings = Settings(
        execution_mode="local",
        allow_cloud_fallback=False,
        allow_paid_apis=False,
    )
    return ModelRouter(provider_manager=pm, settings=settings)


# ===========================================================================
# 1. Atomic Claiming & Concurrency Tests
# ===========================================================================

class TestAtomicClaiming:
    """Verify atomic task claiming semantics in SQLite."""

    async def test_claim_next_task_priority_ordering(self, db: DatabaseManager) -> None:
        """Tasks must be claimed in order of priority (descending) then created_at."""
        t_low = await enqueue_task(db, task_type="low_pri", priority=0)
        t_high = await enqueue_task(db, task_type="high_pri", priority=10)
        t_med = await enqueue_task(db, task_type="med_pri", priority=5)

        # 1. Claim first -> must be high_pri
        c1 = await claim_next_task(db, worker_id="w1")
        assert c1 is not None
        assert c1["id"] == t_high
        assert c1["status"] == TaskStatus.RUNNING.value
        assert c1["started_at"] is not None

        # 2. Claim second -> must be med_pri
        c2 = await claim_next_task(db, worker_id="w1")
        assert c2 is not None
        assert c2["id"] == t_med
        assert c2["status"] == TaskStatus.RUNNING.value

        # 3. Claim third -> must be low_pri
        c3 = await claim_next_task(db, worker_id="w1")
        assert c3 is not None
        assert c3["id"] == t_low
        assert c3["status"] == TaskStatus.RUNNING.value

        # 4. Queue is now empty
        c4 = await claim_next_task(db, worker_id="w1")
        assert c4 is None

    async def test_concurrent_workers_claim_without_race(self, db: DatabaseManager) -> None:
        """When multiple workers compete for a single task, exactly one claims it."""
        task_id = await enqueue_task(db, task_type="single_item")

        # 10 concurrent claim attempts
        results = await asyncio.gather(
            claim_next_task(db, worker_id="w1"),
            claim_next_task(db, worker_id="w2"),
            claim_next_task(db, worker_id="w3"),
            claim_next_task(db, worker_id="w4"),
            claim_next_task(db, worker_id="w5"),
            claim_next_task(db, worker_id="w6"),
            claim_next_task(db, worker_id="w7"),
            claim_next_task(db, worker_id="w8"),
            claim_next_task(db, worker_id="w9"),
            claim_next_task(db, worker_id="w10"),
        )

        successful_claims = [r for r in results if r is not None]
        assert len(successful_claims) == 1
        assert successful_claims[0]["id"] == task_id
        assert successful_claims[0]["status"] == "running"

        # Subsequent claim returns None
        assert await claim_next_task(db) is None


# ===========================================================================
# 2. Worker Execution & Timeout Tests
# ===========================================================================

class TestWorkerExecution:
    """Verify worker task execution, timeouts, and retries."""

    async def test_worker_executes_crm_task_to_completion(
        self, db: DatabaseManager, mock_router: ModelRouter
    ) -> None:
        """Worker successfully processes a deterministic CRM lead creation task."""
        worker = Worker(db=db, router=mock_router, poll_interval=0.05)
        task_id = await enqueue_task(
            db,
            task_type="create_lead",
            payload={"first_name": "Alice", "last_name": "Smith", "company": "SmithCorp"},
        )

        executed = await worker.process_one()
        assert executed is not None
        assert executed["id"] == task_id
        assert executed["status"] == TaskStatus.COMPLETED.value
        assert executed["completed_at"] is not None
        assert worker.tasks_processed == 1
        assert worker.tasks_succeeded == 1

        # Verify lead created in DB
        from src.crm.repositories.lead_repo import LeadRepository
        lead_repo = LeadRepository(db)
        leads = await lead_repo.search("SmithCorp")
        assert len(leads) == 1
        assert leads[0].first_name == "Alice"

    async def test_worker_task_timeout_and_retry(self, db: DatabaseManager) -> None:
        """A hanging task exceeding worker task_timeout is cancelled and retried."""
        class HangingOrchestrator:
            async def aexecute(self, **kwargs: Any) -> Dict[str, Any]:
                await asyncio.sleep(2.0)
                return {"execution_status": "SUCCESS"}

        worker = Worker(
            db=db,
            orchestrator=HangingOrchestrator(),  # type: ignore[arg-type]
            task_timeout=0.1,  # 100ms timeout
            max_retries=2,
        )

        task_id = await enqueue_task(db, task_type="hanging_task")
        claimed = await claim_next_task(db)
        assert claimed is not None

        result = await worker.execute_claimed_task(claimed)
        assert result["id"] == task_id
        # Task must be requeued to PENDING with retry_count=1
        assert result["status"] == TaskStatus.PENDING.value
        assert result["retry_count"] == 1
        assert "timed out" in str(result["result"])
        assert worker.tasks_retried == 1

    async def test_worker_max_retries_exhaustion(self, db: DatabaseManager) -> None:
        """When retries exceed max_retries, task transitions permanently to FAILED."""
        class FailingOrchestrator:
            async def aexecute(self, **kwargs: Any) -> Dict[str, Any]:
                return {"execution_status": "FAILED", "error_message": "Persistent network error"}

        worker = Worker(
            db=db,
            orchestrator=FailingOrchestrator(),  # type: ignore[arg-type]
            max_retries=2,
        )

        task_id = await enqueue_task(db, task_type="failing_task")

        # Attempt 1: retry_count becomes 1, status PENDING
        res1 = await worker.process_one()
        assert res1 is not None
        assert res1["status"] == TaskStatus.PENDING.value
        assert res1["retry_count"] == 1

        # Attempt 2: retry_count becomes 2, status PENDING
        res2 = await worker.process_one()
        assert res2 is not None
        assert res2["status"] == TaskStatus.PENDING.value
        assert res2["retry_count"] == 2

        # Attempt 3: retries exhausted (2 >= 2) -> FAILED
        res3 = await worker.process_one()
        assert res3 is not None
        assert res3["status"] == TaskStatus.FAILED.value
        assert res3["completed_at"] is not None
        assert "Max retries (2) exceeded" in str(res3["result"])
        assert worker.tasks_failed == 1


# ===========================================================================
# 3. Crash Recovery & Stale Tasks Tests
# ===========================================================================

class TestCrashRecovery:
    """Verify startup recovery of abandoned RUNNING tasks."""

    async def test_startup_recovers_stale_running_task(self, db: DatabaseManager) -> None:
        """Abandoned RUNNING tasks exceeding stale_threshold are requeued to PENDING."""
        task_id = await enqueue_task(db, task_type="abandoned_job")
        # Manually mark as RUNNING with an old timestamp (10 minutes ago)
        old_time = datetime.now(timezone.utc) - timedelta(minutes=10)
        await update_task_status(db, task_id, TaskStatus.RUNNING)
        # Update started_at to old_time
        from sqlalchemy import update
        from src.core.task import tasks_table
        async with db.connection() as conn:
            await conn.execute(
                update(tasks_table).where(tasks_table.c.id == task_id).values(started_at=old_time)
            )
            await conn.commit()

        # Run recovery with stale threshold = 300s (5 minutes)
        recovered = await recover_stale_tasks(db, stale_threshold_seconds=300.0, max_retries=3)
        assert len(recovered) == 1
        assert recovered[0]["id"] == task_id
        assert recovered[0]["status"] == TaskStatus.PENDING.value
        assert recovered[0]["retry_count"] == 1

    async def test_startup_recovery_fails_task_with_exhausted_retries(self, db: DatabaseManager) -> None:
        """Abandoned RUNNING task that already hit max_retries is marked FAILED."""
        task_id = await enqueue_task(db, task_type="exhausted_abandoned")
        old_time = datetime.now(timezone.utc) - timedelta(minutes=10)
        await update_task_status(db, task_id, TaskStatus.RUNNING, retry_count=3)
        from sqlalchemy import update
        from src.core.task import tasks_table
        async with db.connection() as conn:
            await conn.execute(
                update(tasks_table).where(tasks_table.c.id == task_id).values(started_at=old_time)
            )
            await conn.commit()

        recovered = await recover_stale_tasks(db, stale_threshold_seconds=60.0, max_retries=3)
        assert len(recovered) == 1
        assert recovered[0]["status"] == TaskStatus.FAILED.value
        assert "exceeded max retries" in str(recovered[0]["result"]).lower()


# ===========================================================================
# 4. Background Polling Loop & Graceful Shutdown Tests
# ===========================================================================

class TestWorkerLoop:
    """Verify background asyncio task lifecycle and graceful shutdown."""

    async def test_worker_background_loop_and_stop(
        self, db: DatabaseManager, mock_router: ModelRouter
    ) -> None:
        """Worker background loop processes tasks and stops gracefully without loss."""
        worker = Worker(
            db=db,
            router=mock_router,
            poll_interval=0.05,
        )

        # Enqueue 2 tasks
        t1 = await enqueue_task(
            db,
            task_type="create_account",
            payload={"name": "Acme Industrial", "tier": "gold"},
        )
        t2 = await enqueue_task(
            db,
            task_type="create_contact",
            payload={"first_name": "Charlie", "last_name": "Brown", "email": "charlie@acme.com"},
        )

        # Start worker in background
        loop_task = await worker.start()
        assert worker.is_running is True

        # Wait until both tasks complete
        for _ in range(50):
            task1 = await get_task(db, t1)
            task2 = await get_task(db, t2)
            if task1 and task1["status"] == "completed" and task2 and task2["status"] == "completed":
                break
            await asyncio.sleep(0.05)

        task1 = await get_task(db, t1)
        task2 = await get_task(db, t2)
        assert task1 is not None and task1["status"] == "completed"
        assert task2 is not None and task2["status"] == "completed"
        assert worker.tasks_succeeded == 2

        # Graceful stop
        await worker.stop(wait=True)
        assert worker.is_running is False
        assert loop_task.done()

    async def test_worker_recovers_stale_on_loop_startup(
        self, db: DatabaseManager, mock_router: ModelRouter
    ) -> None:
        """Starting the worker automatically cleans up and executes previously stranded tasks."""
        # Insert stranded task
        task_id = await enqueue_task(
            db,
            task_type="create_lead",
            payload={"first_name": "Dave", "last_name": "Miller", "company": "MillerTech"},
        )
        old_time = datetime.now(timezone.utc) - timedelta(minutes=15)
        await update_task_status(db, task_id, TaskStatus.RUNNING)
        from sqlalchemy import update
        from src.core.task import tasks_table
        async with db.connection() as conn:
            await conn.execute(
                update(tasks_table).where(tasks_table.c.id == task_id).values(started_at=old_time)
            )
            await conn.commit()

        # Instantiate worker with stale threshold 10s
        worker = Worker(
            db=db,
            router=mock_router,
            poll_interval=0.05,
            stale_threshold=10.0,
        )

        # Start worker: startup recovery will turn it into PENDING, then polling loop will process it
        await worker.start()

        for _ in range(50):
            t = await get_task(db, task_id)
            if t and t["status"] == "completed":
                break
            await asyncio.sleep(0.05)

        t = await get_task(db, task_id)
        assert t is not None
        assert t["status"] == "completed"

        await worker.stop(wait=True)
