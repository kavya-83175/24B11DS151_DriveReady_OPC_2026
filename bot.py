
import asyncio
import json
import logging
import os
import threading
import uuid
from pathlib import Path

from dotenv import load_dotenv
from langgraph.errors import GraphRecursionError
from telegram import Update
from telegram.error import TelegramError
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)


BASE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BASE_DIR.parent
PENDING_PATH = BASE_DIR / "data" / "pending_approvals.json"
load_dotenv(PROJECT_ROOT / ".env")

from Day9.team import restore_pending_approval, resume_approval, run_team

log = logging.getLogger("FinMate")
_pending_lock = threading.RLock()


def _owner_chat_id() -> int:
    value = os.getenv("OWNER_CHAT_ID", "").strip()
    if not value:
        raise RuntimeError("OWNER_CHAT_ID is not configured.")
    try:
        return int(value)
    except ValueError:
        raise RuntimeError("OWNER_CHAT_ID must be a numeric Telegram chat ID.") from None


def _load_pending() -> dict:
    if not PENDING_PATH.exists():
        return {}
    try:
        with PENDING_PATH.open("r", encoding="utf-8") as pending_file:
            records = json.load(pending_file)
    except (OSError, json.JSONDecodeError) as exc:
        log.error("Pending approval data could not be read (%s).", type(exc).__name__)
        raise RuntimeError("Pending approval data is unavailable.") from None
    if not isinstance(records, dict):
        raise ValueError("Pending approval data has an invalid format.")
    return records


def _write_pending(records: dict) -> None:
    PENDING_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = PENDING_PATH.with_suffix(".tmp")
    try:
        with temporary_path.open("w", encoding="utf-8") as pending_file:
            json.dump(records, pending_file, ensure_ascii=True, indent=2)
            pending_file.flush()
            os.fsync(pending_file.fileno())
        os.replace(temporary_path, PENDING_PATH)
    except OSError as exc:
        log.error("Pending approval data could not be saved (%s).", type(exc).__name__)
        raise RuntimeError("Pending approval data could not be saved.") from None


def _store_pending(thread_id: str, record: dict) -> None:
    with _pending_lock:
        records = _load_pending()
        if thread_id in records:
            raise ValueError("This approval request already exists.")
        records[thread_id] = record
        _write_pending(records)


def _claim_pending(thread_id: str) -> dict | None:
    """Atomically claim a pending callback so it cannot save twice."""
    with _pending_lock:
        records = _load_pending()
        record = records.get(thread_id)
        if not record or record.get("status") != "pending":
            return None
        record["status"] = "processing"
        records[thread_id] = record
        _write_pending(records)
        return record


def _set_status(thread_id: str, status: str) -> None:
    with _pending_lock:
        records = _load_pending()
        if thread_id not in records:
            raise ValueError("Pending approval request was not found.")
        records[thread_id]["status"] = status
        _write_pending(records)


def _approval_keyboard(thread_id: str):
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup

    return InlineKeyboardMarkup(
        [[
            InlineKeyboardButton("Approve", callback_data=f"approve:{thread_id}"),
            InlineKeyboardButton("Decline", callback_data=f"decline:{thread_id}"),
        ]]
    )


def _transaction_text(transaction: dict) -> str:
    return (
        "FinMate transaction approval requested:\n"
        f"Date: {transaction['date']}\n"
        f"Description: {transaction['description']}\n"
        f"Type: {transaction['type']}\n"
        f"Category: {transaction['category']}\n"
        f"Amount: Rs.{float(transaction['amount']):,.2f}\n"
        f"Payment method: {transaction.get('payment_method', 'Not specified')}"
    )


async def _send_owner_approval(application, thread_id: str, record: dict) -> None:
    message = await application.bot.send_message(
        chat_id=_owner_chat_id(),
        text=_transaction_text(record["transaction"]),
        reply_markup=_approval_keyboard(thread_id),
    )
    with _pending_lock:
        records = _load_pending()
        if thread_id in records:
            records[thread_id]["owner_message_id"] = message.message_id
            _write_pending(records)


async def _reply(update: Update, text: str) -> None:
    message = update.effective_message
    if message is None:
        return
    try:
        await message.reply_text(text)
    except TelegramError as exc:
        log.error("Telegram reply failed (%s).", type(exc).__name__)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _reply(
        update,
        "Welcome to FinMate AI! I can record business income and expenses, "
        "show totals, calculate profit, and list transactions. New transactions "
        "are saved only after the configured owner approves them.",
    )


