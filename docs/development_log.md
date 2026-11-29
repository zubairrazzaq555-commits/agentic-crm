# Agentic CRM — Development Log

> **AI WORKFLOW RULE:**
>
> Before modifying the project, read this file first.
>
> Then read `docs/architecture.md` and `docs/roadmap.md` only if needed.
>
> Do NOT reread the entire repository unless the current task genuinely requires it.
>
> Use this development log as the compact memory of previous work.
>
> Continue from the current state instead of rebuilding or re-understanding completed milestones.

---

## Current State

```
PROJECT: Agentic CRM
Stack:   Python 3.13 · SQLite (aiosqlite) · pytest · asyncio · LangGraph
Repo:    GitHub (main branch) · Conventional Commits

PROGRESS
│
├── Phase 1 — Foundation
│   ├── 1.1 Scaffold & Config         ✅  (pyproject.toml, config.py, .env.example, .gitignore)
│   ├── 1.2 Database & Migrations     ✅  (aiosqlite, connection manager, migration runner, schemas)
│   └── 1.3 Task Model & Queue        ✅  (Task dataclass, SQLite-backed queue, status transitions, priority)
│
├── Phase 2 — Provider Infrastructure
│   └── 2.1 Provider Interface & Mgr  ✅  (BaseProvider ABC, ProviderManager, health/circuit breaker, committed 79b3866)
│
├── Phase 3 — LangGraph Foundation    (COMPLETE ✅)
│   ├── 3.1 Core & State Patterns     ✅  (TypedDict state, deterministic nodes, sequential graph, compile/invoke)
│   ├── 3.2 Execution Topologies      ✅  (Conditional branching, iterative loops, parallel fan-out/in)
│   └── 3.3 Provider/Task Integration ✅  (Task-to-Graph mapping, ProviderManager, MockProvider, TaskExecutor)
│
├── Phase 4 — Agent Hierarchy         (COMPLETE ✅)
│   ├── 4.1 Grandparent Orchestrator  ✅  (Top-level domain router, StateGraph, handler nodes)
│   ├── 4.2 Sales Domain Agent        ✅  (Sales subdomain classifier, StateGraph, subdomain handlers)
│   └── 4.3 CLI Intake Layer          ✅  (argparse, DB task lifecycle, orchestrator execution)
│
├── Phase 5 — Concrete Providers, CRM Foundation & Routing (COMPLETE ✅)
│   ├── 5.1 OpenRouter Provider       ✅  (BaseProvider, OpenRouter API completions, free models, health checks)
│   ├── 5.2 LLM-Assisted Orchestrator ✅  (Deterministic + OpenRouter LLM classification fallback)
│   ├── 5.3 Hierarchy Design          ✅  (4 levels, 20 specialist agents, tools vs agents, 8GB/16GB RAM strategy)
│   ├── 5.4 CRM Core DB & Sales Data  ✅  (Leads, Accounts, Contacts, Opps, Deals schemas, repos, services, tools)
│   ├── 5.5 Sales Agent Execution     ✅  (Real CRM operations, intent extraction, graph integration, CLI execution)
│   ├── 5.6 Execution Mode & Models   ✅  (ExecutionMode, ModelTier, TaskComplexity, ModelDescriptor, settings guards)
│   ├── 5.7 Local Provider (Ollama)   ✅  (OllamaProvider, local SLM execution, model detection, zero cost)
│   ├── 5.8 RAM & Lifecycle Mgr       ✅  (ModelLifecycleManager, single-residency load/unload, budget gates)
│   ├── 5.9 Task-to-Model Router      ✅  (ModelRouter, hardware/mode/health filtering, scoring, atomic leases)
│   └── 5.10 CRM Agent Routing        ✅  (Grandparent Orchestrator & SalesDomainAgent integration with ModelRouter)
│
├── Phase 6 — Reliability & Recovery  ⏳  (Milestone 6.1 complete ✅; NEXT: Milestone 6.2 Idempotency)
├── Phase 7 — First CRM Feature       ⏳  (Leads CRUD, Scoring, Integration)
└── Phase 8 — API & Scheduling        ⏳  (FastAPI, APScheduler)
```

**Last verified test count:** 551 tests passed (exit code 0)

---

## Completed

