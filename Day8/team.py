
import re
import logging
from typing import TypedDict, Literal

from pydantic import BaseModel, Field

from langgraph.graph import StateGraph, START, END
from langgraph.types import interrupt
from langgraph.checkpoint.memory import MemorySaver

from Day8.tools import llm

from Day8.agents import (
    support_agent,
    finance_agent,
    operations_agent,
    Transaction,
)


# --------------------------------------------------
# Logging setup
# --------------------------------------------------

log = logging.getLogger("FinMate")


# --------------------------------------------------
# 1. Shared State
# --------------------------------------------------

class TeamState(TypedDict, total=False):
    message: str
    reply: str
    order: dict
    approved: bool
    done: list
    next: str


# --------------------------------------------------
# 2. Supervisor Decision Structure
# --------------------------------------------------

class Decision(BaseModel):
    next: Literal[
        "support",
        "finance",
        "transaction",
        "FINISH"
    ]
    reason: str = Field(description="One short reason")


decider = llm.with_structured_output(Decision)


# --------------------------------------------------
# 3. Supervisor
# --------------------------------------------------


def supervisor(state: TeamState):

    done = state.get("done", [])

    if "operations" in done or "decline" in done:
        log.info("Supervisor: Transaction workflow completed")
        return {"next": "FINISH"}

    if "support" in done or "finance" in done:
        log.info("Supervisor: Agent task completed")
        return {"next": "FINISH"}

    prompt = f"""
    You are the supervisor of FinMate AI.

    User message: {state.get("message", "")}

    Available agents:
    1. support: General questions and collecting information.
    2. finance: Income, expense, profit and financial analysis.
    3. transaction: Recording a new income or expense transaction.

    Completed agents: {done}

    Select the most suitable next agent.
    If the request is already handled, select FINISH.
    """

    decision = decider.invoke(prompt)

    log.info(
        "Supervisor selected: %s | Reason: %s",
        decision.next,
        decision.reason
    )

    return {"next": decision.next}

# --------------------------------------------------
# 4. Support Agent Node
# --------------------------------------------------

def support_node(state: TeamState):

    log.info("Customer Support Agent started")

    result = support_agent.invoke({
        "messages": [
            {"role": "user", "content": state["message"]}
        ]
    })

    reply = result["messages"][-1].content

    log.info("Customer Support Agent completed")

    return {
        "reply": reply,
        "done": state.get("done", []) + ["support"]
    }


# --------------------------------------------------
# 5. Finance Agent Node
# --------------------------------------------------

def finance_node(state: TeamState):

    log.info("Finance Analyst Agent started")

    result = finance_agent.invoke({
        "messages": [
            {"role": "user", "content": state["message"]}
        ]
    })

    reply = result["messages"][-1].content

    log.info("Finance Analyst Agent completed")

    return {
        "reply": reply,
        "done": state.get("done", []) + ["finance"]
    }


# --------------------------------------------------
# 6. Transaction Agent Node
# --------------------------------------------------

def transaction_node(state: TeamState):

    log.info("Transaction Operations Agent started")

    message = state["message"]

    # Extract transaction type
    tx_type = None

    if re.search(r"\bincome\b", message, re.IGNORECASE):
        tx_type = "income"

    elif re.search(r"\bexpense\b", message, re.IGNORECASE):
        tx_type = "expense"

    # Extract amount
    amount_match = re.search(
        r"(?:₹|rs\.?\s*)?([\d,]+(?:\.\d{1,2})?)\s*(?:rupees)?",
        message,
        re.IGNORECASE
    )

    # Extract category
    category_match = re.search(
        r"(?:category\s*:\s*|in\s+the\s+)([A-Za-z][A-Za-z &-]*?)(?:\s+category\b|[.\n]|$)",
        message,
        re.IGNORECASE
    )

    # Extract description
    description_match = re.search(
        r"description\s*:\s*(.+)",
        message,
        re.IGNORECASE
    )

    # Extract date
    date_match = re.search(
        r"date\s*:\s*(\d{4}-\d{2}-\d{2})",
        message,
        re.IGNORECASE
    )

    # Check for missing information
    if not all([
        tx_type,
        amount_match,
        category_match,
        description_match,
        date_match
    ]):

        log.warning("Transaction details are incomplete")

        return {
            "reply": (
                "Please provide all details: transaction type, "
                "amount, category, description and date "
                "(YYYY-MM-DD)."
            )
        }

    tx = {
        "type": tx_type,
        "amount": float(amount_match.group(1).replace(",", "")),
        "category": category_match.group(1).strip(),
        "description": description_match.group(1).strip(),
        "date": date_match.group(1)
    }

    try:

        transaction = Transaction(**tx)

        log.info("Transaction details validated successfully")

        return {
            "order": transaction.model_dump()
        }

    except Exception as e:

        log.error("Transaction validation failed: %s", str(e))

        return {
            "reply": "Invalid transaction details. Please check them."
        }


