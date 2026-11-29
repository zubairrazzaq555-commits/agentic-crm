"""End-to-end integration tests for Milestone 5.10: Agent Integration.

Verifies the integration of the Dynamic Model Router (Milestone 5.9) with:
1. Grandparent Orchestrator (domain intake, classification, delegation).
2. Sales Domain Agent (subdomain classification, intent parsing, real CRM execution).
3. Deterministic tool priority (100% offline capability without LLM).
4. LLM-assisted conversational sales intent extraction.
5. Lead qualification reasoning (BANT analysis via ModelRouter).
6. General sales strategic analysis via ModelRouter.
7. Multi-provider routing (local SLM vs cloud LLM selection).
8. CLI task intake pipeline (enqueue, execute, finalize with router).
9. Error resilience and graceful fallback.
"""

from __future__ import annotations

import json
from typing import Any, Dict, Optional

import pytest

from src.agents.orchestrator import GrandparentOrchestrator
from src.agents.sales import SalesDomainAgent
from src.cli.intake import format_task_output, submit_task
from src.config import ExecutionMode, Settings
from src.crm.repositories import LeadRepository
from src.database.connection import DatabaseManager
from src.providers.base import (
    ModelDescriptor,
    ModelTier,
    TaskComplexity,
)
from src.providers.manager import ProviderManager
from src.providers.mock_provider import MockProvider
from src.providers.router import ModelRouter, RouteRequest


# ==============================================================================
# Fixtures and Helpers
# ==============================================================================


@pytest.fixture
async def test_db():
    """In-memory SQLite database for test isolation."""
    db = DatabaseManager("sqlite+aiosqlite:///:memory:")
    await db.init_db()
    try:
        yield db
    finally:
        await db.dispose()


def _create_mock_router(
    custom_response: Optional[str] = None,
    simulate_failure: bool = False,
    mode: ExecutionMode = ExecutionMode.HYBRID,
) -> ModelRouter:
    """Create a ModelRouter with a deterministic MockProvider."""
    provider = MockProvider(
        name="mock_provider",
        model_name="mock-slm-v1",
        custom_response=custom_response,
        simulate_failure=simulate_failure,
    )
    pm = ProviderManager(allow_paid=False)
    pm.register(provider)
    settings = Settings(execution_mode=mode, allow_cloud_fallback=True)
    return ModelRouter(provider_manager=pm, settings=settings)


# ==============================================================================
# 1. Deterministic Execution Safety (Zero LLM)
# ==============================================================================


@pytest.mark.asyncio
async def test_pure_deterministic_sales_execution_without_llm(test_db: DatabaseManager) -> None:
    """Standard CRM operations must execute deterministically without invoking any LLM."""
    orchestrator = GrandparentOrchestrator(router=None)
    payload = {
        "first_name": "Alan",
        "last_name": "Turing",
        "company": "Bletchley Park",
        "email": "alan@bletchley.org",
        "_db": test_db,
    }

    state = await orchestrator.aexecute(
        task_id="det-001",
        task_type="create_lead",
        input_payload=payload,
    )

    assert state["execution_status"] == "SUCCESS"
    assert state["classified_domain"] == "sales"
    assert state["classification_method"] == "deterministic"
    assert state.get("model_used") is None
    assert state.get("provider_used") is None
    assert state.get("routing_decision") is None

    delegation = state.get("delegation_result") or {}
    sales_res = delegation.get("sales_agent_result") or {}
    handler_res = sales_res.get("handler_result") or {}
    assert handler_res.get("success") is True
    assert handler_res.get("operation") == "create_lead"
    assert handler_res.get("record_id") is not None

    # Verify persistent SQLite state
    repo = LeadRepository(test_db)
    lead = await repo.get_by_id(handler_res["record_id"])
    assert lead is not None
    assert lead.first_name == "Alan"
    assert lead.company == "Bletchley Park"


# ==============================================================================
# 2. Router-Assisted Domain Classification
# ==============================================================================


