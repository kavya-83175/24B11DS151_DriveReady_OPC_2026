import logging
from pathlib import Path
from typing import TypedDict

from dotenv import load_dotenv
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from Day9.agents import (
    analysis_agent,
    operations_agent,
    prepare_transaction,
    support_agent,
    supervisor,
)


PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")

log = logging.getLogger("FinMate")


class TeamState(TypedDict, total=False):
    message: str
    reply: str
    order: dict
    approved: bool
    done: list[str]
    next: str
    resume_pending: bool


def _start_route(state: TeamState) -> str:
    """Recreate an approval interrupt after bot restart from persisted metadata."""
    if state.get("resume_pending"):
        if not state.get("order"):
            raise ValueError("A pending approval must include transaction details.")
        return "owner_approval"
    return "supervisor"


def _support_node(state: TeamState) -> dict:
    result = support_agent.invoke(
        {"messages": [{"role": "user", "content": state["message"]}]}
    )
    return {
        "reply": result["messages"][-1].content,
        "done": state.get("done", []) + ["support"],
    }


def _analysis_node(state: TeamState) -> dict:
    result = analysis_agent.invoke(
        {"messages": [{"role": "user", "content": state["message"]}]}
    )
    return {
        "reply": result["messages"][-1].content,
        "done": state.get("done", []) + ["analysis"],
    }


def _transaction_node(state: TeamState) -> dict:
    extraction = prepare_transaction(state["message"])
    if extraction.transaction is None:
        missing = ", ".join(extraction.missing_fields)
        reply = extraction.clarification or (
            f"Please provide the missing transaction details: {missing}."
            if missing
            else "Please provide the missing transaction details."
        )
        return {"reply": reply}

    log.info("Transaction details prepared for owner approval.")
    return {"order": extraction.transaction.model_dump()}


def _owner_approval_node(state: TeamState) -> dict:
    decision = interrupt(
        {
            "message": "Please approve or decline this transaction.",
            "transaction": state["order"],
        }
    )
    if not isinstance(decision, bool):
        raise ValueError("Approval decision must be a boolean.")

    log.info("Owner approval decision received.")
    return {"approved": decision}


def _operations_node(state: TeamState) -> dict:
    reply = operations_agent(state["order"], state.get("approved", False))
    return {
        "reply": reply,
        "done": state.get("done", []) + ["operations"],
    }


def _decline_node(state: TeamState) -> dict:
    return {
        "reply": "Transaction declined. Nothing was saved or emailed.",
        "done": state.get("done", []) + ["decline"],
    }


def _route_supervisor(state: TeamState) -> str:
    return state["next"]


def _route_transaction(state: TeamState) -> str:
    return "owner_approval" if state.get("order") else END


def _route_approval(state: TeamState) -> str:
    return "operations" if state.get("approved") is True else "decline"


def build_graph():
    workflow = StateGraph(TeamState)
    workflow.add_node("supervisor", supervisor)
    workflow.add_node("support", _support_node)
    workflow.add_node("analysis", _analysis_node)
    workflow.add_node("transaction", _transaction_node)
    workflow.add_node("owner_approval", _owner_approval_node)
    workflow.add_node("operations", _operations_node)
    workflow.add_node("decline", _decline_node)

    workflow.add_conditional_edges(
        START,
        _start_route,
        {"supervisor": "supervisor", "owner_approval": "owner_approval"},
    )
    workflow.add_conditional_edges(
        "supervisor",
        _route_supervisor,
        {
            "support": "support",
            "analysis": "analysis",
            "transaction": "transaction",
            "FINISH": END,
        },
    )
    workflow.add_edge("support", "supervisor")
    workflow.add_edge("analysis", "supervisor")
    workflow.add_conditional_edges(
        "transaction",
        _route_transaction,
        {"owner_approval": "owner_approval", END: END},
    )
    workflow.add_conditional_edges(
        "owner_approval",
        _route_approval,
        {"operations": "operations", "decline": "decline"},
    )
    workflow.add_edge("operations", "supervisor")
    workflow.add_edge("decline", "supervisor")

    return workflow.compile(checkpointer=MemorySaver())


graph = build_graph()


def make_config(thread_id: str) -> dict:
    return {
        "configurable": {"thread_id": thread_id},
        "recursion_limit": 15,
    }


def run_team(message: str, thread_id: str) -> dict:
    return graph.invoke(
        {"message": message, "done": []},
        make_config(thread_id),
    )


def restore_pending_approval(
    message: str,
    transaction: dict,
    thread_id: str,
) -> dict:
    """Recreate a pending interrupt from metadata persisted by the Telegram bot."""
    return graph.invoke(
        {
            "message": message,
            "order": transaction,
            "done": [],
            "resume_pending": True,
        },
        make_config(thread_id),
    )


def resume_approval(thread_id: str, approved: bool) -> dict:
    if not isinstance(approved, bool):
        raise ValueError("Approval decision must be a boolean.")
    return graph.invoke(
        Command(resume=approved),
        make_config(thread_id),
    )
