"""RAM-aware local model lifecycle manager.

Governs local model load/unload states, enforces hardware RAM ceilings,
and manages single-model residency on low-RAM systems.

IMPORTANT LIMITATION NOTICE:
    Model RAM requirements are approximate heuristic estimates based on model
    descriptors. Real-world physical RAM and VRAM usage varies depending on
    quantization format (e.g. Q4_K_M vs Q8_0), context window length, KV cache
    growth, and Ollama server overhead.

    This manager provides approximate memory-budget safety gates to prevent
    obviously oversized models from crashing the system. It does NOT provide
    guaranteed operating-system-level physical RAM enforcement.

    Furthermore, dispatching keep_alive: 0 instructs the Ollama daemon to begin
    eviction. Actual physical operating system memory page deallocation is managed
    asynchronously by the host operating system.
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from enum import Enum
from typing import Any, AsyncIterator, Dict, List, Optional

from src.config import HardwareProfile, get_settings
from src.providers.base import ModelDescriptor
from src.providers.exceptions import ProviderError

logger = logging.getLogger("agentic_crm.providers.lifecycle")


class ModelLoadState(str, Enum):
    """Lifecycle state of a local model.

    States:
        UNLOADED: Model is not resident in memory.
        RESERVED: Model slot has been reserved; preparing for loading.
        LOADING:  Model load request has been dispatched to provider.
        LOADED:   Model has been successfully loaded into memory by provider.
        UNLOADING: Model unload request (keep_alive: 0) has been dispatched.
        FAILED:   Model load or unload operation encountered a failure.
    """

    UNLOADED = "unloaded"
    RESERVED = "reserved"
    LOADING = "loading"
    LOADED = "loaded"
    UNLOADING = "unloading"
    FAILED = "failed"


class MemoryBudgetExceededError(ProviderError):
    """Raised when a model's estimated RAM requirement exceeds the configured budget."""

    def __init__(
        self,
        model_name: str,
        required_mb: int,
        budget_mb: int,
        profile: HardwareProfile,
    ) -> None:
        super().__init__(
            f"Model '{model_name}' estimated RAM ({required_mb} MB) exceeds "
            f"hardware budget ({budget_mb} MB) for profile '{profile.value}'."
        )
        self.model_name = model_name
        self.required_mb = required_mb
        self.budget_mb = budget_mb
        self.profile = profile


class ModelLifecycleError(ProviderError):
    """Raised when a model lifecycle state transition or operation fails."""