| Step | Summary | Key Files | Tests |
|------|---------|-----------|-------|
| 1.1 Scaffold & Config | Project structure, config from env vars | `src/config.py`, `pyproject.toml`, `.env.example` | `tests/test_config.py` |
| 1.2 Database | aiosqlite connection, migration runner, initial schemas | `src/database/connection.py`, `src/database/migrations/` | `tests/test_database.py` |
| 1.3 Task & Queue | Task model, persistent queue, status lifecycle, priority | `src/core/task.py`, `src/core/queue.py` | `tests/test_task.py`, `tests/test_queue.py` |
| 2.1 Provider System | BaseProvider ABC, ProviderManager registry, health checks, circuit breaker, rate-limit backoff, paid-provider rejection | `src/providers/base.py`, `src/providers/manager.py`, `src/providers/health.py`, `src/providers/exceptions.py` | `tests/test_provider_base.py`, `tests/test_provider_manager.py` |
| 3.1 LangGraph Core | LangGraph dependency, typed BasicState, deterministic nodes, sequential graph flow: START -> node_one -> node_two -> END | `src/graph/state.py`, `src/graph/basic_graph.py`, `src/graph/__init__.py` | `tests/test_langgraph_basic.py` (5 tests) |
| 3.2 Execution Topologies | Conditional branching (`add_conditional_edges`), iterative loops with max safety ceiling, parallel branches with `operator.add` fan-in | `src/graph/conditional_graph.py`, `src/graph/loop_graph.py`, `src/graph/parallel_graph.py` | `tests/test_langgraph_topologies.py` (7 tests) |
| 3.3 Provider & Task Integration | Task-to-Graph mapping, ProviderManager async invocation, MockProvider, TaskExecutor lifecycle (PENDING -> RUNNING -> COMPLETED/FAILED) | `src/providers/mock_provider.py`, `src/graph/task_state.py`, `src/graph/task_graph.py`, `src/core/task_executor.py` | `tests/test_task_graph.py`, `tests/test_task_executor.py` (9 tests) |
| 4.1 Grandparent Orchestrator | Hierarchical top-level dispatcher: OrchestratorState schema, deterministic rule-based domain classifier, decoupled domain handler nodes (sales, marketing, customer_service, data, unknown), compiled LangGraph StateGraph, sync/async GrandparentOrchestrator | `src/agents/orchestrator/state.py`, `src/agents/orchestrator/classifier.py`, `src/agents/orchestrator/handlers.py`, `src/agents/orchestrator/orchestrator.py`, `src/agents/__init__.py` | `tests/test_orchestrator.py` (37 tests) |
| 4.2 Sales Domain Agent Foundation | SalesAgentState schema, deterministic sales subdomain classifier (`lead_management`, `opportunity_management`, `deal_management`, `general_sales`), decoupled subdomain handlers, compiled LangGraph StateGraph, sync/async SalesDomainAgent, Grandparent Orchestrator integration | `src/agents/sales/state.py`, `src/agents/sales/classifier.py`, `src/agents/sales/handlers.py`, `src/agents/sales/agent.py`, `src/agents/sales/__init__.py`, `src/agents/__init__.py` | `tests/test_sales_agent.py` (39 tests) |
| 4.3 CLI Intake Layer | Command-line task intake: ArgumentParser (`argparse`), `submit_task` persistent task queue intake + DB lifecycle update (`PENDING -> RUNNING -> COMPLETED/FAILED`), Grandparent Orchestrator execution, `format_task_output` (text/json), `src/main.py` entrypoint | `src/cli/parser.py`, `src/cli/intake.py`, `src/cli/__init__.py`, `src/main.py` | `tests/test_cli.py` (13 tests) |
| 5.1 OpenRouter Provider | First external AI provider conforming to `BaseProvider` & `ProviderManager`. Integrates OpenRouter OpenAI-compatible completions API, reads credentials securely from env/settings, configurable default model (`nvidia/nemotron-3.5-lightning:free`), health & availability checks, token/latency tracking, robust error mapping, and secret sanitization | `src/providers/openrouter.py`, `src/providers/__init__.py`, `src/config.py`, `.env.example`, `pyproject.toml` | `tests/test_openrouter_provider.py` (18 tests) |
| 5.2 LLM-Assisted Orchestrator Classification | Added controlled LLM-assisted domain classification fallback to Grandparent Orchestrator. Deterministic classifier remains primary. If uncertain, queries OpenRouter via ProviderManager using configured model (`nvidia/nemotron-3.5-lightning:free`). Validates strictly to supported domains with safe fallback to 'unknown' on error or invalid output. | `src/agents/orchestrator/classifier.py`, `src/agents/orchestrator/orchestrator.py`, `src/agents/orchestrator/state.py`, `src/agents/orchestrator/__init__.py` | `tests/test_orchestrator_llm.py` (40 tests) |
| 5.3 Complete CRM Agent Hierarchy Design | Designed 4-level enterprise CRM Agent Hierarchy (`docs/CRM_AGENT_HIERARCHY.md`): Level 1 Orchestrator, Level 2 Domain Agents (Sales, Marketing, Service, Data), Level 3 Specialist Child Agents (20 total, 5 per domain), Level 4 Sub-specialists vs Deterministic Tools. Established strict rule: CRUD/SQL/calculations must never invoke models. Defined 8GB (≤1.5B model, ≤2.2GB RAM) and 16GB (≤3.8B model, ≤5.5GB RAM) memory budgets and SLM-first local execution roadmap. | `docs/CRM_AGENT_HIERARCHY.md`, `docs/architecture.md`, `docs/roadmap.md`, `docs/AGENT_HIERARCHY_AUDIT.md` | Zero regression (392 tests passing) |
| 5.4 CRM Core Database & Sales Data Foundation | Foundational CRM database architecture for Sales domain: Leads, Accounts, Contacts, Opportunities, and Deals. Enabled foreign key enforcement in SQLite (`PRAGMA foreign_keys = ON;`), relational cascades, unique constraints, and schema registration via `metadata.create_all()`. Created clean Repositories (`LeadRepository`, `AccountRepository`, `ContactRepository`, `OpportunityRepository`, `DealRepository`), Services (`LeadService`, `AccountService`, `ContactService`, `OpportunityService`, `DealService`), and deterministic Level 4 Python tools (`create_lead_tool`, `qualify_lead_tool`, `convert_lead_tool`, `create_account_tool`, `create_deal_tool`, etc.). Bound services to `SalesDomainAgent`. | `src/crm/models.py`, `src/crm/repositories/`, `src/crm/services/`, `src/crm/tools/`, `src/crm/__init__.py`, `src/database/connection.py`, `src/agents/sales/` | `tests/test_crm_database.py`, `tests/test_crm_repositories.py`, `tests/test_crm_services.py`, `tests/test_crm_tools.py` (33 new tests, 425 total passing) |
| 5.5 Sales Agent Execution | Real CRM sales operations executed via SalesDomainAgent, deterministic intent routing across all 5 sales subdomains, Grandparent Orchestrator integration, CLI intake execution, datetimes serialization | `src/agents/sales/intent.py`, `src/agents/sales/agent.py`, `src/agents/sales/handlers.py`, `src/agents/orchestrator/handlers.py`, `src/cli/intake.py` | `tests/test_sales_execution.py` (16 tests, 441 total passing) |
| 5.6 Execution Mode & Model Capability Foundation | Local-first / API-optional / Cost-optimized foundation: ExecutionMode (LOCAL, CLOUD, HYBRID), ModelTier (SLM_SMALL, SLM_MEDIUM, LLM_LARGE), TaskComplexity (DETERMINISTIC, EXTRACTION, CLASSIFICATION, REASONING, PLANNING), ModelDescriptor, optional capability metadata on BaseProvider, strict local isolation guards (LOCAL mode forbids cloud calls; HYBRID requires explicit opt-in for cloud fallback; paid APIs strictly disabled) | `src/config.py`, `src/providers/base.py`, `src/providers/mock_provider.py`, `src/providers/openrouter.py`, `src/providers/__init__.py` | `tests/test_model_capability.py` (20 new tests, 461 total passing) |
| 5.7 Local Provider (Ollama) | OllamaProvider implementation conforming to BaseProvider: async generation via httpx (/api/generate), health checking (/api/version, /api/tags), installed model detection (list_models, is_model_available), ModelDescriptor inference (SLM_SMALL/MEDIUM/LARGE), $0 local cost ceiling, ProviderManager registration, LOCAL mode compatibility | `src/providers/ollama.py`, `src/providers/__init__.py`, `src/config.py` | `tests/test_ollama_provider.py` (23 new tests, 484 total passing) |
| 5.8 RAM-Aware Memory Lifecycle Manager | ModelLifecycleManager governing local SLM load/unload in RAM/VRAM. HardwareProfile enum (AUTO, 8gb, 16gb) in Settings, standard-library total system RAM detection, approximate memory budget safety ceilings (≤2.2GB for 8GB profile, ≤5.5GB for 16GB profile), sequential single-model residency locks, Ollama unload via keep_alive: 0, robust eviction/load failure recovery | `src/config.py`, `src/providers/lifecycle.py`, `src/providers/ollama.py`, `src/providers/__init__.py` | `tests/test_memory_lifecycle.py` (31 new tests, 515 total passing) |
| 5.9 Task-to-Model Router | Dynamic ModelRouter service: RouteRequest, RouteDecision, CandidateModel, hardware profile/RAM filtering, execution mode enforcement (LOCAL, CLOUD, HYBRID), paid API rejection, task complexity matching, candidate scoring ladder, atomic inference lease acquisition with reference counting in ModelLifecycleManager | `src/providers/router.py`, `src/providers/lifecycle.py`, `src/providers/mock_provider.py`, `src/providers/__init__.py` | `tests/test_model_router.py` (18 tests, 533 total passing) |
| 5.10 CRM Agent Integration | Integrated Grandparent Orchestrator & SalesDomainAgent with ModelRouter: dynamic multi-provider model selection without hardcoding, conversational intent extraction fallback across subdomains, BANT lead qualification reasoning, general sales analysis routing, CLI intake routing metadata display, zero offline regression | `src/agents/orchestrator/`, `src/agents/sales/`, `src/cli/intake.py`, `src/agents/__init__.py`, `src/providers/router.py` | `tests/test_agent_integration.py` (9 tests, 542 total passing) |
| 6.1 Background Worker Loop & Recovery | Autonomous Worker service polling SQLite queue, atomic task claiming via compare-and-swap, execution timeout enforcement (asyncio.wait_for), retry state transitions with incrementing retry counter, startup crash recovery for stale/abandoned RUNNING tasks, graceful shutdown | `src/core/worker.py`, `src/core/task.py`, `src/core/__init__.py`, `src/config.py` | `tests/test_worker.py` (9 new tests, 551 total passing) |

