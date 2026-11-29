"""Dynamic hardware-aware model router.

Routes tasks to deterministic Python tools, local SLMs, or cloud LLMs
based on task complexity, required capabilities, execution mode,
hardware profile, and model lifecycle state.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Tuple

from src.config import ExecutionMode, Settings, get_settings
from src.providers.base import (
    BaseProvider,
    ModelDescriptor,
    ModelTier,
    ProviderResult,
    TaskComplexity,
)
from src.providers.exceptions import ProviderError
from src.providers.health import HealthStatus
from src.providers.lifecycle import ModelLifecycleManager
from src.providers.manager import ProviderManager

logger = logging.getLogger("agentic_crm.providers.router")


class RouteTargetType(str, Enum):
    """Categorical classification of the selected route target."""

    DETERMINISTIC = "deterministic"
    LOCAL_MODEL = "local_model"
    CLOUD_MODEL = "cloud_model"
    FALLBACK = "fallback"


class NoEligibleProviderError(ProviderError):
    """Raised when no provider satisfies hard eligibility requirements."""


class RouteExecutionError(ProviderError):
    """Raised when the selected route fails during execution."""


@dataclass
class CandidateModel:
    """An eligible candidate model for routing consideration."""

    provider_name: str
    model_id: str
    descriptor: ModelDescriptor
    is_local: bool
    cost_per_1k_tokens: float = 0.0


@dataclass
class RouteRequest:
    """Input specification for routing a task."""

    task_type: str
    complexity: TaskComplexity = TaskComplexity.CLASSIFICATION
    description: str = ""
    required_capabilities: Tuple[str, ...] = ()
    preferred_tier: Optional[ModelTier] = None
    estimated_tokens: int = 500
    requires_structured_output: bool = False
    deterministic_tool: Optional[Callable[..., Any]] = None
    fallback_handler: Optional[Callable[..., Any]] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class RouteDecision:
    """Selected routing strategy and candidate target."""

    target_type: RouteTargetType
    provider_name: Optional[str] = None
    model_id: Optional[str] = None
    tier: Optional[ModelTier] = None
    is_local: bool = True
    cost_per_1k_tokens: float = 0.0
    rationale: str = ""
    deterministic_callable: Optional[Callable[..., Any]] = None
    descriptor: Optional[ModelDescriptor] = None
    candidate: Optional[CandidateModel] = None


@dataclass
class TaskRequirements:
    """Synthesized hard requirements derived from a RouteRequest."""

    complexity: TaskComplexity
    required_capabilities: Tuple[str, ...]
    preferred_tier: ModelTier
    requires_structured_output: bool
    estimated_tokens: int
    allow_cloud: bool
    allow_local: bool
    allow_paid: bool
    deterministic_tool: Optional[Callable[..., Any]] = None
    fallback_handler: Optional[Callable[..., Any]] = None


def _tier_rank(tier: Optional[ModelTier]) -> int:
    """Map ModelTier to an ordinal ranking for distance calculations."""
    if tier == ModelTier.SLM_SMALL:
        return 1
    if tier == ModelTier.SLM_MEDIUM:
        return 2
    if tier == ModelTier.LLM_LARGE:
        return 3
    return 1


class ModelRouter:
    """Dynamic, hardware-aware router for LLM, SLM, and deterministic tools.

    Enforces:
        1. Deterministic Python tools for deterministic complexity.
        2. Strict execution mode rules (LOCAL = no cloud, CLOUD = no local, HYBRID = prefer local).
        3. Hard budget ceilings and single-model residency via ModelLifecycleManager.
        4. Atomic inference leases during execution to prevent premature eviction.
        5. Zero-cost ceiling enforcement ($0 paid API ceiling).
    """

    def __init__(
        self,
        provider_manager: ProviderManager,
        lifecycle_manager: Optional[ModelLifecycleManager] = None,
        settings: Optional[Settings] = None,
    ) -> None:
        """Initialize the ModelRouter.

        Args:
            provider_manager: Registry and health tracker for model providers.
            lifecycle_manager: Optional RAM-aware model lifecycle manager.
            settings: Application configuration settings (defaults to get_settings()).
        """
        self._provider_manager = provider_manager
        self._lifecycle_manager = lifecycle_manager
        self._settings = settings or get_settings()

    @property
    def provider_manager(self) -> ProviderManager:
        """Underlying provider manager."""
        return self._provider_manager

    @property
    def lifecycle_manager(self) -> Optional[ModelLifecycleManager]:
        """Underlying model lifecycle manager."""
        return self._lifecycle_manager

    def analyze_task(self, request: RouteRequest) -> TaskRequirements:
        """Derive minimum model tier, execution mode boundaries, and capabilities."""
        if request.preferred_tier is not None:
            tier = request.preferred_tier
        else:
            if request.complexity in (
                TaskComplexity.DETERMINISTIC,
                TaskComplexity.EXTRACTION,
                TaskComplexity.CLASSIFICATION,
            ):
                tier = ModelTier.SLM_SMALL
            elif request.complexity == TaskComplexity.REASONING:
                tier = ModelTier.SLM_MEDIUM
            else:  # PLANNING
                tier = ModelTier.LLM_LARGE

        mode = getattr(self._settings, "execution_mode", ExecutionMode.LOCAL)
        allow_cloud_fallback = getattr(self._settings, "allow_cloud_fallback", False)
        allow_paid = getattr(self._settings, "allow_paid_apis", False) and self._provider_manager.allow_paid
        if mode == ExecutionMode.LOCAL:
            allow_local = True
            allow_cloud = False
            allow_paid = False
        elif mode == ExecutionMode.CLOUD:
            allow_local = False
            allow_cloud = True
        else:  # HYBRID
            allow_local = True
            allow_cloud = allow_cloud_fallback

        return TaskRequirements(
            complexity=request.complexity,
            required_capabilities=request.required_capabilities,
            preferred_tier=tier,
            requires_structured_output=request.requires_structured_output,
            estimated_tokens=request.estimated_tokens,
            allow_cloud=allow_cloud,
            allow_local=allow_local,
            allow_paid=allow_paid,
            deterministic_tool=request.deterministic_tool,
            fallback_handler=request.fallback_handler,
        )

    def _filter_candidates(self, requirements: TaskRequirements) -> List[CandidateModel]:
        """Apply hard boolean filters to eliminate ineligible candidates."""
        candidates: List[CandidateModel] = []
        for name in self._provider_manager.list_providers():
            provider = self._provider_manager.get_provider(name)
            if provider is None:
                continue

            # Circuit breaker health check
            cb = self._provider_manager.get_circuit_breaker(name)
            if not cb.is_available:
                logger.debug("Provider '%s' excluded: circuit breaker open.", name)
                continue

            # Paid API restriction check
            if provider.is_paid and not requirements.allow_paid:
                logger.debug("Provider '%s' excluded: paid APIs disabled.", name)
                continue

            descriptor = getattr(provider, "descriptor", None)
            if descriptor is None:
                continue

            # Locality vs execution mode check
            if descriptor.is_local and not requirements.allow_local:
                logger.debug("Provider '%s' excluded: local execution disabled by mode.", name)
                continue
            if not descriptor.is_local and not requirements.allow_cloud:
                logger.debug("Provider '%s' excluded: cloud execution disabled by mode.", name)
                continue

            # Structured output capability check
            if requirements.requires_structured_output and not descriptor.supports_structured_output:
                logger.debug("Provider '%s' excluded: lacks structured output support.", name)
                continue

            # Task complexity support check
            if descriptor.supported_complexities and requirements.complexity not in descriptor.supported_complexities:
                logger.debug(
                    "Provider '%s' excluded: complexity '%s' not in supported complexities %s.",
                    name,
                    requirements.complexity,
                    descriptor.supported_complexities,
                )
                continue

            # Required capabilities check
            missing_caps = [
                cap
                for cap in requirements.required_capabilities
                if cap not in descriptor.metadata.get("capabilities", ())
                and cap != "structured_output"
            ]
            if missing_caps:
                logger.debug("Provider '%s' excluded: missing capabilities %s.", name, missing_caps)
                continue

            # RAM budget ceiling check for local models
            if descriptor.is_local and self._lifecycle_manager is not None:
                if not self._lifecycle_manager.can_fit_model(descriptor):
                    logger.debug(
                        "Provider '%s' excluded: RAM requirement (%s MB) exceeds budget (%s MB).",
                        name,
                        descriptor.ram_required_mb,
                        self._lifecycle_manager.budget_mb,
                    )
                    continue

            candidates.append(
                CandidateModel(
                    provider_name=name,
                    model_id=descriptor.model_id or getattr(provider, "model_name", name),
                    descriptor=descriptor,
                    is_local=descriptor.is_local,
                    cost_per_1k_tokens=descriptor.cost_per_1k_tokens,
                )
            )

        return candidates

    def _score_candidate(self, candidate: CandidateModel, requirements: TaskRequirements) -> float:
        """Calculate soft optimization score for an eligible candidate."""
        score = 100.0

        # Locality preference (+50 for local)
        if candidate.is_local:
            score += 50.0

        # Tier proximity scoring
        cand_rank = _tier_rank(candidate.descriptor.tier)
        req_rank = _tier_rank(requirements.preferred_tier)
        if cand_rank == req_rank:
            score += 30.0
        elif cand_rank > req_rank:
            score += 15.0 - (cand_rank - req_rank) * 5.0
        else:
            score -= 25.0 * (req_rank - cand_rank)

        # Complexity capability match
        if requirements.complexity in candidate.descriptor.supported_complexities:
            score += 20.0

        # Resident model bonus (zero load latency)
        if candidate.is_local and self._lifecycle_manager is not None:
            if self._lifecycle_manager.get_active_model() == candidate.model_id:
                score += 15.0

        # Cost penalty
        score -= candidate.cost_per_1k_tokens * 1000.0

        # Health penalty for degraded provider
        health = self._provider_manager.get_health(candidate.provider_name)
        if health == HealthStatus.UNHEALTHY:
            score -= 30.0

        return score

    def select_route(self, request: RouteRequest) -> RouteDecision:
        """Evaluate task request and determine the optimal routing decision."""
        # 1. Deterministic shortcut: only when task complexity is explicitly DETERMINISTIC
        if request.complexity == TaskComplexity.DETERMINISTIC and request.deterministic_tool is not None:
            return RouteDecision(
                target_type=RouteTargetType.DETERMINISTIC,
                rationale="Deterministic execution tool selected for deterministic task.",
                deterministic_callable=request.deterministic_tool,
            )

        # 2. Analyze requirements
        requirements = self.analyze_task(request)

        # 3. Hard filtering
        candidates = self._filter_candidates(requirements)

        # 4. Handle no eligible candidates
        if not candidates:
            if request.fallback_handler is not None:
                return RouteDecision(
                    target_type=RouteTargetType.FALLBACK,
                    rationale="Fallback handler selected because no eligible model providers are available.",
                    deterministic_callable=request.fallback_handler,
                )
            raise NoEligibleProviderError(
                f"No eligible providers available for task '{request.task_type}' "
                f"(complexity={request.complexity.value}, structured={request.requires_structured_output})."
            )

        # 5. Score eligible candidates
        scored = [(self._score_candidate(c, requirements), c) for c in candidates]
        scored.sort(key=lambda x: x[0], reverse=True)
        best_score, best = scored[0]

        target_type = RouteTargetType.LOCAL_MODEL if best.is_local else RouteTargetType.CLOUD_MODEL
        rationale = (
            f"Selected {best.provider_name}::{best.model_id} (score={best_score:.1f}, "
            f"tier={best.descriptor.tier.value}, local={best.is_local})."
        )

        return RouteDecision(
            target_type=target_type,
            provider_name=best.provider_name,
            model_id=best.model_id,
            tier=best.descriptor.tier,
            is_local=best.is_local,
            cost_per_1k_tokens=best.cost_per_1k_tokens,
            rationale=rationale,
            descriptor=best.descriptor,
            candidate=best,
        )

    async def execute_decision(
        self,
        decision: RouteDecision,
        prompt: str,
        fallback_handler: Optional[Callable[..., Any]] = None,
        **kwargs: Any,
    ) -> ProviderResult:
        """Execute a selected RouteDecision safely.

        Guarantees:
            - Inference lease acquisition and release for local models.
            - Provider circuit breaker updates on success and failure.
            - Fallback invocation if provider execution encounters an error.
        """
        # A. Deterministic or pre-selected fallback callable execution
        if decision.target_type in (RouteTargetType.DETERMINISTIC, RouteTargetType.FALLBACK):
            handler = decision.deterministic_callable or fallback_handler
            if handler is None:
                raise RouteExecutionError("Deterministic/fallback route chosen but no callable handler provided.")
            try:
                if asyncio.iscoroutinefunction(handler):
                    output = await handler(prompt, **kwargs)
                else:
                    output = handler(prompt, **kwargs)
                return ProviderResult(
                    text=str(output),
                    provider_name="deterministic" if decision.target_type == RouteTargetType.DETERMINISTIC else "fallback",
                    model="python_tool" if decision.target_type == RouteTargetType.DETERMINISTIC else "fallback_handler",
                    latency_ms=0.5,
                    metadata={"target_type": decision.target_type.value},
                )
            except Exception as exc:
                if fallback_handler is not None and decision.target_type == RouteTargetType.DETERMINISTIC:
                    try:
                        if asyncio.iscoroutinefunction(fallback_handler):
                            output = await fallback_handler(prompt, **kwargs)
                        else:
                            output = fallback_handler(prompt, **kwargs)
                        return ProviderResult(
                            text=str(output),
                            provider_name="fallback",
                            model="fallback_handler",
                            latency_ms=0.5,
                            metadata={"target_type": "fallback", "fallback_from": "deterministic"},
                        )
                    except Exception as fb_exc:
                        raise RouteExecutionError(
                            f"Deterministic execution failed ({exc}) and fallback failed: {fb_exc}"
                        ) from fb_exc
                raise RouteExecutionError(f"Deterministic execution failed: {exc}") from exc

        # B. Model generation execution
        if decision.provider_name is None or decision.model_id is None:
            raise RouteExecutionError(f"Invalid model route decision: {decision}")

        provider = self._provider_manager.get_provider(decision.provider_name)
        if provider is None:
            raise RouteExecutionError(f"Provider '{decision.provider_name}' not registered in ProviderManager.")

        cb = self._provider_manager.get_circuit_breaker(decision.provider_name)
        if not cb.is_available:
            if fallback_handler is not None:
                try:
                    if asyncio.iscoroutinefunction(fallback_handler):
                        output = await fallback_handler(prompt, **kwargs)
                    else:
                        output = fallback_handler(prompt, **kwargs)
                    return ProviderResult(
                        text=str(output),
                        provider_name="fallback",
                        model="fallback_handler",
                        latency_ms=0.5,
                        metadata={"fallback": True, "reason": "circuit_breaker_open"},
                    )
                except Exception as fb_exc:
                    raise RouteExecutionError(f"Circuit breaker open and fallback failed: {fb_exc}") from fb_exc
            raise RouteExecutionError(f"Circuit breaker is open for provider '{decision.provider_name}'.")

        try:
            if decision.is_local and self._lifecycle_manager is not None:
                async with self._lifecycle_manager.inference_lease(
                    model_name=decision.model_id,
                    descriptor=decision.descriptor,
                    provider=provider,
                ):
                    result = await provider.generate(prompt, model=decision.model_id, **kwargs)
            else:
                result = await provider.generate(prompt, model=decision.model_id, **kwargs)

            self._provider_manager.record_success(decision.provider_name)
            return result

        except Exception as exc:
            self._provider_manager.record_failure(decision.provider_name)
            logger.error("Execution failed on provider '%s': %s", decision.provider_name, exc)
            if fallback_handler is not None:
                logger.info("Invoking fallback handler after provider failure: %s", exc)
                try:
                    if asyncio.iscoroutinefunction(fallback_handler):
                        output = await fallback_handler(prompt, **kwargs)
                    else:
                        output = fallback_handler(prompt, **kwargs)
                    return ProviderResult(
                        text=str(output),
                        provider_name="fallback",
                        model="fallback_handler",
                        latency_ms=0.5,
                        metadata={"fallback": True, "error": str(exc)},
                    )
                except Exception as fb_exc:
                    raise RouteExecutionError(
                        f"Provider '{decision.provider_name}' failed ({exc}) and fallback failed: {fb_exc}"
                    ) from fb_exc
            raise RouteExecutionError(f"Provider '{decision.provider_name}' execution failed: {exc}") from exc

    async def route_and_execute(
        self,
        request: RouteRequest,
        prompt: str,
        **kwargs: Any,
    ) -> ProviderResult:
        """Select route and immediately execute."""
        decision = self.select_route(request)
        return await self.execute_decision(
            decision,
            prompt,
            fallback_handler=request.fallback_handler,
            **kwargs,
        )
