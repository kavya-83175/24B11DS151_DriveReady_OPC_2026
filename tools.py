
import csv
import os
from pathlib import Path
from datetime import date

from dotenv import load_dotenv
from langchain_groq import ChatGroq
from langchain_core.tools import tool


# --------------------------------------------------
# 1. Project paths and environment setup
# --------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
CSV_PATH = DATA_DIR / "transactions.csv"

# Load .env from the main project folder
ENV_PATH = BASE_DIR.parent / ".env"
load_dotenv(ENV_PATH)


# --------------------------------------------------
# 2. Initialize Groq LLM
# --------------------------------------------------

llm = ChatGroq(
    model="openai/gpt-oss-120b",
    temperature=0.2,
    max_retries=3,
)


# --------------------------------------------------
# 3. Save transaction
# --------------------------------------------------

def save_transaction(tx: dict) -> str:
    """Save a transaction after owner approval."""

    required_fields = [
        "type", "amount", "category", "description", "date"
    ]

    if not all(field in tx for field in required_fields):
        raise ValueError("Transaction is missing required fields.")

    if tx["type"] not in ["income", "expense"]:
        raise ValueError("Transaction type must be income or expense.")

    amount = float(tx["amount"])

    if amount <= 0:
        raise ValueError("Amount must be greater than zero.")

    DATA_DIR.mkdir(parents=True, exist_ok=True)

    is_new = not CSV_PATH.exists()

    with open(CSV_PATH, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=required_fields
        )

        if is_new:
            writer.writeheader()

        writer.writerow({
            "type": tx["type"],
            "amount": amount,
            "category": tx["category"],
            "description": tx["description"],
            "date": tx["date"],
        })

    return "Transaction saved successfully."


# --------------------------------------------------
# 4. Read transactions
# --------------------------------------------------

def read_transactions():
    """Read all transactions from the CSV file."""

    if not CSV_PATH.exists():
        return []

    with open(CSV_PATH, "r", newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


# --------------------------------------------------
# 5. Financial summary tool
# --------------------------------------------------

@tool
def get_financial_summary() -> str:
    """Calculate total income, expenses and profit from saved transactions."""

    transactions = read_transactions()

    income = 0.0
    expenses = 0.0

    for tx in transactions:
        amount = float(tx["amount"])

        if tx["type"] == "income":
            income += amount
        elif tx["type"] == "expense":
            expenses += amount

    profit = income - expenses

    return (
        f"Total income: ₹{income:.2f}\n"
        f"Total expenses: ₹{expenses:.2f}\n"
        f"Net profit: ₹{profit:.2f}"
    )


# --------------------------------------------------
# 6. Recent transactions tool
# --------------------------------------------------

@tool
def get_recent_transactions() -> str:
    """Retrieve the five most recent saved transactions."""

    transactions = read_transactions()

    if not transactions:
        return "No transactions have been recorded yet."

    recent = transactions[-5:]

    return "\n".join(
        f"{tx['date']} | {tx['type']} | "
        f"{tx['category']} | ₹{tx['amount']} | "
        f"{tx['description']}"
        for tx in reversed(recent)
    )