---

## Current

**Active milestone:** Milestone 6.1 complete (551 passing tests). Ready for Milestone 6.2 — Idempotency Service & CRM Action Deduplication.

**Milestone 6.1 Status:** COMPLETE
- Implemented `Worker` background service in `src/core/worker.py`:
  - Autonomous async polling loop checking SQLite queue at configurable intervals (`worker_poll_interval`).
  - Atomic task claim semantics (`claim_next_task`) using optimistic concurrency compare-and-swap on `status='pending'`.
  - Task execution coordination through `GrandparentOrchestrator` and `ModelRouter`.
  - Task execution timeout enforcement (`asyncio.wait_for`) with configurable ceiling (`worker_task_timeout`).
  - Retries with incrementing `retry_count` and max retry limit (`worker_max_retries`).
  - Safe startup crash recovery (`recover_stale_tasks`) to requeue abandoned `RUNNING` tasks or fail them if retries are exhausted.
  - Graceful cancellation and shutdown via `asyncio.Event` without corrupting active tasks.
- Enhanced `src/core/task.py`:
  - Updated `TaskStatus` and `_VALID_TRANSITIONS` to support `RUNNING -> PENDING` and `RETRYING` transitions.
  - Added atomic `claim_next_task(db, worker_id)`.
  - Added `retry_task(db, task_id, error, max_retries)`.
  - Added `recover_stale_tasks(db, stale_threshold_seconds, max_retries)`.
