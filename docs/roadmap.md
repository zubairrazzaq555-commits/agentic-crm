# Agentic CRM — Development Roadmap

> **Status:** Active — Phases 1, 2 (partial), 3, 4, & 5 complete, Phase 6 (Reliability & Recovery) next  
> **Last updated:** 2026-11-29  
> **Approach:** Incremental, MVP-first. Each phase produces tested, working software.

---

## Milestone Status Summary

- **COMPLETED**:
  - **Phase 1 — Project Foundation**:
    - Milestone 1.1: Project Scaffold & Configuration ✅
    - Milestone 1.2: Database & Migrations ✅
    - Milestone 1.3: Task Model & Queue ✅
  - **Phase 2 — Provider Infrastructure**:
    - Milestone 2.1: Provider Interface & Manager ✅
  - **Phase 3 — LangGraph Foundation**:
    - Milestone 3.1: LangGraph Core & State Patterns ✅
    - Milestone 3.2: Execution Topologies (Branching, Loops, Parallel) ✅
    - Milestone 3.3: Provider & Task Integration ✅
  - **Phase 4 — Agent Hierarchy**:
    - Milestone 4.1: Grandparent Orchestrator Graph ✅
    - Milestone 4.2: Sales Domain Agent Sub-Graph ✅
    - Milestone 4.3: CLI Intake Layer ✅
  - **Phase 5 — Concrete Providers, CRM Foundation & Routing (COMPLETE ✅)**:
    - Milestone 5.1: OpenRouter Provider ✅
    - Milestone 5.2: LLM-Assisted Orchestrator Classification (OpenRouter) ✅
    - Milestone 5.3: Complete CRM Agent Hierarchy Design ✅
    - Milestone 5.4: CRM Core Database & Sales Data Foundation ✅
    - Milestone 5.5: Sales Agent Execution & CRM Integration ✅
    - Milestone 5.6: Execution Mode & Model Capability Foundation ✅
    - Milestone 5.7: Local Provider Implementation (Ollama) ✅
    - Milestone 5.8: RAM-Aware Memory Lifecycle Manager ✅
    - Milestone 5.9: Intelligent Task-to-Model Router (`ModelRouter`) ✅
    - Milestone 5.10: First CRM Agent Integration with Dynamic Model Routing ✅
  - **Phase 6 — Reliability & Recovery**:
    - Milestone 6.1: Background Worker Loop, Timeouts & Crash Recovery ✅
- **CURRENT**:
  - Milestone 6.1 complete. Moving to Milestone 6.2 (Idempotency Service & CRM Action Deduplication).
- **NEXT**:
  - **Phase 6 — Reliability & Recovery**:
    - Milestone 6.2: Idempotency Service & CRM Action Deduplication (NEXT)
    - Milestone 6.3: Structured Audit Logging & Traceability
- **FUTURE (Re-sequenced)**:
  - **Phase 7 — Marketing & Customer Service Domain Foundations**: Multi-channel campaigns, tickets, SLAs
  - **Phase 8 — API & Scheduling**: FastAPI REST layer, APScheduler

---

## Phase Overview

```mermaid
gantt
    title Agentic CRM — Phased Roadmap
    dateFormat  YYYY-MM-DD
    axisFormat  %b %d

    section Phase 1 — Foundation (DONE)
    Scaffold, DB, Task Queue        :done, p1, 2026-10-22, 2026-10-22

    section Phase 2 — Provider Base (DONE)
    Provider interface & manager    :done, p2a, 2026-10-31, 2026-10-31

    section Phase 3 — LangGraph (DONE)
    Core, Topologies, Integration   :done, p3, 2026-10-31, 2026-10-31

    section Phase 4 — Agent Hierarchy (DONE)
    Orchestrator, Sales Agent, CLI  :done, p4, 2026-10-31, 2026-10-31

    section Phase 5 — Providers & Routing (DONE)
    OpenRouter, Router, Agent Int   :done, p5, 2026-10-31, 2026-11-29

    section Phase 6 — Reliability (NEXT)
    Worker, Idempotency, Audit      :active, p6, 2026-11-29, 5d

    section Phase 7 — Domains
    Marketing & Service Foundations :p7, after p6, 5d

    section Phase 8 — API & Scheduling
    FastAPI & APScheduler           :p8, after p7, 5d
```

