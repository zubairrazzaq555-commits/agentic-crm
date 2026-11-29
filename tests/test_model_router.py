"""Unit tests for Milestone 5.9: Dynamic Model Router.

Covers:
- Deterministic routing safety (only DETERMINISTIC complexity routes to python tools)
- AI task routing preservation even when callable provided
- Hard eligibility filters:
  - Execution mode isolation (LOCAL, CLOUD, HYBRID)
  - Paid API blocking ($0 cost ceiling)
  - Circuit breaker health filtering
  - Required capabilities filtering
  - Structured output support filtering
  - Hardware RAM budget filtering
- Candidate scoring (locality preference, tier match, resident model bonus)
- Fallback handler selection and execution
- Concurrency and active inference leases:
  - Same-model concurrent inference sharing lease
  - Eviction prevention during active lease
  - Inter-model switching waiting for leases to reach zero
  - Immediate (keep_alive: 0) vs persistent keep-alive semantics
- Provider execution failure and circuit breaker tracking
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict, Optional
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.config import ExecutionMode, HardwareProfile, Settings
from src.providers.base import (
    BaseProvider,
    ModelDescriptor,
    ModelTier,
    ProviderResult,
    TaskComplexity,
)
from src.providers.exceptions import ProviderError
from src.providers.lifecycle import (
    ModelLifecycleError,
    ModelLifecycleManager,
    ModelLoadState,
)
from src.providers.manager import ProviderManager
from src.providers.mock_provider import MockProvider
from src.providers.router import (
    CandidateModel,
    ModelRouter,
    NoEligibleProviderError,
    RouteDecision,
    RouteExecutionError,
    RouteRequest,
    RouteTargetType,
)


# ==============================================================================
# Helpers & Fixtures
# ==============================================================================


def _create_descriptor(
    model_id: str,
    tier: ModelTier = ModelTier.SLM_SMALL,
    is_local: bool = True,
    ram_mb: int = 1500,
    cost: float = 0.0,
    supports_structured: bool = True,
    capabilities: tuple[str, ...] = ("text",),
    complexities: tuple[TaskComplexity, ...] = tuple(TaskComplexity),
) -> ModelDescriptor:
    return ModelDescriptor(
        model_id=model_id,
        tier=tier,
        is_local=is_local,
        context_window=4096,
        supports_structured_output=supports_structured,
        ram_required_mb=ram_mb,
        cost_per_1k_tokens=cost,
        supported_complexities=complexities,
        metadata={"capabilities": capabilities},
    )


def _setup_router(
    mode: ExecutionMode = ExecutionMode.HYBRID,
    providers: Optional[list[BaseProvider]] = None,
    lifecycle_manager: Optional[ModelLifecycleManager] = None,
    allow_paid: bool = False,
    allow_cloud_fallback: bool = True,
) -> ModelRouter:
    settings = Settings(
        execution_mode=mode,
        allow_cloud_fallback=allow_cloud_fallback,
    )
    pm = ProviderManager(allow_paid=allow_paid)
    if providers:
        for p in providers:
            pm.register(p)
    return ModelRouter(
        provider_manager=pm,
        lifecycle_manager=lifecycle_manager,
        settings=settings,
    )


# ==============================================================================
# 1. Deterministic Execution & Safety Tests
# ==============================================================================


class TestDeterministicRouting:
    """Test deterministic Python tool prioritization and safety."""

    def test_deterministic_task_routes_to_tool(self) -> None:
        def my_tool(text: str) -> str:
            return f"Processed: {text}"

        router = _setup_router()
        req = RouteRequest(
            task_type="hash_computation",
            complexity=TaskComplexity.DETERMINISTIC,
            deterministic_tool=my_tool,
        )
        decision = router.select_route(req)
        assert decision.target_type == RouteTargetType.DETERMINISTIC
        assert decision.deterministic_callable is my_tool

    def test_non_deterministic_task_does_not_route_to_tool(self) -> None:
        """A non-deterministic task with a tool provided must NOT be routed as deterministic."""
        def fallback_callable(text: str) -> str:
            return "fallback"

        local_p = MockProvider(
            name="local_mock",
            model_name="llama3.2:1b",
            descriptor=_create_descriptor("llama3.2:1b", tier=ModelTier.SLM_SMALL, is_local=True),
        )
        router = _setup_router(providers=[local_p])
        req = RouteRequest(
            task_type="lead_scoring",
            complexity=TaskComplexity.CLASSIFICATION,  # AI Task!
            deterministic_tool=fallback_callable,
        )
        decision = router.select_route(req)
        assert decision.target_type == RouteTargetType.LOCAL_MODEL
        assert decision.model_id == "llama3.2:1b"

    @pytest.mark.asyncio
    async def test_execute_deterministic_decision_sync_and_async(self) -> None:
        def sync_tool(text: str, **kwargs: Any) -> str:
            return f"Sync: {text}"

        async def async_tool(text: str, **kwargs: Any) -> str:
            return f"Async: {text}"

        router = _setup_router()

        # Test sync
        decision_sync = RouteDecision(
            target_type=RouteTargetType.DETERMINISTIC,
            deterministic_callable=sync_tool,
        )
        res_sync = await router.execute_decision(decision_sync, "hello")
        assert res_sync.text == "Sync: hello"
        assert res_sync.provider_name == "deterministic"

        # Test async
        decision_async = RouteDecision(
            target_type=RouteTargetType.DETERMINISTIC,
            deterministic_callable=async_tool,
        )
        res_async = await router.execute_decision(decision_async, "world")
        assert res_async.text == "Async: world"
        assert res_async.provider_name == "deterministic"


# ==============================================================================
# 2. Hard Eligibility Filtering Tests
# ==============================================================================


class TestHardEligibilityFiltering:
    """Test boolean filtering gates."""

    def test_local_mode_excludes_cloud_providers(self) -> None:
        cloud_p = MockProvider(
            name="openrouter",
            model_name="gpt-4o",
            descriptor=_create_descriptor("gpt-4o", tier=ModelTier.LLM_LARGE, is_local=False),
        )
        router = _setup_router(mode=ExecutionMode.LOCAL, providers=[cloud_p])
        req = RouteRequest(task_type="summarize", complexity=TaskComplexity.CLASSIFICATION)

        with pytest.raises(NoEligibleProviderError):
            router.select_route(req)

    def test_cloud_mode_excludes_local_providers(self) -> None:
        local_p = MockProvider(
            name="ollama",
            model_name="llama3.2:1b",
            descriptor=_create_descriptor("llama3.2:1b", tier=ModelTier.SLM_SMALL, is_local=True),
        )
        router = _setup_router(mode=ExecutionMode.CLOUD, providers=[local_p])
        req = RouteRequest(task_type="summarize", complexity=TaskComplexity.CLASSIFICATION)

        with pytest.raises(NoEligibleProviderError):
            router.select_route(req)

    def test_paid_provider_blocked_when_paid_disallowed(self) -> None:
        paid_p = MockProvider(
            name="paid_cloud",
            model_name="claude-3-5-sonnet",
            is_paid=True,
            descriptor=_create_descriptor("claude-3-5-sonnet", is_local=False, cost=0.015),
        )
        settings = Settings(execution_mode=ExecutionMode.CLOUD, allow_paid_apis=False)
        pm = ProviderManager(allow_paid=True)
        pm.register(paid_p)
        router = ModelRouter(provider_manager=pm, settings=settings)
        req = RouteRequest(task_type="complex_analysis", complexity=TaskComplexity.REASONING)

        with pytest.raises(NoEligibleProviderError):
            router.select_route(req)

    def test_circuit_breaker_open_excludes_provider(self) -> None:
        local_p = MockProvider(
            name="ollama",
            model_name="llama3.2:1b",
            descriptor=_create_descriptor("llama3.2:1b", tier=ModelTier.SLM_SMALL, is_local=True),
        )
        router = _setup_router(mode=ExecutionMode.LOCAL, providers=[local_p])
        # Force circuit breaker open
        cb = router.provider_manager.get_circuit_breaker("ollama")
        for _ in range(5):
            cb.record_failure()
        assert not cb.is_available

        req = RouteRequest(task_type="simple_query", complexity=TaskComplexity.CLASSIFICATION)
        with pytest.raises(NoEligibleProviderError):
            router.select_route(req)

    def test_structured_output_filter(self) -> None:
        p_no_struct = MockProvider(
            name="p1",
            model_name="m1",
            descriptor=_create_descriptor("m1", supports_structured=False),
        )
        router = _setup_router(mode=ExecutionMode.LOCAL, providers=[p_no_struct])
        req = RouteRequest(
            task_type="json_extraction",
            complexity=TaskComplexity.EXTRACTION,
            requires_structured_output=True,
        )
        with pytest.raises(NoEligibleProviderError):
            router.select_route(req)

    def test_ram_budget_filtering_excludes_oversized_model(self) -> None:
        lifecycle = ModelLifecycleManager(profile=HardwareProfile.PROFILE_8GB, max_ram_mb=2200)
        p_huge = MockProvider(
            name="huge_model",
            model_name="llama-70b",
            descriptor=_create_descriptor("llama-70b", ram_mb=40000, is_local=True),
        )
        router = _setup_router(
            mode=ExecutionMode.LOCAL,
            providers=[p_huge],
            lifecycle_manager=lifecycle,
        )
        req = RouteRequest(task_type="reasoning", complexity=TaskComplexity.REASONING)
        with pytest.raises(NoEligibleProviderError):
            router.select_route(req)


# ==============================================================================
# 3. Candidate Scoring Tests
# ==============================================================================


class TestCandidateScoring:
    """Test soft scoring rankings."""

    def test_hybrid_mode_prefers_local_model_over_cloud(self) -> None:
        local_p = MockProvider(
            name="local_provider",
            model_name="llama3.2:1b",
            descriptor=_create_descriptor("llama3.2:1b", tier=ModelTier.SLM_SMALL, is_local=True),
        )
        cloud_p = MockProvider(
            name="cloud_provider",
            model_name="free-cloud-model",
            descriptor=_create_descriptor("free-cloud-model", tier=ModelTier.SLM_SMALL, is_local=False),
        )
        router = _setup_router(
            mode=ExecutionMode.HYBRID,
            providers=[local_p, cloud_p],
        )
        req = RouteRequest(task_type="simple_task", complexity=TaskComplexity.CLASSIFICATION)
        decision = router.select_route(req)

        assert decision.target_type == RouteTargetType.LOCAL_MODEL
        assert decision.provider_name == "local_provider"

    def test_tier_matching_prefers_requested_tier(self) -> None:
        small_p = MockProvider(
            name="small",
            model_name="small_model",
            descriptor=_create_descriptor("small_model", tier=ModelTier.SLM_SMALL, is_local=True),
        )
        medium_p = MockProvider(
            name="medium",
            model_name="medium_model",
            descriptor=_create_descriptor("medium_model", tier=ModelTier.SLM_MEDIUM, is_local=True),
        )
        router = _setup_router(
            mode=ExecutionMode.LOCAL,
            providers=[small_p, medium_p],
        )
        req = RouteRequest(
            task_type="reasoning_task",
            complexity=TaskComplexity.REASONING,  # Maps to SLM_MEDIUM
        )
        decision = router.select_route(req)
        assert decision.model_id == "medium_model"
        assert decision.tier == ModelTier.SLM_MEDIUM

    def test_resident_model_bonus_prefers_already_loaded_model(self) -> None:
        lifecycle = ModelLifecycleManager(profile=HardwareProfile.PROFILE_8GB, max_ram_mb=2200)
        desc_a = _create_descriptor("model_a", tier=ModelTier.SLM_SMALL, is_local=True)
        desc_b = _create_descriptor("model_b", tier=ModelTier.SLM_SMALL, is_local=True)

        p_a = MockProvider(name="pa", model_name="model_a", descriptor=desc_a)
        p_b = MockProvider(name="pb", model_name="model_b", descriptor=desc_b)

        router = _setup_router(
            mode=ExecutionMode.LOCAL,
            providers=[p_a, p_b],
            lifecycle_manager=lifecycle,
        )

        # Pre-set model_b as active
        lifecycle._active_model = "model_b"

        req = RouteRequest(task_type="task", complexity=TaskComplexity.CLASSIFICATION)
        decision = router.select_route(req)
        assert decision.model_id == "model_b"


# ==============================================================================
# 4. Fallback Handler Tests
# ==============================================================================


class TestFallbackHandling:
    """Test fallback handlers when providers are missing or fail."""

    def test_no_provider_routes_to_fallback_if_provided(self) -> None:
        def my_fallback(prompt: str) -> str:
            return "Fallback result"

        router = _setup_router(mode=ExecutionMode.LOCAL, providers=[])
        req = RouteRequest(
            task_type="any_task",
            complexity=TaskComplexity.CLASSIFICATION,
            fallback_handler=my_fallback,
        )
        decision = router.select_route(req)
        assert decision.target_type == RouteTargetType.FALLBACK
        assert decision.deterministic_callable is my_fallback

    @pytest.mark.asyncio
    async def test_provider_execution_failure_triggers_fallback(self) -> None:
        def my_fallback(prompt: str, **kwargs: Any) -> str:
            return "Handled by fallback"

        failing_p = MockProvider(
            name="fail_prov",
            model_name="failing_model",
            simulate_failure=True,
            descriptor=_create_descriptor("failing_model", is_local=True),
        )
        router = _setup_router(mode=ExecutionMode.LOCAL, providers=[failing_p])
        req = RouteRequest(
            task_type="task",
            complexity=TaskComplexity.CLASSIFICATION,
            fallback_handler=my_fallback,
        )

        result = await router.route_and_execute(req, "test prompt")
        assert result.text == "Handled by fallback"
        assert result.provider_name == "fallback"
        assert result.metadata.get("fallback") is True


# ==============================================================================
# 5. Concurrency & Inference Leases Tests
# ==============================================================================


class TestConcurrencyAndInferenceLeases:
    """Test active inference leases, multi-task sharing, and safe single-residency."""

    @pytest.mark.asyncio
    async def test_same_model_concurrent_inference_shares_lease(self) -> None:
        """Two concurrent tasks using the same model increment and hold active leases."""
        lifecycle = ModelLifecycleManager(profile=HardwareProfile.PROFILE_8GB, max_ram_mb=2200)
        desc = _create_descriptor("shared_model", is_local=True)
        provider = MockProvider(name="mock", model_name="shared_model", descriptor=desc)
        router = _setup_router(
            mode=ExecutionMode.LOCAL,
            providers=[provider],
            lifecycle_manager=lifecycle,
        )

        started_event = asyncio.Event()
        release_event = asyncio.Event()
        lease_counts: list[int] = []

        async def worker(task_id: int) -> ProviderResult:
            req = RouteRequest(task_type="work", complexity=TaskComplexity.CLASSIFICATION)
            decision = router.select_route(req)

            # We intercept execution to check leases while inside the lease context
            async with lifecycle.inference_lease(
                model_name=decision.model_id,
                descriptor=decision.descriptor,
                provider=provider,
            ):
                lease_counts.append(lifecycle.get_active_leases(decision.model_id))
                if len(lease_counts) == 2:
                    started_event.set()
                await release_event.wait()
                return await provider.generate(f"worker_{task_id}", model=decision.model_id)

        t1 = asyncio.create_task(worker(1))
        t2 = asyncio.create_task(worker(2))

        await started_event.wait()
        # Both tasks are running concurrently inside their leases
        assert lifecycle.get_active_leases("shared_model") == 2

        # Verify that attempting to release or evict while lease is active raises error
        with pytest.raises(ModelLifecycleError):
            await lifecycle.release_model("shared_model")

        with pytest.raises(ModelLifecycleError):
            await lifecycle.evict_all()

        # Allow workers to finish
        release_event.set()
        res1, res2 = await asyncio.gather(t1, t2)
        assert res1.text == "MOCK_RESPONSE: worker_1"
        assert res2.text == "MOCK_RESPONSE: worker_2"

        # Leases returned to zero
        assert lifecycle.get_active_leases("shared_model") == 0

    @pytest.mark.asyncio
    async def test_model_switching_waits_for_active_lease_to_complete(self) -> None:
        """A request for Model B must wait until Model A's active inference lease drops to 0."""
        lifecycle = ModelLifecycleManager(profile=HardwareProfile.PROFILE_8GB, max_ram_mb=2200)
        desc_a = _create_descriptor("model_a", is_local=True)
        desc_b = _create_descriptor("model_b", is_local=True)

        provider_a = MockProvider(name="pa", model_name="model_a", descriptor=desc_a)
        provider_b = MockProvider(name="pb", model_name="model_b", descriptor=desc_b)

        router = _setup_router(
            mode=ExecutionMode.LOCAL,
            providers=[provider_a, provider_b],
            lifecycle_manager=lifecycle,
        )

        task_a_holding = asyncio.Event()
        task_a_can_finish = asyncio.Event()
        task_b_finished = asyncio.Event()

        order_log: list[str] = []

        async def worker_a() -> None:
            async with lifecycle.inference_lease("model_a", descriptor=desc_a, provider=provider_a):
                order_log.append("a_entered_lease")
                task_a_holding.set()
                await task_a_can_finish.wait()
                order_log.append("a_exiting_lease")

        async def worker_b() -> None:
            await task_a_holding.wait()
            order_log.append("b_requesting_lease")
            # This should block until worker_a exits lease
            async with lifecycle.inference_lease("model_b", descriptor=desc_b, provider=provider_b):
                order_log.append("b_entered_lease")
                assert lifecycle.get_active_model() == "model_b"
                task_b_finished.set()

        t_a = asyncio.create_task(worker_a())
        t_b = asyncio.create_task(worker_b())

        await task_a_holding.wait()
        await asyncio.sleep(0.05)  # Allow worker_b to request lease and block

        assert order_log == ["a_entered_lease", "b_requesting_lease"]
        assert lifecycle.get_active_leases("model_a") == 1
        assert lifecycle.get_active_leases("model_b") == 0

        # Now release task_a
        task_a_can_finish.set()
        await task_b_finished.wait()
        await asyncio.gather(t_a, t_b)

        assert order_log == [
            "a_entered_lease",
            "b_requesting_lease",
            "a_exiting_lease",
            "b_entered_lease",
        ]
        assert lifecycle.get_active_leases("model_b") == 0

    @pytest.mark.asyncio
    async def test_immediate_unload_when_keep_alive_is_zero(self) -> None:
        """When default_keep_alive is '0', releasing the last lease unloads the model immediately."""
        provider = MagicMock()
        provider.unload_model = AsyncMock(return_value=True)
        provider.load_model = AsyncMock(return_value=True)

        lifecycle = ModelLifecycleManager(
            profile=HardwareProfile.PROFILE_8GB,
            max_ram_mb=2200,
            default_keep_alive="0",
        )
        desc = _create_descriptor("ephemeral_model", is_local=True)

        async with lifecycle.inference_lease("ephemeral_model", descriptor=desc, provider=provider):
            assert lifecycle.get_state("ephemeral_model") == ModelLoadState.LOADED
            assert lifecycle.get_active_leases("ephemeral_model") == 1

        # After exiting lease block with keep_alive: 0, model is unloaded
        assert lifecycle.get_state("ephemeral_model") == ModelLoadState.UNLOADED
        assert lifecycle.get_active_leases("ephemeral_model") == 0
        provider.unload_model.assert_awaited_once_with("ephemeral_model")

    @pytest.mark.asyncio
    async def test_persistent_keep_alive_leaves_model_loaded(self) -> None:
        """When default_keep_alive is '5m', releasing the lease leaves model in LOADED state."""
        provider = MagicMock()
        provider.unload_model = AsyncMock(return_value=True)
        provider.load_model = AsyncMock(return_value=True)

        lifecycle = ModelLifecycleManager(
            profile=HardwareProfile.PROFILE_8GB,
            max_ram_mb=2200,
            default_keep_alive="5m",
        )
        desc = _create_descriptor("persistent_model", is_local=True)

        async with lifecycle.inference_lease("persistent_model", descriptor=desc, provider=provider):
            assert lifecycle.get_state("persistent_model") == ModelLoadState.LOADED

        # After lease exits, model remains LOADED in cache
        assert lifecycle.get_state("persistent_model") == ModelLoadState.LOADED
        assert lifecycle.get_active_leases("persistent_model") == 0
        provider.unload_model.assert_not_called()