- Configured worker settings in `src/config.py`:
  - `worker_poll_interval` (default: 1.0s)
  - `worker_task_timeout` (default: 60.0s)
  - `worker_max_retries` (default: 3)
  - `worker_retry_backoff_base` (default: 1.0s)
  - `worker_stale_task_threshold` (default: 300.0s)
- Added comprehensive unit and integration tests in `tests/test_worker.py` (9 tests).
- Verified full test suite: 551/551 passed (0 failures, 1 pre-existing warning).

**Milestone 5.10 Status:** COMPLETE
- Integrated `GrandparentOrchestrator` with `ModelRouter`:
  - `classifier.py` (`create_classifier_node`) dispatches uncertain tasks to `router.route_and_execute()`.
  - Captures and records `model_used`, `provider_used`, and `routing_decision` in `OrchestratorState`.
  - Preserves deterministic regex rules as primary, with safe fallback to "unknown" domain on error.
  - Passes injected router down to domain handlers (e.g., `SalesDomainAgent`).
- Integrated `SalesDomainAgent` with `ModelRouter`:
  - `handlers.py` integrates LLM intent extraction (`llm_extract_sales_intent`) when regex intent parsing fails.
  - Added cross-subdomain dispatching (`_dispatch_extracted_intent`) so conversational requests with misleading keywords (e.g. "onboard into pipeline") transparently route to the right subdomain handler.
  - Added BANT lead qualification reasoning via `ModelRouter` in `qualify_lead`.
  - Added strategic sales reasoning and pipeline analysis in `_async_general_sales`.
  - Added automatic fallback to `_async_general_sales` for conversational analysis/recommendation queries.
  - Recorded `model_used`, `provider_used`, and `routing_decision` in `SalesAgentState` across all subdomain handlers.
  - Preserved synchronous event loop compatibility for `SalesDomainAgent.execute()`.