---

## Phase 1 — Project Foundation

**Goal:** Bootable project with config, database, and task persistence.

### Milestone 1.1 — Project Scaffold & Configuration
| Item | Detail |
|---|---|
| **Work** | Create `pyproject.toml`, directory structure per architecture doc, `.gitignore`, `.env.example`, `README.md`, `config.py` (loads env vars via `python-dotenv`) |
| **Acceptance** | `pip install -e .` succeeds; `python -m src.config` prints loaded config (with no real secrets); `.gitignore` excludes `.env`, `*.db`, `__pycache__/`, `.venv/` |
| **Tests** | `test_config.py` — config loads defaults when no `.env` present; missing required vars raise clear errors |
| **Dependencies** | None (first milestone) |

### Milestone 1.2 — Database & Migrations
| Item | Detail |
|---|---|
| **Work** | SQLite connection manager (`aiosqlite`), initial schema (tasks, task_queue, providers, audit_log), migration runner (numbered SQL scripts) |
| **Acceptance** | Running migrations creates all tables; schema can be inspected; re-running is idempotent |
| **Tests** | `test_database.py` — tables created correctly, migration idempotency, connection open/close |
| **Dependencies** | Milestone 1.1 |

### Milestone 1.3 — Task Model & Queue
| Item | Detail |
|---|---|
| **Work** | Task dataclass/Pydantic model, enqueue/dequeue functions, status transitions (PENDING → IN_PROGRESS → COMPLETED/FAILED/RETRY), priority support |
| **Acceptance** | Tasks can be created, enqueued, dequeued by priority, status-transitioned, and persisted across restarts |
| **Tests** | `test_task.py`, `test_queue.py` — CRUD, ordering, status transitions, persistence after simulated restart |
| **Dependencies** | Milestone 1.2 |

---

## Phase 2 — Provider Infrastructure

**Goal:** Establish provider abstraction, registry, health tracking, and circuit breakers.

### Milestone 2.1 — Provider Interface & Manager ✅
| Item | Detail |
|---|---|
| **Work** | `BaseProvider` ABC (common interface: `generate()`, `health_check()`, `get_quota()`), `ProviderManager` (registry, health tracking, circuit breaker, rate-limit backoff), `is_paid` flag enforcement |
| **Acceptance** | Providers can be registered, health-checked; paid providers are never auto-selected; circuit breaker triggers after N failures |
| **Tests** | `test_provider_base.py`, `test_provider_manager.py` — mock providers, paid-rejection, circuit breaker, fallback ordering (224 tests passing) |
| **Dependencies** | Milestone 1.3 |
| **Status** | **COMPLETED** (Commit `79b3866`) |

> **Strategic Realignment Note:** Milestones 2.2 (Ollama), 2.3 (Cloud Providers), and 2.4 (Model Router) are deferred to **Phase 5**. The existing `ProviderManager` and `BaseProvider` ABC provide sufficient mock/test support to build and validate the LangGraph orchestration layer without needing live LLM APIs.

---

## Phase 3 — LangGraph Foundation (NEXT)

**Goal:** Establish state-machine graph orchestration patterns using LangGraph before building domain agents.

### Milestone 3.1 — LangGraph Core & State Patterns
| Item | Detail |
|---|---|
| **Work** | Add `langgraph` dependency; define typed State schemas; build core execution pattern: `State -> Node -> Graph -> Edge -> Compile -> Invoke` |
| **Acceptance** | Basic graph compiles, accepts state input, executes sequential nodes deterministically, returns modified state |
| **Tests** | `tests/test_graph_core.py` — state schema validation, node execution, state transitions, compilation |
| **Dependencies** | Milestone 2.1 |
| **Status** | **NEXT MILESTONE** |