async def myid(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat = update.effective_chat
    if chat is None:
        return
    await _reply(update, f"Your Telegram Chat ID is: {chat.id}")


async def menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _reply(
        update,
        "FinMate capabilities:\n"
        "- Record income and expenses (owner approval required)\n"
        "- View total income and expenses\n"
        "- Calculate profit\n"
        "- View recent or today's transactions\n\n"
        "Send a message such as 'I received Rs. 5000 from sales today' "
        "or 'Calculate my profit'. Use /start, /myid, or /menu anytime.",
    )


async def handle_message(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    message = update.effective_message
    chat = update.effective_chat
    user = update.effective_user
    if message is None or chat is None or not message.text:
        return

    thread_id = str(uuid.uuid4())
    try:
        result = await asyncio.to_thread(run_team, message.text, thread_id)
    except GraphRecursionError:
        await _reply(
            update,
            "Sorry, that request took longer than expected. Please try again.",
        )
        return
    except Exception as exc:
        log.error("FinMate request failed (%s).", type(exc).__name__)
        await _reply(update, "Sorry, FinMate could not process that request.")
        return

    interruptions = result.get("__interrupt__", ())
    if not interruptions:
        await _reply(
            update,
            result.get("reply", "Your request has been processed."),
        )
        return

    transaction = interruptions[0].value.get("transaction")
    if not isinstance(transaction, dict):
        log.error("Transaction approval interrupt had invalid details.")
        await _reply(update, "The transaction details were invalid; nothing was saved.")
        return

    record = {
        "thread_id": thread_id,
        "origin_chat_id": chat.id,
        "origin_user_id": user.id if user else None,
        "message": message.text,
        "transaction": transaction,
        "status": "pending",
    }
    try:
        _store_pending(thread_id, record)
        await _send_owner_approval(context.application, thread_id, record)
    except (RuntimeError, ValueError, TelegramError) as exc:
        log.error("Owner approval request could not be delivered (%s).", type(exc).__name__)
        await _reply(
            update,
            "The transaction is awaiting owner approval, but the approval request "
            "could not be delivered. Nothing has been saved yet.",
        )
        return

    await _reply(
        update,
        "I sent the transaction to the owner for approval. Nothing is saved until "
        "the owner approves it.",
    )


async def handle_approval(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    query = update.callback_query
    if query is None:
        return

    owner_chat_id = _owner_chat_id()
    callback_chat_id = query.message.chat.id if query.message else None
    # OWNER_CHAT_ID is the owner's private chat ID; both Telegram IDs must match.
    if callback_chat_id != owner_chat_id or query.from_user.id != owner_chat_id:
        await query.answer("Not authorized to approve transactions.", show_alert=True)
        log.warning("Rejected unauthorized transaction approval callback.")
        return

    data = query.data or ""
    try:
        action, thread_id = data.split(":", 1)
    except ValueError:
        await query.answer("Invalid approval request.", show_alert=True)
        return
    if action not in {"approve", "decline"} or not thread_id:
        await query.answer("Invalid approval request.", show_alert=True)
        return

    record = _claim_pending(thread_id)
    if record is None:
        await query.answer("This approval request is no longer pending.", show_alert=True)
        return

    try:
        await query.answer()
    except TelegramError as exc:
        log.error("Approval callback acknowledgement failed (%s).", type(exc).__name__)
    try:
        await query.edit_message_reply_markup(reply_markup=None)
    except TelegramError as exc:
        log.error("Approval button update failed (%s).", type(exc).__name__)

    approved = action == "approve"
    try:
        result = await asyncio.to_thread(resume_approval, thread_id, approved)
    except GraphRecursionError:
        try:
            _set_status(thread_id, "error")
        except (RuntimeError, ValueError) as exc:
            log.error("Approval status update failed (%s).", type(exc).__name__)
        final_reply = "The request took too long to process. Please contact the owner."
    except Exception as exc:
        log.error("Approval processing failed (%s).", type(exc).__name__)
        try:
            _set_status(thread_id, "error")
        except (RuntimeError, ValueError) as status_exc:
            log.error("Approval status update failed (%s).", type(status_exc).__name__)
        final_reply = "The approval could not be processed. Please contact the owner."
    else:
        try:
            _set_status(thread_id, "completed")
        except (RuntimeError, ValueError) as exc:
            log.error("Approval status update failed (%s).", type(exc).__name__)
        final_reply = result.get("reply", "The transaction request has been processed.")

    try:
        await context.bot.send_message(
            chat_id=record["origin_chat_id"],
            text=final_reply,
        )
    except TelegramError as exc:
        log.error("Final Telegram notification failed (%s).", type(exc).__name__)


async def on_startup(application: Application) -> None:
    """Restore pending approval interrupts and notify the owner after restart."""
    records = _load_pending()
    for thread_id, record in records.items():
        if record.get("status") != "pending":
            continue
        try:
            result = await asyncio.to_thread(
                restore_pending_approval,
                record["message"],
                record["transaction"],
                thread_id,
            )
            if not result.get("__interrupt__"):
                log.error("Pending approval checkpoint could not be restored.")
                continue
            await _send_owner_approval(application, thread_id, record)
        except (KeyError, RuntimeError, ValueError, TelegramError) as exc:
            log.error("Pending approval restoration failed (%s).", type(exc).__name__)
        except Exception as exc:
            log.error("Pending approval restoration failed (%s).", type(exc).__name__)


async def on_error(
    update: object,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    error = context.error
    log.error(
        "Unhandled Telegram handler error (%s).",
        type(error).__name__ if error else "unknown",
    )


def main() -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is not configured.")
    _owner_chat_id()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(levelname)s - %(message)s",
        handlers=[
            logging.FileHandler(BASE_DIR / "team.log", encoding="utf-8"),
            logging.StreamHandler(),
        ],
    )

    application = (
        Application.builder()
        .token(token)
        .post_init(on_startup)
        .build()
    )
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("myid", myid))
    application.add_handler(CommandHandler("menu", menu))
    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message)
    )
    application.add_handler(CallbackQueryHandler(handle_approval))
    application.add_error_handler(on_error)

    log.info("FinMate Telegram bot is starting.")
    application.run_polling()


if __name__ == "__main__":
    main()