- Enhanced CLI Intake Layer:
  - `src/cli/intake.py` accepts optional `router` in `submit_task()`, passing it to the orchestrator.
  - `format_task_output()` displays `Model Used` and routing decision in human-readable output.
- Enhanced Mock Provider & Candidate Filtering:
  - `MockProvider` supports keyword-based and callable custom responses.
  - `router.py` enforces hard candidate filtering on `descriptor.supported_complexities`.
- Added comprehensive end-to-end integration tests in `tests/test_agent_integration.py` (9 tests).
- Verified full test suite: 542/542 passed (0 failures, 1 pre-existing warning).

**Milestone 5.9 Status:** COMPLETE
- Implemented `ModelRouter` in `src/providers/router.py`:
  - `RouteTargetType` (`DETERMINISTIC`, `MODEL`, `REJECTED`).
  - `RouteRequest` and `RouteDecision`.
  - Strict execution mode enforcement (`LOCAL`, `CLOUD`, `HYBRID`).
  - $0 cost ceiling (strictly forbids paid APIs).
  - RAM budget checking against resolved hardware profile.
  - Candidate scoring ladder preferring lower tiers, local providers, and free cloud providers.
  - Atomic inference lease acquisition with reference counting in `ModelLifecycleManager`.

**Milestone 5.8 Status:** COMPLETE
- Implemented `HardwareProfile` enum (`AUTO`, `PROFILE_8GB`, `PROFILE_16GB`) in `src/config.py`.
- Added standard-library RAM detection `detect_system_ram_mb()` supporting Windows, Linux, and macOS with fallback to 8192 MB.
- Configured dynamic profile resolution (`resolved_ram_profile`) and customizable RAM budget ceiling (`model_ram_budget_mb`).
- Built `ModelLifecycleManager` in `src/providers/lifecycle.py`:
  - `ModelLoadState` tracking (`UNLOADED`, `RESERVED`, `LOADING`, `LOADED`, `UNLOADING`, `FAILED`).
  - Distinct reservation (`acquire_model`), loading, and unloading stages with guarantee that models are never marked `LOADED` unless provider loading succeeds.
  - Sequential single-model residency across 8GB and 16GB hardware profiles with extensible multi-model support.
  - Safe failure recovery: eviction failures halt new model acquisitions without marking target model active; locks are always released.
  - Approximate memory budget checking via `can_fit_model()` and `MemoryBudgetExceededError`.
- Updated `OllamaProvider` in `src/providers/ollama.py`:
  - Added `load_model(model_name)` and `unload_model(model_name)` with `keep_alive: 0` payload.
  - Added configurable `keep_alive` parameter with settings resolution and per-request overrides.
  - Documented asynchronous nature of host OS physical memory page reclamation.
- Added comprehensive unit tests in `tests/test_memory_lifecycle.py` (31 tests, 100% mocked).
- Verified full test suite: 515/515 passed (0 failures).
  - Configurable endpoints (`OLLAMA_BASE_URL`), default models (`OLLAMA_DEFAULT_MODEL`), and timeouts (`OLLAMA_TIMEOUT`).
  - Text generation (`generate()`) submitting to `/api/generate` with stream=False, options, and structured format support.
  - Multi-endpoint health checking (`check_availability()`) querying `/api/version` with graceful fallback to `/api/tags`.
  - Installed model detection (`list_models()`) and model availability verification (`is_model_available()`) supporting tag-alias matching.
  - Standardized `ProviderResult` output with accurate token counting (`prompt_eval_count`, `eval_count`) and execution latency.
  - Tier and resource inference in `ModelDescriptor` (e.g., `SLM_SMALL` ~2GB RAM for 1B-3B, `SLM_MEDIUM` ~5GB RAM for 7B-14B).
  - Explicit local flag (`is_local=True`) and $0 cost ceiling (`is_paid=False`).
  - Graceful exception mapping for offline daemon, timeouts, 404 missing models, and HTTP 500 errors.
