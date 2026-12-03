
import logging
import uuid

from langgraph.types import Command
from langgraph.errors import GraphRecursionError

from Day8.team import graph


# --------------------------------------------------
# 1. Logging setup
# --------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[
        logging.FileHandler("team.log", encoding="utf-8"),
        logging.StreamHandler()
    ]
)

log = logging.getLogger("FinMate")


# --------------------------------------------------
# 2. Run FinMate AI
# --------------------------------------------------

def run_finmate():

    print("\n================================")
    print("       FINMATE AI")
    print("  Your Personal Finance Assistant")
    print("================================")

    print("\nType 'exit' to stop.\n")

    while True:

        message = input("\nYou: ").strip()

        if message.lower() == "exit":
            print("FinMate AI: Goodbye!")
            break

        if not message:
            continue

        # Unique ID for each conversation
        config = {
            "configurable": {
                "thread_id": str(uuid.uuid4())
            },
            "recursion_limit": 15
        }

        try:

            log.info("New user request received")

            result = graph.invoke(
                {
                    "message": message,
                    "done": []
                },
                config
            )

            # --------------------------------------------------
            # 3. Owner approval handling
            # --------------------------------------------------

            while result.get("__interrupt__"):

                for interruption in result["__interrupt__"]:

                    details = interruption.value

                    print("\n========== OWNER APPROVAL ==========")
                    print("Transaction details:")

                    for key, value in details["transaction"].items():
                        print(f"{key}: {value}")

                    answer = input(
                        "\nDo you approve this transaction? (yes/no): "
                    ).strip().lower()

                    approved = answer in ["yes", "y"]

                    log.info(
                        "Owner approval decision: %s",
                        "Approved" if approved else "Declined"
                    )

                    # Resume the paused graph
                    result = graph.invoke(
                        Command(resume=approved),
                        config
                    )

            # --------------------------------------------------
            # 4. Display final response
            # --------------------------------------------------

            print("\nFinMate AI:", result.get(
                "reply",
                "Your request has been processed."
            ))

        except GraphRecursionError:

            log.error("Graph recursion limit reached")

            print(
                "\nFinMate AI: Sorry, something took longer "
                "than expected. Please try again."
            )

        except Exception as e:

            log.exception("Unexpected application error")

            print("\nFinMate AI: Something went wrong.")
            print("Error:", e)


# --------------------------------------------------
# 5. Application entry point
# --------------------------------------------------

if __name__ == "__main__":
    run_finmate()
