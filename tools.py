import csv
import os
from dotenv import load_dotenv
from langchain_groq import ChatGroq

load_dotenv()  # reads GROQ_API_KEY from .env

llm = ChatGroq(
    model="openai/gpt-oss-120b",
    temperature=0.2,
    max_retries=3,
)


def save_transaction(tx: dict, path: str = "data/transactions.csv") -> None:
    """Append one approved FinMate AI transaction to the CSV ledger."""
    os.makedirs("data", exist_ok=True)
    is_new = not os.path.exists(path)
    with open(path, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["type", "amount", "category", "description", "date"],
        )
        if is_new:
            writer.writeheader()
        writer.writerow(tx)