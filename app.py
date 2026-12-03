import uuid
from langgraph.types import Command
from graph import graph

while True:
    msg = input("\nFinMate User (or 'quit'): ").strip()
    if msg.lower() == "quit":
        break

    config = {"configurable": {"thread_id": str(uuid.uuid4())}}

    try:
        result = graph.invoke({"message": msg}, config)
        if "__interrupt__" in result:
            tx = result["__interrupt__"][0].value["transaction"]
            print(
                f"APPROVE? {tx['type'].upper()} · ₹{tx['amount']:,.2f} · "
                f"{tx['category']} ({tx['description']}) · Date: {tx['date']}"
            )
            answer = input("yes / no: ")
            result = graph.invoke(Command(resume=answer), config)

        print("FinMate:", result["reply"])
    except Exception as e:
        print("FinMate: Please include transaction type (income/expense), amount, category, description, and date.")
        print("   (error:", e, ")")