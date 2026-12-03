import csv
import logging
import math
import os
import smtplib
import ssl
from datetime import date
from email.message import EmailMessage
from pathlib import Path
from typing import Any

import gspread
from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BASE_DIR.parent
DATA_DIR = BASE_DIR / "data"
CSV_PATH = DATA_DIR / "transactions.csv"
SHEET_COLUMNS = [
    "Date",
    "Description",
    "Type",
    "Category",
    "Amount",
    "Payment Method",
]

# Day 9 scripts can be run from any working directory.
load_dotenv(PROJECT_ROOT / ".env")

log = logging.getLogger("FinMate")


def _normalize_transaction(transaction: dict[str, Any]) -> dict[str, Any]:
    """Validate input and map it to the shared Sheets/CSV column names."""
    try:
        amount = float(transaction.get("amount", transaction.get("Amount")))
    except (TypeError, ValueError):
        raise ValueError("Transaction amount must be a positive number.") from None

    if not math.isfinite(amount) or amount <= 0:
        raise ValueError("Transaction amount must be a positive number.")

    tx_type = str(transaction.get("type", transaction.get("Type", ""))).strip().lower()
    if tx_type not in {"income", "expense"}:
        raise ValueError("Transaction type must be income or expense.")

    raw_date = transaction.get(
        "date", transaction.get("Date", date.today().isoformat())
    )
    raw_description = transaction.get(
        "description", transaction.get("Description", "")
    )
    raw_category = transaction.get("category", transaction.get("Category", ""))
    tx_date = str(raw_date).strip() if raw_date is not None else ""
    description = str(raw_description).strip() if raw_description is not None else ""
    category = str(raw_category).strip() if raw_category is not None else ""
    payment_method = str(
        transaction.get(
            "payment_method",
            transaction.get("Payment Method", "Not specified"),
        )
    ).strip()

    if not tx_date or not description or not category:
        raise ValueError("Transaction date, description, and category are required.")

    return {
        "Date": tx_date,
        "Description": description,
        "Type": tx_type,
        "Category": category,
        "Amount": amount,
        "Payment Method": payment_method or "Not specified",
    }


def _credential_file() -> Path:
    """Find the service-account file without logging its contents or secrets."""
    candidates = [
        PROJECT_ROOT / "credentials.json",
        BASE_DIR / "credentials.json",
        BASE_DIR / "credential.json",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("Google Sheets service-account file was not found.")


def _get_worksheet():
    sheet_id = os.getenv("SHEET_ID", "").strip()
    if not sheet_id:
        raise ValueError("SHEET_ID is not configured.")

    client = gspread.service_account(filename=str(_credential_file()))
    return client.open_by_key(sheet_id).sheet1


def save_transaction_csv(transaction: dict[str, Any]) -> str:
    """Save a transaction to CSV using the same columns as Google Sheets."""
    row = _normalize_transaction(transaction)
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    file_exists = CSV_PATH.exists() and CSV_PATH.stat().st_size > 0
    if file_exists:
        with CSV_PATH.open("r", newline="", encoding="utf-8") as csv_file:
            existing_columns = next(csv.reader(csv_file), [])
        if existing_columns != SHEET_COLUMNS:
            raise ValueError("The transaction CSV has an unexpected header.")

    try:
        with CSV_PATH.open("a", newline="", encoding="utf-8") as csv_file:
            writer = csv.DictWriter(csv_file, fieldnames=SHEET_COLUMNS)
            if not file_exists:
                writer.writeheader()
            writer.writerow(row)
    except Exception as exc:
        log.error("CSV transaction save failed (%s).", type(exc).__name__)
        raise RuntimeError("Transaction could not be saved to CSV.") from None

    return "Transaction saved to CSV."


def save_transaction(transaction: dict[str, Any]) -> str:
    """Save to Google Sheets, falling back to the matching CSV schema."""
    row = _normalize_transaction(transaction)

    try:
        worksheet = _get_worksheet()
        current_values = worksheet.get_all_values()
        if not current_values:
            worksheet.append_row(SHEET_COLUMNS, value_input_option="RAW")
        elif current_values[0] != SHEET_COLUMNS:
            raise ValueError("The Google Sheet has an unexpected header.")

        worksheet.append_row(
            [row[column] for column in SHEET_COLUMNS],
            value_input_option="RAW",
        )
        return "Transaction saved to Google Sheets."
    except Exception as exc:
        log.error("Google Sheets save failed (%s); trying CSV fallback.", type(exc).__name__)

    return save_transaction_csv(row)


def _read_csv_transactions() -> list[dict[str, Any]]:
    if not CSV_PATH.exists():
        return []

    with CSV_PATH.open("r", newline="", encoding="utf-8") as csv_file:
        reader = csv.DictReader(csv_file)
        if reader.fieldnames != SHEET_COLUMNS:
            raise ValueError("The transaction CSV has an unexpected header.")
        return [
            _normalize_transaction(row)
            for row in reader
        ]


def get_transactions() -> list[dict[str, Any]]:
    """Retrieve transactions from Sheets, falling back to CSV if unavailable."""
    try:
        worksheet = _get_worksheet()
        current_values = worksheet.get_all_values()
        if not current_values:
            return []
        if current_values[0] != SHEET_COLUMNS:
            raise ValueError("The Google Sheet has an unexpected header.")
        return [
            _normalize_transaction(row)
            for row in worksheet.get_all_records()
        ]
    except Exception as exc:
        log.error("Google Sheets read failed (%s); trying CSV fallback.", type(exc).__name__)
        try:
            return _read_csv_transactions()
        except Exception as csv_exc:
            log.error("CSV transaction read failed (%s).", type(csv_exc).__name__)
            raise RuntimeError("Transactions could not be retrieved.") from None


def send_email(to: str, subject: str, body: str) -> None:
    """Send an email through Gmail SMTP using the configured app password."""
    gmail_address = os.getenv("GMAIL_ADDRESS", "").strip()
    app_password = os.getenv("GMAIL_APP_PASSWORD", "").strip()
    if not gmail_address or not app_password:
        raise ValueError("Gmail is not configured.")
    if not to or not to.strip():
        raise ValueError("A recipient email address is required.")

    message = EmailMessage()
    message["From"] = gmail_address
    message["To"] = to.strip()
    message["Subject"] = subject
    message.set_content(body)

    try:
        with smtplib.SMTP("smtp.gmail.com", 587, timeout=30) as server:
            server.starttls(context=ssl.create_default_context())
            server.login(gmail_address, app_password)
            server.send_message(message)
    except Exception as exc:
        # Do not log SMTP responses, which may contain sensitive server details.
        log.error("Gmail delivery failed (%s).", type(exc).__name__)
        raise RuntimeError("Email could not be sent.") from None
