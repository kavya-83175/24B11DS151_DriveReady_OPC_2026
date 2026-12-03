
from typing import Literal
from pydantic import BaseModel, Field
from langchain.agents import create_agent

from Day8.tools import (
    llm,
    get_financial_summary,
    get_recent_transactions,
    save_transaction,
)


# --------------------------------------------------
# 1. Transaction data structure
# --------------------------------------------------

class Transaction(BaseModel):
    type: Literal["income", "expense"]
    amount: float = Field(gt=0)
    category: str
    description: str
    date: str


# --------------------------------------------------
# 2. Customer Support Agent
# --------------------------------------------------

support_agent = create_agent(
    model=llm,
    tools=[],
    system_prompt="""
    You are FinMate AI's Customer Support Agent.

    Your responsibilities:
    - Answer general questions about FinMate.
    - Help users understand how to record transactions.
    - Collect missing transaction information.
    - Never save transactions.
    - Never invent financial information.

    If a user wants to record a transaction, collect:
    type, amount, category, description and date.

    Keep your answers simple and friendly.
    """
)


# --------------------------------------------------
# 3. Finance Analyst Agent
# --------------------------------------------------

finance_agent = create_agent(
    model=llm,
    tools=[
        get_financial_summary,
        get_recent_transactions,
    ],
    system_prompt="""
    You are FinMate AI's Finance Analyst.

    Your responsibilities:
    - Answer questions about income and expenses.
    - Calculate and explain profit using financial tools.
    - Retrieve recent transactions when needed.
    - Never invent financial figures.
    - Use only the results returned by financial tools.

    Explain financial information in simple language.
    """
)


# --------------------------------------------------
# 4. Transaction Operations Agent
# --------------------------------------------------

def operations_agent(tx: dict, approved: bool) -> str:
    """
    Save a transaction only after explicit owner approval.
    """

    if not approved:
        return "Transaction was not approved. Nothing was saved."

    transaction = Transaction(**tx)

    return save_transaction(transaction.model_dump())