@pytest.mark.asyncio
async def test_orchestrator_router_assisted_domain_classification(test_db: DatabaseManager) -> None:
    """Ambiguous tasks consult ModelRouter to classify domain when uncertain."""
    # Custom response returning "sales" for domain classification prompt
    router = _create_mock_router(
        custom_response={
            "classify": "sales",
            "domain": "sales",
            "default": json.dumps(
                {
                    "category": "lead_management",
                    "operation": "create_lead",
                    "params": {
                        "first_name": "Potential",
                        "last_name": "Partner",
                        "company": "Expansion Corp",
                        "email": "partner@expansion.com",
                    },
                }
            ),
        }
    )
    orchestrator = GrandparentOrchestrator(router=router)

    # Ambiguous prompt with no explicit domain keywords
    task_desc = "We need to discuss potential expansion terms and schedule a follow-up call"
    payload = {"_db": test_db}

    state = await orchestrator.aexecute(
        task_id="class-001",
        task_type=task_desc,
        input_payload=payload,
    )

    assert state["execution_status"] == "SUCCESS"
    assert state["classified_domain"] == "sales"
    assert state["classification_method"] == "llm"
    assert state.get("model_used") == "mock-slm-v1"
    assert state.get("provider_used") == "mock_provider"
    assert state.get("routing_decision") is not None


# ==============================================================================
# 3. Conversational Sales Intent Extraction via ModelRouter
# ==============================================================================


@pytest.mark.asyncio
async def test_conversational_sales_intent_extraction_via_router(test_db: DatabaseManager) -> None:
    """Conversational natural-language requests are parsed via ModelRouter into CRM actions."""
    mock_json_response = json.dumps(
        {
            "category": "lead_management",
            "operation": "create_lead",
            "params": {
                "first_name": "Grace",
                "last_name": "Hopper",
                "company": "US Navy",
                "email": "grace.hopper@navy.mil",
                "score": 90,
                "notes": "Pioneer in computing, high value lead.",
            },
        }
    )
    router = _create_mock_router(
        custom_response={
            "classify": "sales",
            "domain": "sales",
            "intent": mock_json_response,
            "default": mock_json_response,
        }
    )
    orchestrator = GrandparentOrchestrator(router=router)

    # Natural language prompt not matching standard regex
    prompt = "Hey CRM, could you please register Rear Admiral Grace Hopper from the US Navy into our system?"
    payload = {"_db": test_db}

    state = await orchestrator.aexecute(
        task_id="intent-001",
        task_type=prompt,
        input_payload=payload,
    )

    assert state["execution_status"] == "SUCCESS"
    delegation = state.get("delegation_result") or {}
    sales_res = delegation.get("sales_agent_result") or {}
    handler_res = sales_res.get("handler_result") or {}

    assert handler_res.get("success") is True
    assert handler_res.get("operation") == "create_lead"
    assert handler_res.get("llm_assisted") is True
    assert handler_res.get("record_id") is not None

    # Verify database persistence
    repo = LeadRepository(test_db)
    lead = await repo.get_by_id(handler_res["record_id"])
    assert lead is not None
    assert lead.first_name == "Grace"
    assert lead.last_name == "Hopper"
    assert lead.email == "grace.hopper@navy.mil"


# ==============================================================================
# 4. Lead Qualification Reasoning via ModelRouter
# ==============================================================================