### Milestone 3.2 — Execution Topologies (Branching, Loops & Parallel)
| Item | Detail |
|---|---|
| **Work** | Implement conditional routing edges, iterative loops with termination conditions, and parallel node execution patterns in LangGraph |
| **Acceptance** | Graphs dynamically route based on state predicates; loops terminate safely; parallel branches aggregate state cleanly |
| **Tests** | `tests/test_graph_topologies.py` — conditional routing, cycle detection/termination, parallel fan-out/fan-in |
| **Dependencies** | Milestone 3.1 |

### Milestone 3.3 — Provider & Task Integration ✅
| Item | Detail |
|---|---|
| **Work** | Integrate graph execution with existing `ProviderManager` (using mock/fake providers) and CRM `Task` data models |
| **Acceptance** | Graph nodes invoke provider abstractions via `ProviderManager`; task state maps to/from LangGraph state; TaskExecutor coordinates lifecycle transitions |
| **Tests** | `tests/test_task_graph.py`, `tests/test_task_executor.py` — graph invocation with MockProvider, task lifecycle mapping (245 tests passing) |
| **Dependencies** | Milestone 3.2 |
| **Status** | **COMPLETED** |

---

## Phase 4 — Agent Hierarchy

**Goal:** Working orchestrator → domain agent → tool chain implemented via LangGraph.

### Milestone 4.1 — Grandparent Orchestrator ✅
| Item | Detail |
|---|---|
| **Work** | Orchestrator graph: receives tasks from queue, classifies domain (rule-based deterministic classifier), delegates to decoupled domain handlers (sales, marketing, customer_service, data, unknown), tracks lifecycle, handles fallback |
| **Acceptance** | Orchestrator correctly routes tasks to their designated domain handler and unknown tasks to general fallback handler |
| **Tests** | `test_orchestrator.py` — classification, routing, domain handlers, GrandparentOrchestrator sync and async execution (37 focused tests; 282 total regression tests passing) |
| **Dependencies** | Phase 3 (LangGraph Foundation) |
| **Status** | **COMPLETED** |

### Milestone 4.2 — Sales Domain Agent Foundation ✅
| Item | Detail |
|---|---|
| **Work** | `SalesDomainAgent` sub-graph: receives delegated sales tasks from Grandparent Orchestrator, classifies sales subdomain (`lead_management`, `opportunity_management`, `deal_management`, `general_sales`), executes decoupled subdomain handlers, aggregates results |
| **Acceptance** | Sales Agent receives task, routes to designated subdomain handler, returns structured result to orchestrator; Grandparent Orchestrator integrates delegation seamlessly |
| **Tests** | `test_sales_agent.py` — classification, subdomain routing, handler execution, Grandparent integration (39 focused tests; 321 total regression tests passing) |
| **Dependencies** | Milestone 4.1 |
| **Status** | **COMPLETED** |

### Milestone 4.3 — CLI Intake Layer ✅
| Item | Detail |
|---|---|
| **Work** | Simple CLI (`argparse`) that accepts a task description, creates and enqueues a Task in the persistent SQLite queue, runs the Grandparent Orchestrator graph pipeline, and prints the result |
| **Acceptance** | `python -m src.main "Qualify lead John Doe"` → task created → routed → result printed |
| **Tests** | `test_cli.py` — CLI parsing, task creation, end-to-end execution, text & JSON formatting (13 focused tests; 334 total regression tests passing) |
| **Dependencies** | Milestone 4.2 |
| **Status** | **COMPLETED** |

---

## Phase 5 — Concrete Providers & Routing (IN PROGRESS)

**Goal:** Integrate real LLM providers into the agent hierarchy and implement routing from deterministic methods up to cloud models.

