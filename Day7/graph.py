from typing import Literal
from typing_extensions import TypedDict
from pydantic import BaseModel, Field
from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import interrupt
from tools import llm, save_transaction


class TransactionDraft(BaseModel):
    """A financial transaction extracted from a user's message."""

    type: Literal["income", "expense"] = Field(
        description="Whether money came in (income/sales) or went out (expense)"
    )
    amount: float = Field(description="Transaction amount in INR", gt=0)
    category: str = Field(
        description="Category such as sales, stock purchase, utilities, rent, or other"
    )
    description: str = Field(description="Short summary of the transaction")
    date: str = Field(description="Date as stated by the user, or 'today'")


class FinMateState(TypedDict, total=False):
    message: str
    transaction: dict
    approved: bool
    reply: str


extractor = llm.with_structured_output(TransactionDraft)


def intake(state: FinMateState) -> dict:
    """Advisory & Intake role: extract and validate a draft transaction."""
    tx = extractor.invoke(state["message"])
    return {"transaction": tx.model_dump()}


def owner_approval(state: FinMateState) -> dict:
    """Pause execution and ask for approval before recording."""
    decision = interrupt(
        {
            "question": "Approve this FinMate AI transaction?",
            "transaction": state["transaction"],
        }
    )
    return {"approved": str(decision).strip().lower() in ("yes", "y")}


def operations(state: FinMateState) -> dict:
    """Operations role: save only after approval and confirm."""
    tx = state["transaction"]
    save_transaction(tx)
    return {
        "reply": (
            f"Recorded {tx['type'].upper()}: ₹{tx['amount']:,.2f} "
            f"({tx['category']} - {tx['description']}) for {tx['date']}."
        )
    }


def decline(state: FinMateState) -> dict:
    """Handle rejected transactions without writing to the ledger."""
    return {"reply": "Not recorded. The transaction was declined."}


def after_approval(state: FinMateState) -> str:
    return "operations" if state["approved"] else "decline"


builder = StateGraph(FinMateState)
builder.add_node("intake", intake)
builder.add_node("owner_approval", owner_approval)
builder.add_node("operations", operations)
builder.add_node("decline", decline)

builder.add_edge(START, "intake")
builder.add_edge("intake", "owner_approval")
builder.add_conditional_edges(
    "owner_approval",
    after_approval,
    {"operations": "operations", "decline": "decline"},
)
builder.add_edge("operations", END)
builder.add_edge("decline", END)

graph = builder.compile(checkpointer=InMemorySaver())