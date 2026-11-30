# FinMate AI – Day 6: LangGraph Chatbot with Tools

## Overview

Implemented a tool-using chatbot for FinMate AI using **LangGraph and Groq LLM**.

The chatbot understands user questions and decides when to call financial tools to perform tasks such as adding transactions, checking profit and viewing recent records.

## Technologies Used

- Python
- Google Colab
- LangGraph – Building chatbot workflows
- LangChain – Connecting LLM with tools
- Groq API – AI response generation
- Google Sheets – Storing financial transactions

## Implementation Steps

1. **Install Libraries:** Installed LangGraph, LangChain and Groq packages.
2. **Connect Groq:** Initialized the Groq LLM using the API key stored in Colab Secrets.
3. **Prepare Tools:** Reused the Day 4 financial tools:
   - `add_transaction`
   - `get_financial_summary`
   - `get_recent_transactions`
4. **Define State:** Created a State class to manage chatbot messages.
5. **Create Graph:** Initialized a LangGraph StateGraph.
6. **Bind Tools:** Connected financial tools with the Groq LLM.
7. **Create Chatbot Node:** Created a function to process user messages.
8. **Create ToolNode:** Used ToolNode to execute the selected financial tools.
9. **Add Connections:** Added conditional edges to decide whether to execute a tool or finish the response.
10. **Compile Graph:** Compiled and visualized the LangGraph workflow.
11. **Test Chatbot:** Tested normal questions and financial tool calling.

## Workflow

```text
          User Input
               |
               v
          Chatbot (LLM)
               |
               v
       Tool Required?
          /       \
        Yes        No
         |          |
         v          |
      ToolNode      |
         |          |
         v          |
    Execute Tool    |
         |          |
         v          |
      Chatbot <-----+
         |
         v
     Final Answer
```

## Financial Tools

| Tool | Purpose |
|---|---|
| `add_transaction` | Adds income or expense records |
| `get_financial_summary` | Calculates income, expenses and profit |
| `get_recent_transactions` | Retrieves recent transactions |

## Example Questions

- What is my total profit?
- Show my recent transactions.
- Add ₹5,000 as today's sales.
- How much did I spend on stock purchases?

## Key Learnings

- Understanding LangGraph architecture.
- Creating and managing chatbot state.
- Connecting LLMs with external tools.
- Using ToolNode and conditional edges.
- Building and visualizing graph workflows.
- Integrating financial tools with an AI chatbot.

## Result

Successfully built a LangGraph-based FinMate AI chatbot that can select and execute financial tools based on user queries and generate responses using Groq LLM.