### Milestone 5.1 — OpenRouter Provider
| Item | Detail |
|---|---|
| **Work** | `OpenRouterProvider` implementing `BaseProvider` and integrated into `ProviderManager`. Communicates with OpenRouter OpenAI-compatible completions API, reads credentials from env/settings, configurable free model (`nvidia/nemotron-3.5-lightning:free`), token & latency tracking, availability check, key sanitization. |
| **Acceptance** | `OpenRouterProvider` cleanly generates completions, handles rate limits/errors gracefully, redacts API keys in errors, integrates with `ProviderManager` health & circuit breaker. |
| **Tests** | `test_openrouter_provider.py` — mocked HTTP responses for success, auth failure, rate-limit (429), server error (500), timeout, network errors, circuit breaker integration, secret protection (18 focused tests; 352 total regression tests passing) |
| **Dependencies** | Milestone 2.1 |
| **Status** | **COMPLETED** |

### Milestone 5.2 — LLM-Assisted Orchestrator Classification (OpenRouter)
| Item | Detail |
|---|---|
| **Work** | Integrate optional LLM-assisted domain classification in `GrandparentOrchestrator` when deterministic classification is uncertain. Connects via existing `ProviderManager` / `OpenRouterProvider` abstraction using configured model (`nvidia/nemotron-3.5-lightning:free`). Deterministic classification remains the primary first step. Validates LLM output into strict domain set (`sales`, `marketing`, `customer_service`, `data`, `unknown`). Safe degradation to `unknown` or deterministic result on provider errors, rate limits, or invalid responses. |
| **Acceptance** | High-confidence deterministic tasks route without calling the LLM; ambiguous tasks leverage LLM classification; invalid outputs or provider outages gracefully fall back without breaking the orchestrator; orchestrator remains provider-agnostic. |
| **Tests** | `test_orchestrator_llm.py` — deterministic precedence, LLM fallback invocation, valid domain parsing, invalid domain rejection, provider failure fallback, missing key safety, Sales routing compatibility (40 focused tests; 392 total regression tests passing). |
| **Dependencies** | Milestone 5.1, Milestone 4.1 |
| **Status** | **COMPLETED** |

### Milestone 5.3 — Complete CRM Agent Hierarchy Design ✅
| Item | Detail |
|---|---|
| **Work** | Design the complete 4-level Salesforce-like CRM Agent Hierarchy document (`docs/CRM_AGENT_HIERARCHY.md`): Level 1 Grandparent Orchestrator, Level 2 Domain Parent Agents (Sales, Marketing, Customer Service, Data & Analytics), Level 3 Specialist Child Agents (5 per domain, 20 total), and Level 4 Sub-specialists vs Deterministic Python Tools. Define strict boundaries ensuring basic CRUD, SQL queries, and calculations never invoke models. Formalize hardware profiles and memory budgets for 8GB and 16GB RAM laptop execution (SLM-first strategy, ≤1.5B/≤3.8B parameter models, lazy loading). Map all agent schemas, communication patterns, database tables, and component implementation statuses. |
| **Acceptance** | Comprehensive hierarchy specification document created; `docs/architecture.md` and `docs/roadmap.md` updated to reflect 4-tier model and local SLM strategy; zero code/test regression. |
| **Tests** | Documentation verification; existing test suite maintains 100% pass rate (392 passed). |
| **Dependencies** | Milestone 4.2, Milestone 5.2 |
| **Status** | **COMPLETED** |