# --------------------------------------------------
# 7. Owner Approval Node
# --------------------------------------------------

def owner_approval(state: TeamState):

    log.info("Waiting for owner approval")

    decision = interrupt({
        "message": "Please approve this transaction:",
        "transaction": state["order"]
    })

    approved = bool(decision)

    log.info(
        "Owner approval decision: %s",
        "Approved" if approved else "Declined"
    )

    return {"approved": approved}


# --------------------------------------------------
# 8. Operations Node
# --------------------------------------------------

def operations_node(state: TeamState):

    log.info("Operations Agent processing approved transaction")

    reply = operations_agent(
        state["order"],
        state.get("approved", False)
    )

    log.info("Operations Agent completed")

    return {
        "reply": reply,
        "done": state.get("done", []) + ["operations"]
    }


# --------------------------------------------------
# 9. Decline Node
# --------------------------------------------------

def decline_node(state: TeamState):

    log.info("Transaction declined. Nothing was saved.")

    return {
        "reply": "Transaction declined. Nothing was saved.",
        "done": state.get("done", []) + ["decline"]
    }


# --------------------------------------------------
# 10. Routing Functions
# --------------------------------------------------

def route_supervisor(state: TeamState):

    return state["next"]


def route_transaction(state: TeamState):

    if "order" in state:
        log.info("Routing transaction to owner approval")
        return "owner_approval"

    log.info("Transaction details missing. Ending workflow")
    return END


def route_approval(state: TeamState):

    if state.get("approved"):
        log.info("Owner approved. Routing to operations")
        return "operations"

    log.info("Owner declined. Routing to decline")
    return "decline"


# --------------------------------------------------
# 11. Build the Graph
# --------------------------------------------------

def build_graph():

    log.info("Building FinMate multi-agent graph")

    workflow = StateGraph(TeamState)

    workflow.add_node("supervisor", supervisor)
    workflow.add_node("support", support_node)
    workflow.add_node("finance", finance_node)
    workflow.add_node("transaction", transaction_node)
    workflow.add_node("owner_approval", owner_approval)
    workflow.add_node("operations", operations_node)
    workflow.add_node("decline", decline_node)

    workflow.add_edge(START, "supervisor")

    workflow.add_conditional_edges(
        "supervisor",
        route_supervisor,
        {
            "support": "support",
            "finance": "finance",
            "transaction": "transaction",
            "FINISH": END
        }
    )

    workflow.add_edge("support", "supervisor")
    workflow.add_edge("finance", "supervisor")

    workflow.add_conditional_edges(
        "transaction",
        route_transaction,
        {
            "owner_approval": "owner_approval",
            END: END
        }
    )

    workflow.add_conditional_edges(
        "owner_approval",
        route_approval,
        {
            "operations": "operations",
            "decline": "decline"
        }
    )

    workflow.add_edge("operations", "supervisor")
    workflow.add_edge("decline", "supervisor")

    checkpointer = MemorySaver()

    log.info("FinMate multi-agent graph compiled")

    return workflow.compile(checkpointer=checkpointer)


graph = build_graph()