@pytest.mark.asyncio
async def test_lead_qualification_reasoning_via_router(test_db: DatabaseManager) -> None:
    """Lead qualification with unstructured notes uses ModelRouter for BANT reasoning."""
    reasoning_text = (
        "BANT Analysis:\n"
        "- Budget: $200k approved by VP of Engineering.\n"
        "- Authority: Direct decision maker.\n"
        "- Need: Critical CRM integration needed for Q4.\n"
        "- Timeline: Immediate (30 days).\n"
        "Recommendation: High priority qualify."
    )
    router = _create_mock_router(custom_response=reasoning_text)
    sales_agent = SalesDomainAgent(db=test_db, router=router)

    # First create a lead
    repo = LeadRepository(test_db)
    created = await repo.create(
        {
            "first_name": "Ada",
            "last_name": "Lovelace",
            "company": "Analytical Engine Co",
            "email": "ada@analytical.org",
            "score": 40,
            "notes": "Budget $200k approved by VP of Engineering, needs Q4 deployment.",
        }
    )

    # Qualify lead with reasoning
    res_state = await sales_agent.aexecute(
        task_id="qual-001",
        task_type="qualify_lead",
        input_payload={
            "lead_id": created.id,
            "min_score": 50,
            "score": 85,
            "_db": test_db,
        },
    )

    assert res_state["execution_status"] == "SUCCESS"
    hr = res_state.get("handler_result") or {}
    assert hr.get("success") is True
    lead_data = hr.get("data") or {}
    assert lead_data.get("status") == "qualified"
    assert "qualification_reasoning" in lead_data
    assert "BANT Analysis" in lead_data["qualification_reasoning"]
    assert res_state.get("model_used") == "mock-slm-v1"


# ==============================================================================
# 5. General Sales Strategic Analysis via ModelRouter
# ==============================================================================


@pytest.mark.asyncio
async def test_general_sales_analysis_via_router(test_db: DatabaseManager) -> None:
    """Unstructured general sales requests route to ModelRouter for strategic analysis."""
    analysis_response = (
        "Strategic Pipeline Analysis:\n"
        "1. Opportunity velocity has improved 15% in SaaS accounts.\n"
        "2. Key bottleneck identified in negotiation stage.\n"
        "3. Recommended action: Introduce standardized pricing tiers."
    )
    router = _create_mock_router(custom_response=analysis_response)
    sales_agent = SalesDomainAgent(db=test_db, router=router)

    res_state = await sales_agent.aexecute(
        task_id="analysis-001",
        task_type="Provide sales pipeline analysis and strategic recommendations for Q4",
        input_payload={"_db": test_db},
    )

    assert res_state["execution_status"] == "SUCCESS"
    hr = res_state.get("handler_result") or {}
    assert hr.get("success") is True
    assert hr.get("operation") == "sales_analysis"
    assert "analysis" in hr.get("data", {})
    assert "Strategic Pipeline Analysis" in hr["data"]["analysis"]
    assert res_state.get("model_used") == "mock-slm-v1"
    assert res_state.get("provider_used") == "mock_provider"


# ==============================================================================
# 6. Multi-Provider Router Tier Selection
# ==============================================================================


@pytest.mark.asyncio
async def test_multi_provider_router_tier_selection() -> None:
    """ModelRouter selects local SLM for simple tasks and cloud LLM for high-complexity reasoning."""
    local_desc = ModelDescriptor(
        model_id="local-qwen-3b",
        tier=ModelTier.SLM_SMALL,
        is_local=True,
        context_window=4096,
        supports_structured_output=True,
        ram_required_mb=2000,
        cost_per_1k_tokens=0.0,
        supported_complexities=(TaskComplexity.CLASSIFICATION, TaskComplexity.EXTRACTION),
    )
    cloud_desc = ModelDescriptor(
        model_id="cloud-claude-sonnet",
        tier=ModelTier.LLM_LARGE,
        is_local=False,
        context_window=32768,
        supports_structured_output=True,
        ram_required_mb=0,
        cost_per_1k_tokens=0.0,
        supported_complexities=(TaskComplexity.REASONING, TaskComplexity.PLANNING),
    )

    p_local = MockProvider(name="ollama_local", model_name="local-qwen-3b", descriptor=local_desc)
    p_cloud = MockProvider(name="openrouter_cloud", model_name="cloud-claude-sonnet", is_paid=False, descriptor=cloud_desc)

    pm = ProviderManager(allow_paid=True)
    pm.register(p_local)
    pm.register(p_cloud)

    settings = Settings(
        execution_mode=ExecutionMode.HYBRID,
        allow_cloud_fallback=True,
        allow_paid_apis=True,
    )
    router = ModelRouter(provider_manager=pm, settings=settings)

    # 1. Simple intent extraction -> Should select local SLM
    req_extraction = RouteRequest(
        task_type="intent_extraction",
        complexity=TaskComplexity.EXTRACTION,
        preferred_tier=ModelTier.SLM_SMALL,
    )
    decision_ext = router.select_route(req_extraction)
    assert decision_ext.model_id == "local-qwen-3b"
    assert decision_ext.is_local is True

    # 2. Complex planning -> Should select cloud LLM
    req_planning = RouteRequest(
        task_type="complex_deal_strategy",
        complexity=TaskComplexity.PLANNING,
        preferred_tier=ModelTier.LLM_LARGE,
    )
    decision_plan = router.select_route(req_planning)
    assert decision_plan.model_id == "cloud-claude-sonnet"
    assert decision_plan.is_local is False