### Milestone 5.4 — CRM Core Database & Sales Data Foundation ✅
| Item | Detail |
|---|---|
| **Work** | Foundational CRM database architecture, repositories, business logic services, and deterministic Python tools for the Sales domain: Leads, Accounts, Contacts, Opportunities, and Deals. Enabled foreign key enforcement in SQLite (`PRAGMA foreign_keys = ON;`), relational cascades, unique constraints, and schema registration via `metadata.create_all()`. Created clean `LeadRepository`, `AccountRepository`, `ContactRepository`, `OpportunityRepository`, and `DealRepository` for async CRUD, search, and pagination. Built `LeadService` (intake validation, score thresholds, conversion to Account/Contact/Opp), `AccountService` (tier rules, pipeline summaries), `ContactService` (email validation, account linking), `OpportunityService` (stage advancement, probability synchronization), and `DealService` (pricing math, closing synchronization with opportunities). Created deterministic Level 4 Python tools (`create_lead_tool`, `qualify_lead_tool`, `convert_lead_tool`, `create_account_tool`, `create_deal_tool`, etc.) callable by agents without LLM overhead. Bound services to `SalesDomainAgent`. |
| **Acceptance** | All 5 entity schemas created; foreign keys and cascade rules verified; repositories, services, and deterministic tools fully operational; 33 focused unit/integration tests passing; full regression suite passing (425 passed). |
| **Tests** | `tests/test_crm_database.py`, `tests/test_crm_repositories.py`, `tests/test_crm_services.py`, `tests/test_crm_tools.py` (33 new tests, 425 total regression tests passing). |
| **Dependencies** | Milestone 1.2, Milestone 4.2, Milestone 5.3 |
| **Status** | **COMPLETED** |

### Milestone 5.5 — Sales Agent Execution & CRM Integration ✅
| Item | Detail |
|---|---|
| **Work** | Connect the existing Sales Domain Agent to execute real CRM operations against the core database, repositories, services, and deterministic Level 4 Python tools. Implemented deterministic sales intent parsing (`extract_sales_intent`) covering all 5 sales subdomains (Leads, Contacts, Accounts, Opportunities, Deals) without model inference. Updated `SalesDomainAgent` LangGraph state graph with dedicated `contact_handler` and `account_handler` nodes, conditional edge routing, and automatic database connection injection (`_prepare_payload`). Connected `GrandparentOrchestrator` sales delegation to propagate real execution status (`SUCCESS` / `FAILED`) and structured CRM results. Updated CLI intake layer (`submit_task`, `format_task_output`) to execute end-to-end against SQLite persistence and display formatted task results with domain, subdomain, operation, status, and CRM record IDs. |
| **Acceptance** | Sales tasks execute actual CRUD, qualification, conversion, and stage advancement in SQLite; CLI intake correctly runs tasks through queue, orchestrator, domain agent, and tools; structured results returned; ambiguous/unsupported requests gracefully fail without exceptions; full test coverage. |
| **Tests** | `tests/test_sales_execution.py` — unit and integration tests for intent parsing, lead/contact/account/opportunity/deal handlers, error handling, and end-to-end CLI task intake (16 focused tests). |
| **Dependencies** | Milestone 4.2, Milestone 4.3, Milestone 5.4 |
| **Status** | **COMPLETED** |

### Milestone 5.6 — Execution Mode & Model Capability Foundation ✅
| Item | Detail |
|---|---|
| **Work** | Establish the multi-tier execution mode architecture and model capability taxonomy: 1) Add `ExecutionMode` (`LOCAL`, `CLOUD`, `HYBRID`) configuration to settings with `allow_cloud_fallback` flag (default `False`); 2) Define strict isolation rules: `LOCAL` mode never makes external network calls, `HYBRID` mode defaults to local SLM and never calls cloud fallback unless explicitly opted in, `allow_paid_apis` remains `False` by default; 3) Define `ModelDescriptor`, `ModelTier` (`SLM_SMALL` 1B-3B, `SLM_MEDIUM` 3B-8B, `LLM_LARGE` 14B+), and `TaskComplexity` (`DETERMINISTIC`, `EXTRACTION`, `CLASSIFICATION`, `REASONING`, `PLANNING`); 4) Extend `BaseProvider` to declare model capabilities while preserving backward compatibility with `MockProvider` and `OpenRouterProvider`. |
| **Acceptance** | `ExecutionMode` selectable via environment/settings; `LOCAL` mode rejects cloud requests; `HYBRID` mode strictly blocks cloud fallback when `allow_cloud_fallback=False`; `BaseProvider` reports model capabilities; 100% test pass rate across existing 441 tests and 20 new tests. |
| **Tests** | `tests/test_model_capability.py` — execution mode validation, cloud-fallback guard tests, capability descriptor schemas, provider capability reporting (20 tests). |
| **Dependencies** | Milestone 5.1, Milestone 5.2 |
| **Status** | **COMPLETED** |

