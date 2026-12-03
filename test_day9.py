import json
import os
import tempfile
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from Day9 import agents, bot, team, tools


TRANSACTION = {
    "type": "expense",
    "amount": 1200.0,
    "category": "Inventory",
    "description": "Stock",
    "date": "2026-12-03",
    "payment_method": "Cash",
}


class FakeWorksheet:
    def __init__(self):
        self.rows = []

    def get_all_values(self):
        return self.rows

    def append_row(self, row, value_input_option=None):
        self.rows.append(row)

    def get_all_records(self):
        return [
            dict(zip(tools.SHEET_COLUMNS, row))
            for row in self.rows[1:]
        ]


class ToolTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        data_dir = Path(self.temp_dir.name)
        self.data_patch = patch.object(tools, "DATA_DIR", data_dir)
        self.csv_patch = patch.object(
            tools, "CSV_PATH", data_dir / "transactions.csv"
        )
        self.data_patch.start()
        self.csv_patch.start()
        self.addCleanup(self.data_patch.stop)
        self.addCleanup(self.csv_patch.stop)

    def test_sheets_failure_saves_and_reads_csv_with_sheet_columns(self):
        with patch.object(tools, "_get_worksheet", side_effect=OSError):
            result = tools.save_transaction(TRANSACTION)
            records = tools.get_transactions()

        self.assertEqual(result, "Transaction saved to CSV.")
        self.assertEqual(records[0]["Type"], "expense")
        self.assertEqual(list(records[0]), tools.SHEET_COLUMNS)

    def test_sheets_save_writes_header_and_transaction(self):
        worksheet = FakeWorksheet()
        with patch.object(tools, "_get_worksheet", return_value=worksheet):
            result = tools.save_transaction(TRANSACTION)

        self.assertEqual(result, "Transaction saved to Google Sheets.")
        self.assertEqual(worksheet.rows[0], tools.SHEET_COLUMNS)
        self.assertEqual(len(worksheet.rows), 2)

    def test_invalid_transaction_is_rejected(self):
        invalid = dict(TRANSACTION, amount=0)
        with self.assertRaises(ValueError):
            tools.save_transaction(invalid)

    def test_gmail_failure_is_reported_without_exposing_credentials(self):
        environment = {
            "GMAIL_ADDRESS": "sender@example.invalid",
            "GMAIL_APP_PASSWORD": "test-only-password",
        }
        with patch.dict(os.environ, environment), patch.object(
            tools.smtplib, "SMTP", side_effect=OSError
        ):
            with self.assertRaisesRegex(RuntimeError, "Email could not be sent"):
                tools.send_email("owner@example.invalid", "Test", "Test body")


class AgentAndGraphTests(unittest.TestCase):
    def test_income_and_expense_are_saved_only_after_approval(self):
        transactions = [
            agents.Transaction(
                type="income",
                amount=5000,
                category="Sales",
                description="Daily sales",
                date="2026-12-03",
            ),
            agents.Transaction(**TRANSACTION),
        ]

        for transaction in transactions:
            with self.subTest(transaction_type=transaction.type):
                thread_id = str(uuid.uuid4())
                extraction = agents.TransactionExtraction(transaction=transaction)
                with (
                    patch.object(
                        team,
                        "supervisor",
                        return_value={"next": "transaction"},
                    ),
                    patch.object(
                        team,
                        "prepare_transaction",
                        return_value=extraction,
                    ),
                    patch.object(
                        team,
                        "operations_agent",
                        return_value="Saved",
                    ) as operations,
                ):
                    graph = team.build_graph()
                    with patch.object(team, "graph", graph):
                        pending = team.run_team(
                            f"Record {transaction.type}",
                            thread_id,
                        )
                        self.assertTrue(pending.get("__interrupt__"))
                        self.assertEqual(
                            pending["__interrupt__"][0].value["transaction"],
                            transaction.model_dump(),
                        )
                        result = team.resume_approval(thread_id, True)

                operations.assert_called_once_with(
                    transaction.model_dump(),
                    True,
                )
                self.assertEqual(result["reply"], "Saved")

    def test_decline_does_not_run_operations(self):
        thread_id = str(uuid.uuid4())
        graph = team.build_graph()
        with patch.object(team, "graph", graph), patch.object(
            team, "operations_agent"
        ) as operations:
            pending = team.restore_pending_approval(
                "Record stock purchase",
                TRANSACTION,
                thread_id,
            )
            self.assertTrue(pending.get("__interrupt__"))
            result = team.resume_approval(thread_id, False)

        self.assertIn("declined", result["reply"].lower())
        operations.assert_not_called()

    def test_financial_summary_uses_saved_records(self):
        records = [
            dict(TRANSACTION, **{"Type": "income", "Amount": 0.1}),
            dict(TRANSACTION, **{"Type": "expense", "Amount": 0.03}),
        ]
        with patch.object(agents, "get_transactions", return_value=records):
            summary = agents.get_financial_summary.invoke({})

        self.assertIn("Total income: Rs.0.10", summary)
        self.assertIn("Total expenses: Rs.0.03", summary)
        self.assertIn("Profit: Rs.0.07", summary)


class TelegramTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addAsyncCleanup(self._cleanup_temp)
        self.path_patch = patch.object(
            bot,
            "PENDING_PATH",
            Path(self.temp_dir.name) / "pending_approvals.json",
        )
        self.env_patch = patch.dict(os.environ, {"OWNER_CHAT_ID": "900"})
        self.path_patch.start()
        self.env_patch.start()
        self.addCleanup(self.path_patch.stop)
        self.addCleanup(self.env_patch.stop)

    async def _cleanup_temp(self):
        self.temp_dir.cleanup()

    async def test_start_myid_and_menu(self):
        start_message = SimpleNamespace(reply_text=AsyncMock())
        await bot.start(
            SimpleNamespace(effective_message=start_message),
            None,
        )
        self.assertIn(
            "Welcome to FinMate",
            start_message.reply_text.await_args.args[0],
        )

        id_message = SimpleNamespace(reply_text=AsyncMock())
        await bot.myid(
            SimpleNamespace(
                effective_message=id_message,
                effective_chat=SimpleNamespace(id=321),
            ),
            None,
        )
        self.assertIn("321", id_message.reply_text.await_args.args[0])

        menu_message = SimpleNamespace(reply_text=AsyncMock())
        await bot.menu(
            SimpleNamespace(effective_message=menu_message),
            None,
        )
        self.assertIn(
            "FinMate capabilities",
            menu_message.reply_text.await_args.args[0],
        )

    async def test_normal_message_is_forwarded_to_the_graph(self):
        message = SimpleNamespace(
            text="Show my total income",
            reply_text=AsyncMock(),
        )
        update = SimpleNamespace(
            effective_message=message,
            effective_chat=SimpleNamespace(id=321),
            effective_user=SimpleNamespace(id=321),
        )
        with patch.object(
            bot,
            "run_team",
            return_value={"reply": "Total income: Rs.5,000.00"},
        ) as run_graph:
            await bot.handle_message(update, None)

        run_graph.assert_called_once()
        self.assertIn(
            "Total income",
            message.reply_text.await_args.args[0],
        )

    async def test_unauthorized_user_cannot_approve(self):
        thread_id = "unauthorized-request"
        bot._store_pending(
            thread_id,
            {
                "thread_id": thread_id,
                "origin_chat_id": 321,
                "message": "Record stock",
                "transaction": TRANSACTION,
                "status": "pending",
            },
        )
        query = SimpleNamespace(
            data=f"approve:{thread_id}",
            message=SimpleNamespace(chat=SimpleNamespace(id=111)),
            from_user=SimpleNamespace(id=111),
            answer=AsyncMock(),
        )
        with patch.object(bot, "resume_approval") as resume:
            await bot.handle_approval(
                SimpleNamespace(callback_query=query),
                SimpleNamespace(bot=SimpleNamespace(send_message=AsyncMock())),
            )

        resume.assert_not_called()
        record = json.loads(bot.PENDING_PATH.read_text(encoding="utf-8"))[thread_id]
        self.assertEqual(record["status"], "pending")

    async def test_decline_and_duplicate_callback_are_safe(self):
        thread_id = "decline-request"
        bot._store_pending(
            thread_id,
            {
                "thread_id": thread_id,
                "origin_chat_id": 321,
                "message": "Record stock",
                "transaction": TRANSACTION,
                "status": "pending",
            },
        )
        query = SimpleNamespace(
            data=f"decline:{thread_id}",
            message=SimpleNamespace(chat=SimpleNamespace(id=900)),
            from_user=SimpleNamespace(id=900),
            answer=AsyncMock(),
            edit_message_reply_markup=AsyncMock(),
        )
        final_message = AsyncMock()
        context = SimpleNamespace(bot=SimpleNamespace(send_message=final_message))
        with patch.object(
            bot,
            "resume_approval",
            return_value={"reply": "Transaction declined."},
        ) as resume:
            update = SimpleNamespace(callback_query=query)
            await bot.handle_approval(update, context)
            await bot.handle_approval(update, context)

        resume.assert_called_once_with(thread_id, False)
        self.assertEqual(final_message.await_count, 1)
        self.assertEqual(
            final_message.await_args.kwargs["chat_id"],
            321,
        )

    async def test_pending_approval_is_rehydrated_after_restart(self):
        thread_id = "restart-request"
        bot._store_pending(
            thread_id,
            {
                "thread_id": thread_id,
                "origin_chat_id": 321,
                "message": "Record stock",
                "transaction": TRANSACTION,
                "status": "pending",
            },
        )
        restored_interrupt = SimpleNamespace(value={"transaction": TRANSACTION})
        owner_message = AsyncMock(return_value=SimpleNamespace(message_id=55))
        application = SimpleNamespace(
            bot=SimpleNamespace(send_message=owner_message)
        )
        with patch.object(
            bot,
            "restore_pending_approval",
            return_value={"__interrupt__": [restored_interrupt]},
        ):
            await bot.on_startup(application)

        self.assertEqual(owner_message.await_count, 1)
        self.assertEqual(owner_message.await_args.kwargs["chat_id"], 900)
        stored = json.loads(bot.PENDING_PATH.read_text(encoding="utf-8"))
        self.assertEqual(stored[thread_id]["status"], "pending")
        self.assertEqual(stored[thread_id]["owner_message_id"], 55)


if __name__ == "__main__":
    unittest.main()
