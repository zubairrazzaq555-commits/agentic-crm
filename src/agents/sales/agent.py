"""Sales Domain Agent graph and coordinator class.

The Sales Domain Agent is responsible for receiving sales tasks from the
Grandparent Orchestrator, determining the appropriate sales subdomain, and
routing execution to the designated subdomain handler.
"""

import asyncio
import concurrent.futures
from typing import Any, Dict, Optional
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from src.agents.sales.classifier import (
    route_sales_category,
    sales_classifier_node,
)
from src.agents.sales.handlers import (
    account_management_handler,
    contact_management_handler,
    deal_management_handler,
    general_sales_handler,
    lead_management_handler,
    opportunity_management_handler,
)
from src.agents.sales.state import (
    SalesAgentState,
    create_initial_sales_state,
)
from src.crm.services import (
    AccountService,
    ContactService,
    DealService,
    LeadService,
    OpportunityService,
)
from src.database.connection import DatabaseManager
from src.providers.router import ModelRouter


def create_sales_agent_graph() -> CompiledStateGraph:
    r"""Construct, connect, and compile the Sales Domain Agent LangGraph.

    Topology:
                    START
                      |
                      v
             sales_classifier_node
                      |
            [conditional routing]
          /     /          \     \
         v     v            v     v
       lead opportunity   deal  general
         \     \            /     /
          \_____\__________/_____/
                     |
                     v
                    END

    Returns:
        CompiledStateGraph for sales subdomain routing and execution.
    """
    builder = StateGraph(SalesAgentState)

    # Register classification node
    builder.add_node("classifier", sales_classifier_node)

    # Register subdomain handlers
    builder.add_node("lead_handler", lead_management_handler)
    builder.add_node("contact_handler", contact_management_handler)
    builder.add_node("account_handler", account_management_handler)
    builder.add_node("opportunity_handler", opportunity_management_handler)
    builder.add_node("deal_handler", deal_management_handler)
    builder.add_node("general_handler", general_sales_handler)

    # Entry edge
    builder.add_edge(START, "classifier")

    # Conditional branching
    builder.add_conditional_edges(
        "classifier",
        route_sales_category,
        {
            "lead_management": "lead_handler",
            "contact_management": "contact_handler",
            "account_management": "account_handler",
            "opportunity_management": "opportunity_handler",
            "deal_management": "deal_handler",
            "general_sales": "general_handler",
        },
    )

    # All branches route to END
    builder.add_edge("lead_handler", END)
    builder.add_edge("contact_handler", END)
    builder.add_edge("account_handler", END)
    builder.add_edge("opportunity_handler", END)
    builder.add_edge("deal_handler", END)
    builder.add_edge("general_handler", END)

    return builder.compile()


class SalesDomainAgent:
    """High-level domain agent coordinator for all sales operations."""

    def __init__(
        self,
        graph: Optional[CompiledStateGraph] = None,
        db: Optional[DatabaseManager] = None,
        router: Optional[ModelRouter] = None,
    ) -> None:
        """Initialize the SalesDomainAgent with an optional compiled graph, database, and router."""
        self._graph = graph or create_sales_agent_graph()
        self._db = db
        self._router = router

    @property
    def graph(self) -> CompiledStateGraph:
        """Access the underlying compiled LangGraph."""
        return self._graph

    @property
    def db(self) -> Optional[DatabaseManager]:
        """Access the database manager if configured."""
        return self._db

    @property
    def router(self) -> Optional[ModelRouter]:
        """Access the configured ModelRouter, if any."""
        return self._router

    @property
    def lead_service(self) -> Optional[LeadService]:
        """Access the LeadService if db is configured."""
        return LeadService(self._db) if self._db else None

    @property
    def account_service(self) -> Optional[AccountService]:
        """Access the AccountService if db is configured."""
        return AccountService(self._db) if self._db else None

    @property
    def contact_service(self) -> Optional[ContactService]:
        """Access the ContactService if db is configured."""
        return ContactService(self._db) if self._db else None

    @property
    def opportunity_service(self) -> Optional[OpportunityService]:
        """Access the OpportunityService if db is configured."""
        return OpportunityService(self._db) if self._db else None

    @property
    def deal_service(self) -> Optional[DealService]:
        """Access the DealService if db is configured."""
        return DealService(self._db) if self._db else None

    def _prepare_payload(
        self, input_payload: Optional[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """Inject database reference and router into payload if available."""
        payload = dict(input_payload or {})
        if self._db is not None:
            if "_db" not in payload:
                payload["_db"] = self._db
            if "db_url" not in payload:
                payload["db_url"] = self._db.database_url
        if self._router is not None and "_router" not in payload:
            payload["_router"] = self._router
        return payload

    def execute(
        self,
        task_id: str,
        task_type: str,
        input_payload: Optional[Dict[str, Any]] = None,
    ) -> SalesAgentState:
        """Synchronously execute sales task processing.

        Args:
            task_id: Unique task identifier.
            task_type: Specific sales task type or action.
            input_payload: Optional payload dictionary.

        Returns:
            Final SalesAgentState.
        """
        payload = self._prepare_payload(input_payload)
        initial_state = create_initial_sales_state(
            task_id=task_id,
            task_type=task_type,
            input_payload=payload,
        )
        try:
            return self._graph.invoke(initial_state)
        except TypeError as exc:
            # LangGraph raises TypeError when invoke() is called on an async node.
            # Fall back to running ainvoke() in an event loop.
            if "No synchronous function provided" in str(exc) or "async API" in str(exc):
                try:
                    loop = asyncio.get_running_loop()
                except RuntimeError:
                    loop = None

                if loop and loop.is_running():
                    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                        return pool.submit(asyncio.run, self._graph.ainvoke(initial_state)).result()
                else:
                    return asyncio.run(self._graph.ainvoke(initial_state))
            raise

    async def aexecute(
        self,
        task_id: str,
        task_type: str,
        input_payload: Optional[Dict[str, Any]] = None,
    ) -> SalesAgentState:
        """Asynchronously execute sales task processing.

        Args:
            task_id: Unique task identifier.
            task_type: Specific sales task type or action.
            input_payload: Optional payload dictionary.

        Returns:
            Final SalesAgentState after asynchronous execution.
        """
        payload = self._prepare_payload(input_payload)
        initial_state = create_initial_sales_state(
            task_id=task_id,
            task_type=task_type,
            input_payload=payload,
        )
        return await self._graph.ainvoke(initial_state)