### Milestone 5.7 — Local Provider Implementation (Ollama) ✅
| Item | Detail |
|---|---|
| **Work** | Implement `OllamaProvider` conforming to `BaseProvider` using `httpx` for local SLM execution. Target lightweight quantized models suited for 8GB RAM laptops (Qwen2.5-1.5B, Llama-3.2-1B) and 16GB RAM laptops (Phi-3-mini 3.8B, Qwen2.5-3B). Provide health checks, offline reachability detection, zero-cloud operation, and error handling. Register into `ProviderManager`. |
| **Acceptance** | Local provider generates completions without external network or API keys; graceful degradation when Ollama daemon is offline; strictly respects `LOCAL` mode boundary. |
| **Tests** | `tests/test_ollama_provider.py` — mocked HTTP responses for local generation, offline failure, health check, latency tracking, parameter passthrough (23 tests). |
| **Dependencies** | Milestone 5.6 |
| **Status** | **COMPLETED** |

### Milestone 5.8 — RAM-Aware Memory Lifecycle Manager ✅
| Item | Detail |
|---|---|
| **Work** | Build `ModelLifecycleManager` to govern local model loading and unloading in RAM/VRAM. Implement sequential single-model residency (lazy load before generation, immediate or TTL eviction via Ollama `keep_alive: 0` or unloading calls). Enforce hardware RAM ceilings: 8GB RAM profile (≤2.2GB model memory) and 16GB RAM profile (≤5.5GB model memory). |
| **Acceptance** | Models load on demand and unload after inference; RAM usage returns to baseline; concurrent model loading is prevented on low-memory profiles. |
| **Tests** | `tests/test_memory_lifecycle.py` — load/unload state tracking, single-model concurrency enforcement, memory ceiling guards (31 tests). |
| **Dependencies** | Milestone 5.7 |
| **Status** | **COMPLETED** |

### Milestone 5.9 — Intelligent Task-to-Model Router (`ModelRouter`) ✅
| Item | Detail |
|---|---|
| **Work** | Implement `ModelRouter` as an independent routing service called by agents. Routing decision ladder: 1) Deterministic Python tools always first ($0 cost, 0 RAM); 2) Evaluate `TaskComplexity`; 3) Filter available providers by user `ExecutionMode` (`LOCAL`, `CLOUD`, `HYBRID`); 4) Select lowest-cost capable model (preferring 1B-3B SLMs for extraction/classification); 5) Enforce fallback rules: In `HYBRID` mode, fallback to free cloud API *only* if `allow_cloud_fallback=True`; in `LOCAL` mode, never call cloud APIs; never call paid APIs; 6) Atomic inference lease acquisition with reference counting. |
| **Acceptance** | Router selects optimal execution method per task complexity and user mode; deterministic tasks bypass models; fallback strictly adheres to mode constraints; paid providers rejected; active leases prevent premature unloading. |
| **Tests** | `tests/test_model_router.py` — mode-aware routing, task-complexity matching, cloud fallback opt-in enforcement, offline local degradation, paid rejection, atomic inference leases (18 tests). |
| **Dependencies** | Milestones 5.6–5.8 |
| **Status** | **COMPLETED** |