- Added `ollama_timeout` to `Settings` in `src/config.py` and included in `safe_summary()`.
- Exported `OllamaProvider` in `src/providers/__init__.py`.
- Verified seamless registration in `ProviderManager` with health tracking, circuit breaker, and coexistence with `MockProvider` and `OpenRouterProvider`.
- Added comprehensive unit tests in `tests/test_ollama_provider.py` (23 tests, 100% mocked, zero network requirement).
- Verified full test suite: 484/484 passed (0 failures).

**Milestone 5.6 Status:** COMPLETE
- Implemented `ExecutionMode` enum (`LOCAL`, `CLOUD`, `HYBRID`) in `src/config.py`.
- Added `execution_mode` and `allow_cloud_fallback` configuration settings to `Settings`.
- Enforced strict isolation policies:
  - `LOCAL` mode strictly blocks cloud fallback (auto-overridden to `False` with logged warning).
  - `HYBRID` mode enables local execution with cloud fallback strictly requiring explicit user opt-in (`allow_cloud_fallback=True`).
  - Added helper properties `can_use_local` and `can_use_cloud`.
- Implemented `ModelTier` (`SLM_SMALL`, `SLM_MEDIUM`, `LLM_LARGE`) in `src/providers/base.py`.
- Implemented `TaskComplexity` (`DETERMINISTIC`, `EXTRACTION`, `CLASSIFICATION`, `REASONING`, `PLANNING`) in `src/providers/base.py`.
- Implemented `ModelDescriptor` dataclass (`model_id`, `tier`, `is_local`, `context_window`, `supports_structured_output`, `ram_required_mb`, `cost_per_1k_tokens`, `supported_complexities`, `metadata`, `can_handle()`).
- Added non-intrusive capability metadata to `BaseProvider` (`descriptor`, `is_local`, `can_handle_complexity()`) preserving 100% backward compatibility for all existing providers.
- Integrated default descriptors into `MockProvider` (local, SLM_SMALL) and `OpenRouterProvider` (cloud, LLM_LARGE).
- Exported all new enums and classes in `src/providers/__init__.py` and `src/config.py`.
- Added comprehensive unit tests in `tests/test_model_capability.py` (20 new tests).
- All 461 project tests passing (0 failures, 100% pass rate).

**Milestone 5.5 Status:** COMPLETE
- Implemented deterministic intent parser (`extract_sales_intent`) in `src/agents/sales/intent.py` supporting all 5 Sales subdomains:
  - Lead Management (`create_lead`, `search_leads`, `qualify_lead`, `convert_lead`)
  - Contact Management (`create_contact`, `search_contacts`)
  - Account Management (`create_account`, `search_accounts`, `account_summary`)
  - Opportunity Management (`create_opportunity`, `search_opportunities`, `advance_stage`)
  - Deal Management (`create_deal`, `search_deals`, `close_deal`)
- Expanded `SalesDomainAgent` LangGraph topology to include dedicated nodes and conditional edges for `contact_handler` and `account_handler`.
- Connected all Sales subdomain handlers to real CRM services and deterministic Level 4 Python tools against SQLite.
- Preserved Grandparent Orchestrator delegation contract (`execution_status = "SUCCESS"` upon delegation completion, with actual CRM result stored in `delegation_result["sales_agent_result"]`).
- Maintained backward compatibility for legacy abstract tasks and CLI tests without regressions.
- Ensured event loop safety for SQLAlchemy `AsyncEngine` across async/sync thread boundaries.
- Updated CLI intake layer (`submit_task`, `format_task_output`) with JSON serialization of datetimes and human-readable CRM execution reporting.
- Added comprehensive test suite in `tests/test_sales_execution.py` (16 tests).
- All 441 tests passing (100% pass rate, exit code 0). Committed and pushed as `5fa0d06`.

---

## Known Issues

None currently.

---

## Important Decisions