class ModelLifecycleManager:
    """RAM-aware local model lifecycle manager.

    Coordinates model reservations, lazy loading, single-model residency,
    active inference leases, and eviction for local providers (such as OllamaProvider).

    Decoupled from routing: this manager tracks resource allocation,
    concurrency coordination, and lifecycle states; it does not make routing
    or task decisions.
    """

    def __init__(
        self,
        profile: Optional[HardwareProfile] = None,
        max_ram_mb: Optional[int] = None,
        default_keep_alive: str = "0",
        allow_multi_model: bool = False,
    ) -> None:
        """Initialize the model lifecycle manager.

        Args:
            profile: Hardware profile override (defaults to settings.resolved_ram_profile).
            max_ram_mb: Model RAM budget ceiling override in MB.
            default_keep_alive: Default keep_alive parameter for loading (default '0').
            allow_multi_model: Whether concurrent model residency is permitted.
                               Initially False for both 8GB and 16GB profiles.
        """
        settings = get_settings()
        self._profile = profile or getattr(settings, "resolved_ram_profile", HardwareProfile.PROFILE_8GB)
        self._budget_mb = max_ram_mb or getattr(settings, "model_ram_budget_mb", 2200)
        self._default_keep_alive = default_keep_alive or getattr(settings, "model_keep_alive", "0")
        self._allow_multi_model = allow_multi_model

        self._lock = asyncio.Lock()
        self._condition = asyncio.Condition(self._lock)
        # model_name -> ModelLoadState
        self._states: Dict[str, ModelLoadState] = {}
        # model_name -> estimated RAM in MB
        self._allocated_mb: Dict[str, int] = {}
        # Currently active model name in single-model residency
        self._active_model: Optional[str] = None
        # model_name -> active inference lease count
        self._active_leases: Dict[str, int] = {}
        # model_name -> last accessed timestamp
        self._last_accessed_at: Dict[str, float] = {}
        # Unresolved eviction tracker
        self._unresolved_eviction: Optional[str] = None

    @property
    def profile(self) -> HardwareProfile:
        """Configured or resolved hardware profile."""
        return self._profile

    @property
    def budget_mb(self) -> int:
        """Configured model RAM budget ceiling in MB."""
        return self._budget_mb

    @property
    def allocated_mb(self) -> int:
        """Approximate total allocated model RAM in MB."""
        return sum(self._allocated_mb.values())

    @property
    def allow_multi_model(self) -> bool:
        """Whether multiple models may be resident concurrently."""
        return self._allow_multi_model

    def get_state(self, model_name: str) -> ModelLoadState:
        """Return the current lifecycle state for a given model."""
        return self._states.get(model_name, ModelLoadState.UNLOADED)

    def get_active_model(self) -> Optional[str]:
        """Return the identifier of the currently active model under single-residency."""
        if self._active_model is None:
            return None
        return self._active_model.split("::", 1)[-1]

    def get_active_key(self) -> Optional[str]:
        """Return the raw canonical key of the currently active model."""
        return self._active_model

    def get_loaded_models(self) -> List[str]:
        """Return a list of all models currently in the LOADED state."""
        return [m for m, s in self._states.items() if s == ModelLoadState.LOADED]

    def get_reserved_models(self) -> List[str]:
        """Return a list of all models currently in the RESERVED state."""
        return [m for m, s in self._states.items() if s == ModelLoadState.RESERVED]

    def is_loaded(self, model_name: str) -> bool:
        """Check whether a model is currently in the LOADED state."""
        return self._states.get(model_name) == ModelLoadState.LOADED

    def is_reserved(self, model_name: str) -> bool:
        """Check whether a model is currently in the RESERVED state."""
        return self._states.get(model_name) == ModelLoadState.RESERVED

    def get_active_leases(self, model_name: str) -> int:
        """Return the count of active inference leases for the given model."""
        return self._active_leases.get(model_name, 0)

    def can_fit_model(self, descriptor: ModelDescriptor) -> bool:
        """Check whether a model's approximate RAM requirement fits within the budget.

        Args:
            descriptor: Model capability and resource descriptor.

        Returns:
            True if estimated RAM requirement is <= budget; False otherwise.
        """
        estimated = descriptor.ram_required_mb or 2048
        return estimated <= self._budget_mb

    # --------------------------------------------------------------------------
    # Internal Helpers (Must be called while holding self._condition)
    # --------------------------------------------------------------------------

    def _is_transitional_locked(self) -> bool:
        """Check if any model is currently LOADING or UNLOADING."""
        return any(
            s in (ModelLoadState.LOADING, ModelLoadState.UNLOADING)
            for s in self._states.values()
        )

    def _has_conflicting_leases_locked(self, target_model: str) -> bool:
        """Check if another model has active inference leases under single residency."""
        if self._allow_multi_model:
            return False
        return any(
            m != target_model and count > 0
            for m, count in self._active_leases.items()
        )

    async def _evict_lingering_locked(
        self,
        target_model: str,
        provider: Optional[Any] = None,
    ) -> None:
        """Evict any lingering models under single-model residency.

        Releases the lock during provider I/O and re-acquires it in finally.
        """
        lingering = [
            m
            for m, s in self._states.items()
            if m != target_model
            and s
            in (
                ModelLoadState.LOADED,
                ModelLoadState.LOADING,
                ModelLoadState.RESERVED,
                ModelLoadState.FAILED,
            )
        ]
        for previous_model in lingering:
            logger.info(
                "Single-model residency: evicting model '%s' (state=%s) before acquiring '%s'.",
                previous_model,
                self._states[previous_model].value,
                target_model,
            )
            self._states[previous_model] = ModelLoadState.UNLOADING
            self._condition.release()
            try:
                if provider is not None and hasattr(provider, "unload_model"):
                    await provider.unload_model(previous_model)
                unload_err: Optional[BaseException] = None
            except BaseException as exc:
                unload_err = exc
            finally:
                await self._condition.acquire()

            if unload_err is not None:
                self._states[previous_model] = ModelLoadState.FAILED
                self._active_model = None
                self._unresolved_eviction = previous_model
                self._condition.notify_all()
                logger.error(
                    "Failed to unload model '%s'. Aborting acquisition of '%s': %s",
                    previous_model,
                    target_model,
                    unload_err,
                )
                if isinstance(unload_err, asyncio.CancelledError):
                    raise unload_err
                raise ModelLifecycleError(
                    f"Failed to evict previously active model '{previous_model}': {unload_err}"
                ) from unload_err

            # Eviction succeeded
            self._states[previous_model] = ModelLoadState.UNLOADED
            self._allocated_mb.pop(previous_model, None)
            if self._active_model == previous_model:
                self._active_model = None
            self._unresolved_eviction = None
            self._condition.notify_all()

    async def _load_target_locked(
        self,
        model_name: str,
        estimated_mb: int,
        provider: Optional[Any] = None,
        keep_alive: Optional[str] = None,
    ) -> None:
        """Reserve and optionally load target model.

        Releases the lock during provider I/O and re-acquires it in finally.
        """
        self._states[model_name] = ModelLoadState.RESERVED
        self._active_model = model_name
        self._allocated_mb[model_name] = estimated_mb

        if provider is not None and hasattr(provider, "load_model"):
            self._states[model_name] = ModelLoadState.LOADING
            self._condition.release()
            try:
                target_keep_alive = keep_alive if keep_alive is not None else self._default_keep_alive
                await provider.load_model(model_name, keep_alive=target_keep_alive)
                load_err: Optional[BaseException] = None
            except BaseException as exc:
                load_err = exc
            finally:
                await self._condition.acquire()

            if load_err is not None:
                self._states[model_name] = ModelLoadState.FAILED
                self._active_model = None
                self._allocated_mb.pop(model_name, None)
                self._condition.notify_all()
                logger.error("Failed to load model '%s': %s", model_name, load_err)
                if isinstance(load_err, asyncio.CancelledError):
                    raise load_err
                raise ModelLifecycleError(f"Failed to load model '{model_name}': {load_err}") from load_err

            # ONLY marked as LOADED after provider.load_model() has actually succeeded!
            self._states[model_name] = ModelLoadState.LOADED
            self._condition.notify_all()
            logger.info("Model '%s' is now in LOADED state (approx. %d MB).", model_name, estimated_mb)
        else:
            self._condition.notify_all()
            logger.info(
                "Model '%s' reserved in memory budget (approx. %d MB, provider not supplied; state=RESERVED).",
                model_name,
                estimated_mb,
            )

    # --------------------------------------------------------------------------
    # Public Model Acquisition & Lease APIs
    # --------------------------------------------------------------------------

    async def acquire_model(
        self,
        model_name: str,
        descriptor: Optional[ModelDescriptor] = None,
        provider: Optional[Any] = None,
    ) -> None:
        """Reserve and optionally load a model into memory without holding an inference lease.

        Enforces budget ceiling and single-model residency.

        Args:
            model_name: Target model identifier.
            descriptor: Optional model descriptor for RAM estimation.
            provider: Optional provider instance (e.g. OllamaProvider) to execute load/unload.

        Raises:
            MemoryBudgetExceededError: If estimated RAM exceeds the budget.
            ModelLifecycleError: If eviction of a previous model or loading of the new model fails.
        """
        estimated_mb = descriptor.ram_required_mb if descriptor and descriptor.ram_required_mb else 2048
        if estimated_mb > self._budget_mb:
            raise MemoryBudgetExceededError(
                model_name=model_name,
                required_mb=estimated_mb,
                budget_mb=self._budget_mb,
                profile=self._profile,
            )

        async with self._condition:
            while self._is_transitional_locked() or self._has_conflicting_leases_locked(model_name):
                await self._condition.wait()

            # Check if already active and loaded/reserved
            current_state = self._states.get(model_name)
            if self._active_model == model_name:
                if current_state == ModelLoadState.LOADED:
                    logger.debug("Model '%s' is already active and LOADED.", model_name)
                    return
                if current_state == ModelLoadState.RESERVED and provider is None:
                    logger.debug("Model '%s' is already active and RESERVED.", model_name)
                    return

            if not self._allow_multi_model:
                await self._evict_lingering_locked(model_name, provider)

            await self._load_target_locked(
                model_name=model_name,
                estimated_mb=estimated_mb,
                provider=provider,
                keep_alive=self._default_keep_alive,
            )

    async def acquire_lease(
        self,
        model_name: str,
        descriptor: Optional[ModelDescriptor] = None,
        provider: Optional[Any] = None,
        keep_alive: Optional[str] = None,
    ) -> None:
        """Atomically acquire model residency and increment active inference lease.

        Blocks while conflicting models have active leases or transitions.
        """
        estimated_mb = descriptor.ram_required_mb if descriptor and descriptor.ram_required_mb else 2048
        if estimated_mb > self._budget_mb:
            raise MemoryBudgetExceededError(
                model_name=model_name,
                required_mb=estimated_mb,
                budget_mb=self._budget_mb,
                profile=self._profile,
            )

        async with self._condition:
            while self._is_transitional_locked() or self._has_conflicting_leases_locked(model_name):
                await self._condition.wait()

            # Check if already active and loaded/reserved
            if self._active_model == model_name:
                if self._states.get(model_name) == ModelLoadState.LOADED:
                    self._active_leases[model_name] = self._active_leases.get(model_name, 0) + 1
                    self._last_accessed_at[model_name] = asyncio.get_event_loop().time()
                    return
                if self._states.get(model_name) == ModelLoadState.RESERVED and (provider is None or not hasattr(provider, "load_model")):
                    self._active_leases[model_name] = self._active_leases.get(model_name, 0) + 1
                    self._last_accessed_at[model_name] = asyncio.get_event_loop().time()
                    return

            if not self._allow_multi_model:
                await self._evict_lingering_locked(model_name, provider)

            await self._load_target_locked(
                model_name=model_name,
                estimated_mb=estimated_mb,
                provider=provider,
                keep_alive=keep_alive or self._default_keep_alive,
            )

            self._active_leases[model_name] = self._active_leases.get(model_name, 0) + 1
            self._last_accessed_at[model_name] = asyncio.get_event_loop().time()
            self._condition.notify_all()

    async def release_lease(
        self,
        model_name: str,
        provider: Optional[Any] = None,
    ) -> None:
        """Decrement active inference lease count for a model.

        If lease count drops to zero and default_keep_alive is '0', evicts the model.
        """
        async with self._condition:
            leases = self._active_leases.get(model_name, 0)
            if leases > 0:
                self._active_leases[model_name] = leases - 1
                if self._active_leases[model_name] == 0:
                    self._active_leases.pop(model_name, None)
            self._condition.notify_all()

            # If zero leases and keep_alive is strictly '0', unload immediately
            if self._active_leases.get(model_name, 0) == 0 and str(self._default_keep_alive).strip() == "0":
                if provider is not None and hasattr(provider, "unload_model") and self._states.get(model_name) in (ModelLoadState.LOADED, ModelLoadState.RESERVED):
                    self._states[model_name] = ModelLoadState.UNLOADING
                    self._condition.release()
                    try:
                        await provider.unload_model(model_name)
                        unload_err: Optional[BaseException] = None
                    except BaseException as exc:
                        unload_err = exc
                    finally:
                        await self._condition.acquire()

                    if unload_err is not None:
                        self._states[model_name] = ModelLoadState.FAILED
                        self._active_model = None
                        self._condition.notify_all()
                        logger.error("Failed to unload model '%s' on zero leases: %s", model_name, unload_err)
                        if isinstance(unload_err, asyncio.CancelledError):
                            raise unload_err
                        raise ModelLifecycleError(f"Failed to unload model '{model_name}': {unload_err}") from unload_err

                    self._states[model_name] = ModelLoadState.UNLOADED
                    self._allocated_mb.pop(model_name, None)
                    if self._active_model == model_name:
                        self._active_model = None
                    self._condition.notify_all()
                    logger.info("Model '%s' evicted after inference lease reached zero.", model_name)
                elif self._states.get(model_name) in (ModelLoadState.LOADED, ModelLoadState.RESERVED):
                    self._states[model_name] = ModelLoadState.UNLOADED
                    self._allocated_mb.pop(model_name, None)
                    if self._active_model == model_name:
                        self._active_model = None
                    self._condition.notify_all()
                    logger.info("Model '%s' unloaded (reservation cleared) after inference lease reached zero.", model_name)

    @asynccontextmanager
    async def inference_lease(
        self,
        model_name: str,
        descriptor: Optional[ModelDescriptor] = None,
        provider: Optional[Any] = None,
        keep_alive: Optional[str] = None,
    ) -> AsyncIterator[None]:
        """Async context manager guaranteeing an active inference lease during code execution.

        Usage:
            async with lifecycle_manager.inference_lease(model_name, descriptor, provider):
                result = await provider.generate(prompt, model=model_name)
        """
        await self.acquire_lease(
            model_name=model_name,
            descriptor=descriptor,
            provider=provider,
            keep_alive=keep_alive,
        )
        try:
            yield
        finally:
            await self.release_lease(model_name, provider=provider)

    async def release_model(
        self,
        model_name: str,
        provider: Optional[Any] = None,
    ) -> None:
        """Unload a model from memory and update its lifecycle state.

        Args:
            model_name: Target model identifier.
            provider: Optional provider instance to execute unload_model.

        Raises:
            ModelLifecycleError: If active leases exist or provider unload fails.
        """
        async with self._condition:
            if self._active_leases.get(model_name, 0) > 0:
                raise ModelLifecycleError(
                    f"Cannot release model '{model_name}': {self._active_leases[model_name]} active inference lease(s)."
                )

            current_state = self._states.get(model_name)
            if current_state in (ModelLoadState.UNLOADED, None):
                logger.debug("Model '%s' is already UNLOADED.", model_name)
                return

            self._states[model_name] = ModelLoadState.UNLOADING
            self._condition.release()
            try:
                if provider is not None and hasattr(provider, "unload_model"):
                    await provider.unload_model(model_name)
                unload_err: Optional[BaseException] = None
            except BaseException as exc:
                unload_err = exc
            finally:
                await self._condition.acquire()

            if unload_err is not None:
                self._states[model_name] = ModelLoadState.FAILED
                self._condition.notify_all()
                logger.error("Failed to unload model '%s': %s", model_name, unload_err)
                if isinstance(unload_err, asyncio.CancelledError):
                    raise unload_err
                raise ModelLifecycleError(f"Failed to unload model '{model_name}': {unload_err}") from unload_err

            self._states[model_name] = ModelLoadState.UNLOADED
            self._allocated_mb.pop(model_name, None)
            if self._active_model == model_name:
                self._active_model = None
            self._condition.notify_all()
            logger.info("Model '%s' is now UNLOADED.", model_name)

    async def evict_all(self, provider: Optional[Any] = None) -> None:
        """Evict all resident models from memory."""
        async with self._condition:
            if any(count > 0 for count in self._active_leases.values()):
                raise ModelLifecycleError("Cannot evict_all while active inference leases exist.")

            active_models = [
                m
                for m, s in self._states.items()
                if s
                in (
                    ModelLoadState.LOADED,
                    ModelLoadState.LOADING,
                    ModelLoadState.RESERVED,
                    ModelLoadState.FAILED,
                )
            ]
            for model_name in active_models:
                self._states[model_name] = ModelLoadState.UNLOADING
                self._condition.release()
                try:
                    if provider is not None and hasattr(provider, "unload_model"):
                        await provider.unload_model(model_name)
                    unload_err: Optional[BaseException] = None
                except BaseException as exc:
                    unload_err = exc
                finally:
                    await self._condition.acquire()

                if unload_err is not None:
                    self._states[model_name] = ModelLoadState.FAILED
                    logger.warning("Error during evict_all for model '%s': %s", model_name, unload_err)
                    continue

                self._states[model_name] = ModelLoadState.UNLOADED
                self._allocated_mb.pop(model_name, None)

            self._active_model = None
            self._condition.notify_all()
            logger.info("All active models evicted.")