### Milestone 5.10 — First CRM Agent Integration with Dynamic Model Routing ✅
| Item | Detail |
|---|---|
| **Work** | Connect the existing agent hierarchy to `ModelRouter`: 1) `GrandparentOrchestrator` routes ambiguous domain classification through `ModelRouter` instead of directly calling `ProviderManager.get_available_provider()`; 2) `SalesDomainAgent` utilizes `ModelRouter` for unstructured / conversational parameter extraction fallback, BANT lead qualification reasoning, and general sales analysis when deterministic regex parsing is insufficient; 3) CLI intake layer integrates `ModelRouter` and reports routing metadata; 4) Full verification across pure `LOCAL`, pure `CLOUD`, and `HYBRID` modes. |
| **Acceptance** | Ambiguous orchestrator tasks and conversational sales prompts successfully leverage routed models across all 3 modes; local-only runs with zero internet; full end-to-end task execution against SQLite; deterministic tools remain primary. |
| **Tests** | `tests/test_agent_integration.py` — end-to-end orchestrator and sales execution across LOCAL, CLOUD, and HYBRID configurations with mock providers; BANT reasoning; conversational intent extraction; CLI integration (9 tests, 542 total passing). |
| **Dependencies** | Milestone 5.9, Milestone 5.5 |
| **Status** | **COMPLETED** |

---

## Phase 6 — Reliability & Recovery

**Goal:** The system can survive crashes, retries, and provider outages without data loss or duplicate actions.

### Milestone 6.1 — Background Worker Loop, Timeouts & Crash Recovery ✅
| Item | Detail |
|---|---|
| **Work** | Autonomous async `Worker` service polling the persistent SQLite queue, atomic task claiming via compare-and-swap, task execution timeout enforcement (`asyncio.wait_for`), retry state machine with incrementing retry counter, startup recovery of stale/abandoned `RUNNING` tasks, and graceful shutdown without task loss. |
| **Acceptance** | Worker processes queued tasks; hanging tasks time out and are retried; abandoned tasks after crash/restart are recovered on startup; max retry limit enforces permanent failure; concurrent workers never double-claim tasks. |
| **Tests** | `tests/test_worker.py` — atomic claiming, concurrency race prevention, CRM task execution, timeouts, retry limits, stale recovery, background loop & stop (9 tests). |
| **Dependencies** | Milestone 4.3, Milestone 5.10 |
| **Status** | **COMPLETED** |

### Milestone 6.2 — Idempotency & Deduplication
| Item | Detail |
|---|---|
| **Work** | Idempotency key generation per task, dedup check before side-effecting actions, idempotency record table |
| **Acceptance** | Replaying a task with the same idempotency key does not produce duplicate side effects |
| **Tests** | `test_idempotency.py` — duplicate detection, key generation, replay safety |
| **Dependencies** | Milestone 6.1 |

### Milestone 6.3 — Audit Logging
| Item | Detail |
|---|---|
| **Work** | Structured audit log (who/what/when/why) for all agent decisions, provider calls, and task state changes |
| **Acceptance** | Every task execution produces a traceable audit trail in the database |
| **Tests** | `test_audit.py` — log creation, queryability, completeness |
| **Dependencies** | Milestone 6.2 |

---

## Phase 7 — Marketing & Customer Service Domain Foundations

**Goal:** Expand core CRM domains beyond Sales to include Marketing and Customer Service foundations.
*(Note: Core Sales foundation — Leads, Accounts, Contacts, Opportunities, Deals, Repositories, Services, and Tools — was completed in Milestones 5.4 and 5.5).*

### Milestone 7.1 — Marketing CRM Core Foundation
| Item | Detail |
|---|---|
| **Work** | Marketing domain database schemas (`campaigns`, `campaign_members`, `email_campaigns`, `email_events`, `audience_segments`, `marketing_automations`), repositories, services, and deterministic Level 4 Python tools; integration with existing Leads and Contacts. |
| **Acceptance** | Multi-channel campaigns, email campaign tracking, dynamic audience segmentation, and automation triggers operational deterministically against SQLite. |
| **Tests** | `tests/test_crm_marketing_*.py` — database, repository, service, and tool tests. |
| **Dependencies** | Phase 5, Milestone 5.5 |