| Decision | Choice | Rationale |
|----------|--------|-----------|
| Python version | 3.13 (runtime), 3.11+ compatible | Broad compatibility |
| Database | SQLite via aiosqlite | Zero-install, file-based, dev-appropriate |
| ORM | SQLAlchemy Core (no ORM) | Type safety without overhead |
| SQLite Foreign Keys | Enabled via PRAGMA foreign_keys = ON connection event listener | Enforces referential integrity and ON DELETE CASCADE / SET NULL |
| CRM Architecture | 3-tier: Repositories -> Services -> Tools | Clean separation of persistence, business rules, and agent-callable functions |
| Async | Full asyncio | Needed for concurrent provider calls and async DB operations |
| LangGraph | Core state-machine layer | Graph-based orchestration for orchestrator & domain agents |
| Graph State | TypedDict (`total=False`) | Canonical LangGraph pattern for partial state updates |
| DB / Graph Isolation | TaskExecutor coordinator & Level 4 Tools | Keeps graph nodes pure; database operations stay outside graphs |
| Parallel State Reducer | `Annotated[List, operator.add]` | Prevents state update conflicts during parallel fan-in |
| Loop Safety | Explicit max iterations ceiling | Prevents graph infinite execution loops under any condition |
| First External Provider | OpenRouter | Multi-model catalog, OpenAI-compatible API, free models |
| First Free Model | `nvidia/nemotron-3.5-lightning:free` | Available on OpenRouter free tier |
| Secret Sanitization | Redact API key in all errors & exceptions | Eliminates risk of secret leakage in logs/traces |
| First LLM Integration | Grandparent Orchestrator fallback | Deterministic first; LLM only assists when uncertain |
| Provider Decoupling | Use ProviderManager abstraction | Orchestrator never directly couples to OpenRouter endpoint |
| First CRM domain | Leads & Sales | Most self-contained workflow |
| License | MIT | Simple, permissive |
| Cost policy | $0 ceiling | Never auto-escalate to paid APIs |
| Hierarchy Architecture | 4-Level Model (Orchestrator → Domain → Specialist → Tools/Sub-agents) | Separates concerns cleanly; matches enterprise CRM structures (Salesforce) |
| Deterministic Tool Boundary | CRUD/SQL/Calculations strictly Python tools | Never waste model tokens or introduce hallucination risk for simple data operations |
| SLM-First Local Strategy | Small models (≤1.5B on 8GB RAM, ≤3.8B on 16GB RAM) | Enables complete offline operation on commodity laptops without cloud lock-in |
| Memory Management | Lazy model loading & single-model concurrency | Keeps memory within strict 2.2GB (8GB RAM) and 5.5GB (16GB RAM) budgets |
| Subdomain Handler Status Contract | `status: "COMPLETED" if success else "FAILED"`, `success: bool`, `error: Optional[str]` | Aligns with LangGraph node completion while distinguishing business logic outcome |
| Orchestrator Delegation Contract | `execution_status: "SUCCESS"` on completed delegation, nested `sales_agent_result` for domain outcome | Decouples pipeline delegation health from domain-level CRM operation results |
| Multi-Tier Execution Modes | `LOCAL`, `CLOUD`, `HYBRID` (Configurable; Default: `HYBRID`) | Allows user full control over offline privacy vs cloud resource offloading |
| Local-Only Isolation | Never makes external API or network calls in `LOCAL` mode | Guarantees complete data privacy and offline autonomy |
| Explicit Cloud Fallback in Hybrid | `HYBRID` mode defaults to local SLM; cloud fallback requires explicit opt-in (`allow_cloud_fallback=True`) | Prevents unexpected cloud calls or secret egress without explicit user consent |
| Universal Cost Ceiling | `allow_paid_apis=False` strictly enforced across all modes | Ensures system remains strictly 100% free-tier / local ($0 cost) |
| Model Router Decoupling | Router sits between agents and ProviderManager; no permanent agent-model coupling | Prevents agent bloat and enables dynamic model swapping based on task complexity |

---

## Next Step

**Phase 6 — Reliability & Recovery: Milestone 6.2 — Idempotency Service & CRM Action Deduplication**

Implement task and action-level idempotency to prevent duplicate operations and records:
- Define `idempotency_records` table in SQLite schema.
- Implement `IdempotencyManager` / `IdempotencyService`.
- Graceful duplicate task intake handling in `enqueue_task`.
- Action-level deduplication wrappers for side-effecting CRM tools (leads, accounts, deals).
- Reference: `docs/roadmap.md` → Phase 6, Milestone 6.2

---

## Git State

```
Branch:      main
Remote:      origin/main
Last commit: fc5ceee  feat: integrate model router with orchestrator and sales agents
```

---

## Testing Policy