# ==============================================================================
# 7. End-to-End CLI submit_task with ModelRouter
# ==============================================================================


@pytest.mark.asyncio
async def test_end_to_end_cli_submit_task_with_router(test_db: DatabaseManager) -> None:
    """CLI task intake coordinates through persistent queue, orchestrator, and router."""
    mock_json = json.dumps(
        {
            "category": "lead_management",
            "operation": "create_lead",
            "params": {
                "first_name": "Claude",
                "last_name": "Shannon",
                "company": "Bell Labs",
                "email": "shannon@bell-labs.com",
            },
        }
    )
    router = _create_mock_router(
        custom_response={
            "classify": "sales",
            "domain": "sales",
            "intent": mock_json,
            "default": mock_json,
        }
    )

    summary = await submit_task(
        description="Onboard Dr. Claude Shannon from Bell Labs into our sales pipeline",
        db=test_db,
        router=router,
    )

    assert summary["status"] == "completed"
    assert summary["classified_domain"] == "sales"
    assert summary["orchestrator_state"].get("model_used") == "mock-slm-v1"

    # Formatted CLI output check
    text_output = format_task_output(summary)
    assert "AGENTIC CRM -- TASK EXECUTION RESULT" in text_output
    assert "Status:            completed" in text_output
    assert "Classified Domain: sales" in text_output
    assert "Model Used:        mock-slm-v1" in text_output
    assert "Record ID:" in text_output


# ==============================================================================
# 8. Error Handling and Graceful Fallback
# ==============================================================================


@pytest.mark.asyncio
async def test_router_failure_graceful_fallback(test_db: DatabaseManager) -> None:
    """When ModelRouter fails, the orchestrator gracefully falls back without crashing."""
    failing_router = _create_mock_router(simulate_failure=True)
    orchestrator = GrandparentOrchestrator(router=failing_router)

    # Ambiguous prompt
    state = await orchestrator.aexecute(
        task_id="err-001",
        task_type="Ambiguous query with zero recognizable keywords xyz123",
        input_payload={"_db": test_db},
    )

    # When router fails during classification, falls back to unknown domain gracefully
    assert state["classified_domain"] == "unknown"
    assert state["classification_method"] == "fallback"
    assert state["execution_status"] == "SUCCESS"  # Handled by unknown domain handler
    assert state.get("delegation_result", {}).get("delegation_status") == "UNRESOLVED"
    assert state.get("delegation_result", {}).get("domain") == "unknown"


# ==============================================================================
# 9. Direct Sales Domain Agent Execution (Sync & Async)
# ==============================================================================


def test_sync_sales_domain_agent_execution_with_router(test_db: DatabaseManager) -> None:
    """Synchronous execute() on SalesDomainAgent works seamlessly with ModelRouter."""
    router = _create_mock_router(custom_response="general_sales")
    sales_agent = SalesDomainAgent(db=test_db, router=router)

    # Synchronous lead creation
    res = sales_agent.execute(
        task_id="sync-001",
        task_type="create_lead",
        input_payload={
            "first_name": "Nikola",
            "last_name": "Tesla",
            "company": "Wardenclyffe",
            "email": "tesla@wardenclyffe.com",
            "_db": test_db,
        },
    )

    assert res["execution_status"] == "SUCCESS"
    assert res.get("sales_task_category") == "lead_management"
    hr = res.get("handler_result") or {}
    assert hr.get("success") is True
    assert hr.get("record_id") is not None