### Milestone 7.2 — Customer Service CRM Core Foundation
| Item | Detail |
|---|---|
| **Work** | Support domain schemas (`tickets`, `ticket_events`, `sla_policies`), ticket lifecycle management, deterministic triage tools, and customer satisfaction tracking. |
| **Acceptance** | Ticket creation, priority assignment, status transitions, and SLA tracking operational against SQLite. |
| **Tests** | `tests/test_crm_service_*.py` — database, repository, service, and tool tests. |
| **Dependencies** | Milestone 7.1 |

---

## Phase 8 — API & Scheduling (Future)

**Goal:** External access and time-based automation.

### Milestone 8.1 — FastAPI REST Layer
| Item | Detail |
|---|---|
| **Work** | REST endpoints for tasks and leads, OpenAPI documentation, async handlers |
| **Acceptance** | CRUD operations via HTTP, Swagger UI accessible |
| **Tests** | `test_api.py` — endpoint tests with `httpx` |
| **Dependencies** | Phase 7 |

### Milestone 8.2 — Scheduled Tasks
| Item | Detail |
|---|---|
| **Work** | APScheduler integration, cron-style task definitions, scheduled lead re-scoring |
| **Acceptance** | A scheduled task runs at defined intervals; missed schedules are caught up on restart |
| **Tests** | `test_scheduler.py` — scheduling, execution, recovery |
| **Dependencies** | Milestone 8.1 |

---

## Future Phases (Not Yet Planned in Detail)

| Phase | Scope |
|---|---|
| **7** | Contacts & Accounts modules, relationship linking |
| **8** | Service Agent — ticket/case management |
| **9** | Marketing Agent — campaign management, email templates |
| **10** | RAG / Semantic search with vector DB |
| **11** | Web dashboard UI |
| **12** | Multi-user auth and RBAC |
| **13** | Deployment to always-on server for 24/7 operation |

---

## Risk Register

| # | Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|---|
| R1 | Free API quotas reduced or eliminated without notice | High | High | Multiple providers, local fallback, graceful degradation, task queuing |
| R2 | Rate limiting causes task failures | High | Medium | Exponential backoff with jitter, circuit breaker, provider rotation |
| R3 | Duplicate actions after retry (e.g., duplicate emails) | Medium | High | Idempotency keys, dedup checks before side effects |
| R4 | Local SLM too slow or low-quality on CPU | Medium | Medium | Use smallest effective models; reserve LLM for tasks that truly need it; accept slower dev/test performance |
| R5 | SQLite concurrency limits under load | Low (dev) | Medium | Single-writer design; migrate to PostgreSQL when needed |
| R6 | Laptop not suitable for 24/7 operation | Certain | Medium | Document limitation; plan for server deployment in Phase 13; don't promise 24/7 until infra exists |
| R7 | Security — API keys leaked in code | Medium | High | `.env` + `.gitignore` + pre-commit hooks + code review discipline |
| R8 | Scope creep — trying to build all of Salesforce | Medium | High | Strict phase gating; each phase requires passing tests before the next begins |
| R9 | Provider API changes break adapters | Medium | Medium | Adapter pattern isolates changes; version-pin SDK dependencies |
| R10 | Data loss from SQLite file corruption | Low | High | Regular backups (manual initially); WAL mode for crash safety |

---

## Next Implementation Milestone: Phase 4 — Agent Hierarchy

**The next implementation step is Phase 4 — Agent Hierarchy (Milestones 4.1–4.3):**

1. **Milestone 4.1:** Grandparent Orchestrator (Orchestrator graph routing tasks to domain agent sub-graphs).
2. **Milestone 4.2:** Sales Domain Agent (Sub-graph decomposing domain tasks into tool/specialist calls).
3. **Milestone 4.3:** CLI Intake Layer (Accepting tasks via CLI and triggering orchestrator execution).

**Why prioritize this next:**
- Phase 3 LangGraph Foundation is complete with full graph execution, topologies, and task/provider wiring.
- The Agent Hierarchy can now be built on top of the established LangGraph state-machine patterns.
- Keeps cost at $0 using deterministic mock providers before connecting live models in Phase 5.

---

*This roadmap will be updated as phases are completed and new requirements emerge.*