- During implementation: focused tests only.
- After meaningful milestone: run relevant verification.
- Before declaring complete: run final test suite.
- Do NOT rerun identical tests when no code changed.
- Do NOT spend excessive effort on non-blocking issues.

---

## Error Log

_No active issues._

Template for future entries:
```
⚠️ ISSUE
Location: <file/module>
Problem: <one-line description>
Status: OPEN / FIXED
Resolution: <one-line description>
```

---

## History

| Date | Event |
|------|-------|
| 2026-10-22 | Architecture document and roadmap created |
| 2026-10-22 | Steps 2A–2C implemented (scaffold, database, task queue) — committed as `e7568c0` |
| 2026-10-22 | Milestone 2C report — committed as `899c8aa` |
| 2026-10-31 | Step 2.1 Provider System implemented. Committed and pushed as `79b3866`. |
| 2026-10-31 | Strategic Roadmap Realignment: Prioritized Phase 3 LangGraph Foundation. Committed and pushed as `4b6bc29`. |
| 2026-10-31 | Milestone 3.1: LangGraph Core & State Patterns implemented. 229 tests passed (exit code 0). Committed and pushed as `2520cfb`. |
| 2026-10-31 | Milestone 3.2: Execution Topologies (Conditional, Loop, Parallel) implemented. 236 tests passed (exit code 0). Committed and pushed as `2839712`. |
| 2026-10-31 | Milestone 3.3: Provider & Task Integration implemented. 245 tests passed (exit code 0). Committed and pushed as `527d011`. |
| 2026-10-31 | Milestone 4.1: Grandparent Orchestrator implemented. 282 tests passed (exit code 0). Committed and pushed as `6f2672d`. |
| 2026-10-31 | Milestone 4.2: Sales Domain Agent Foundation implemented. 321 tests passed (exit code 0). Committed and pushed as `3589b25`. |
| 2026-10-31 | Milestone 4.3: CLI Intake Layer implemented. 334 tests passed (exit code 0). Committed and pushed as `5ad7461`. |
| 2026-10-31 | Milestone 5.1: OpenRouter Provider implemented. 352 tests passed (exit code 0). Committed and pushed as `84d9a56`. |
| 2026-10-31 | Strategic Roadmap Realignment (Option A): Milestone 5.2 set to LLM-Assisted Orchestrator Classification (OpenRouter); Ollama/Groq deferred to Milestone 5.3. Committed and pushed as `c5ab420`. |
| 2026-10-31 | Milestone 5.2: LLM-Assisted Orchestrator Classification implemented. 392 tests passed (exit code 0). Committed and pushed as `3d31dda`. |
| 2026-10-31 | Milestone 5.3: Complete CRM Agent Hierarchy Design implemented (`docs/CRM_AGENT_HIERARCHY.md`). 392 tests passed (exit code 0). Committed and pushed as `4196f50`. |
| 2026-10-31 | Milestone 5.4: CRM Core Database & Sales Data Foundation implemented (Leads, Accounts, Contacts, Opps, Deals schemas, repos, services, tools). 425 tests passed (exit code 0). |
| 2026-10-31 | Milestone 5.5: Sales Agent Execution & CRM Integration implemented (real CRM operations, intent extraction, LangGraph integration, CLI execution). 441 tests passed (exit code 0). |
| 2026-11-08 | Milestone 5.6: Execution Mode & Model Capability Foundation implemented. 466 tests passed (exit code 0). |
| 2026-11-08 | Milestone 5.7: Ollama Local Provider implemented. 484 tests passed (exit code 0). Committed and pushed as `47cbbcf`. |
| 2026-11-09 | Milestone 5.8: RAM-Aware Model Lifecycle Manager implemented. 515 tests passed (exit code 0). Committed and pushed as `3a627c3`. |
| 2026-11-29 | Milestone 5.9: Dynamic Model Router implemented (ModelRouter, hardware/mode/health filtering, scoring, atomic leases, fallback handlers). 533 tests passed (exit code 0). |
| 2026-11-29 | Milestone 5.10: Agent Integration implemented (Grandparent Orchestrator & SalesDomainAgent integrated with ModelRouter, BANT lead reasoning, conversational intent extraction, CLI intake). 542 tests passed (exit code 0). |
| 2026-11-29 | Milestone 6.1: Background Worker Loop, Timeouts & Crash Recovery implemented (Worker, atomic task claiming, timeout guards, retry state machine, stale task recovery). 551 tests passed (exit code 0). |
