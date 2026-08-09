"""Google Sheets storage for real scraped leads only."""

import os
import socket
import time
from datetime import datetime

import gspread
from gspread.exceptions import APIError, WorksheetNotFound
from requests import exceptions as request_exceptions
from dotenv import load_dotenv
from google_credentials import service_account_credentials
from lead_pipeline import REQUIRED_FIELDS, canonicalize_lead, debug_validation, sheet_value
from website_audit import AUDIT_COLUMNS

load_dotenv()

LEAD_COLUMNS = REQUIRED_FIELDS + AUDIT_COLUMNS
WORKSHEET_NAME = "Leads"
ADVANCED_WORKSHEET_NAME = "Advanced Leads"
ADVANCED_LEAD_COLUMNS = REQUIRED_FIELDS + AUDIT_COLUMNS
GOOGLE_SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
]

GOOGLE_RETRY_DELAYS = [2, 4, 8, 16, 32]
RETRYABLE_HTTP_STATUSES = {429, 500, 502, 503, 504}


def _api_error_status(exc: APIError) -> int | None:
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None)
    if status is None:
        status = getattr(response, "status", None)
    try:
        return int(status) if status is not None else None
    except (TypeError, ValueError):
        return None


def _is_auth_error(exc: Exception) -> bool:
    if isinstance(exc, APIError):
        status = _api_error_status(exc)
        if status in {400, 401, 403}:
            return True
    name = type(exc).__name__.lower()
    message = str(exc).lower()
    auth_markers = ("invalid_grant", "unauthorized", "forbidden", "invalid_client", "permission denied")
    return "auth" in name and not any(marker in message for marker in ("transport", "connection", "timeout")) or any(marker in message for marker in auth_markers)


def _is_retryable_google_error(exc: Exception) -> bool:
    if _is_auth_error(exc):
        return False
    if isinstance(exc, APIError):
        return _api_error_status(exc) in RETRYABLE_HTTP_STATUSES
    if isinstance(exc, (request_exceptions.ConnectionError, request_exceptions.Timeout, TimeoutError, socket.gaierror)):
        return True
    name = type(exc).__name__.lower()
    message = str(exc).lower()
    retryable_names = ("transporterror", "connectionerror", "timeout", "servernotfounderror")
    retryable_messages = (
        "failed to resolve",
        "name or service not known",
        "temporary failure",
        "temporarily unavailable",
        "connection aborted",
        "connection reset",
        "connection refused",
        "timed out",
        "timeout",
        "dns",
        "oauth2.googleapis.com",
    )
    return any(marker in name for marker in retryable_names) or any(marker in message for marker in retryable_messages)


def _with_google_retry(operation):
    last_exc = None
    for attempt, delay in enumerate([0] + GOOGLE_RETRY_DELAYS, start=1):
        if delay:
            time.sleep(delay)
        try:
            return operation()
        except Exception as exc:
            last_exc = exc
            if not _is_retryable_google_error(exc) or attempt == len(GOOGLE_RETRY_DELAYS) + 1:
                raise
    raise last_exc


def _nonfatal_google_warning(prefix: str, exc: Exception) -> tuple[bool, str]:
    return True, f"{prefix} warning: Google Sheets was skipped after retrying a temporary network/OAuth failure. Leads were kept for Airtable and Gmail. Last error: {type(exc).__name__}: {exc}"


def _split_scraped_datetime(value: str) -> tuple[str, str]:
    value = (value or "").strip()
    if not value:
        return "", ""
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            parsed = datetime.strptime(value, fmt)
            return parsed.strftime("%Y-%m-%d"), parsed.strftime("%H:%M:%S")
        except ValueError:
            continue
    parts = value.split(maxsplit=1)
    if len(parts) == 2:
        return parts[0], parts[1]
    return value, ""


def _lead_record(lead: dict[str, str], google_sheets_status: str = "") -> dict:
    return canonicalize_lead(lead, google_sheets_status=google_sheets_status)


def _lead_row(lead: dict[str, str], google_sheets_status: str = "") -> list[str]:
    record = _lead_record(lead, google_sheets_status=google_sheets_status)
    lead.update(record)
    debug_validation(record)
    return [sheet_value(record.get(column, lead.get(column, ""))) for column in LEAD_COLUMNS]


def _dedupe_key(row: list[str], columns: list[str] | None = None) -> tuple[str, str]:
    columns = columns or LEAD_COLUMNS
    email_index = columns.index("Contact Email")
    website_index = columns.index("Website")
    email = row[email_index].strip().lower() if len(row) > email_index else ""
    website = row[website_index].strip().rstrip("/").lower() if len(row) > website_index else ""
    return email, website


def _record_from_sheet_row(row: list[str], columns: list[str]) -> dict:
    raw = {column: row[index] if len(row) > index else "" for index, column in enumerate(columns)}
    return canonicalize_lead(raw, google_sheets_status=raw.get("Google Sheets Status", ""))


def _debug_sheet_readback(expected: dict, actual_row: list[str], columns: list[str]) -> None:
    actual = _record_from_sheet_row(actual_row, columns)
    matches = all(expected.get(field) == actual.get(field) for field in REQUIRED_FIELDS)
    print(f"Read Back Google Sheets: {'PASS' if matches else 'FAIL'}")


def _get_or_create_leads_worksheet(spreadsheet: gspread.Spreadsheet) -> gspread.Worksheet:
    try:
        worksheet = spreadsheet.worksheet(WORKSHEET_NAME)
    except WorksheetNotFound:
        worksheets = spreadsheet.worksheets()
        if len(worksheets) == 1 and not worksheets[0].get_all_values():
            worksheet = worksheets[0]
            worksheet.update_title(WORKSHEET_NAME)
        else:
            worksheet = spreadsheet.add_worksheet(
                title=WORKSHEET_NAME,
                rows=max(1000, 1),
                cols=len(LEAD_COLUMNS),
            )

    header = worksheet.row_values(1)
    if header != LEAD_COLUMNS:
        end_col = _column_letter(len(LEAD_COLUMNS))
        worksheet.update(f"A1:{end_col}1", [LEAD_COLUMNS], value_input_option="RAW")
    return worksheet


def save_to_google_sheet(leads: list[dict[str, str]]) -> tuple[bool, str]:
    if not leads:
        return True, "No real leads were found, so zero rows were saved to Google Sheets."
    credential_path = os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "credentials.json")
    if not os.path.isabs(credential_path):
        credential_path = os.path.join(os.path.dirname(__file__), credential_path)
    sheet_id = os.getenv("GOOGLE_SHEET_ID", "").strip()
    if not sheet_id:
        return False, "Google Sheets save failed: GOOGLE_SHEET_ID is not set in .env."
    if not (os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON") or os.getenv("GOOGLE_APPLICATION_CREDENTIALS_JSON")) and not os.path.exists(credential_path):
        return False, f"Google Sheets save failed: credentials file not found at {credential_path}."
    rows = []
    try:
        def operation():
            nonlocal rows
            credentials = service_account_credentials(GOOGLE_SCOPES)
            spreadsheet = gspread.authorize(credentials).open_by_key(sheet_id)
            worksheet = _get_or_create_leads_worksheet(spreadsheet)
            all_values = worksheet.get_all_values()
            existing_rows = {_dedupe_key(row): index for index, row in enumerate(all_values[1:], start=2) if len(row) >= 2}
            rows = []
            for lead in leads:
                row = _lead_row(lead, google_sheets_status="Completed")
                key = _dedupe_key(row)
                print(f"AI Score Generated: {lead.get('AI Score', lead.get('AI Lead Score', ''))}")
                print(f"AI Score Reason: {lead.get('AI Score Reason', lead.get('Score Explanation', ''))}")
                if key != ("", "") and key in existing_rows:
                    row_number = existing_rows[key]
                    end_col = _column_letter(len(LEAD_COLUMNS))
                    worksheet.update(f"A{row_number}:{end_col}{row_number}", [row], value_input_option="RAW")
                    _debug_sheet_readback(canonicalize_lead(lead, google_sheets_status="Completed"), worksheet.row_values(row_number), LEAD_COLUMNS)
                    print("Google Sheets Save: PASS")
                elif key != ("", ""):
                    rows.append(row)
                    existing_rows[key] = len(all_values) + len(rows)
            if rows:
                start_row = len(all_values) + 1
                end_row = start_row + len(rows) - 1
                end_col = _column_letter(len(LEAD_COLUMNS))
                worksheet.update(f"A{start_row}:{end_col}{end_row}", rows, value_input_option="RAW")
                for offset, row in enumerate(rows):
                    score_col = LEAD_COLUMNS.index("AI Score")
                    reason_col = LEAD_COLUMNS.index("AI Score Reason")
                    print(f"Google Sheets Save: AI Score = {row[score_col]}")
                    print("Google Sheets Save: AI Score Reason = saved" if row[reason_col] else "Google Sheets Save: AI Score Reason = missing")
                    _debug_sheet_readback(_record_from_sheet_row(row, LEAD_COLUMNS), worksheet.row_values(start_row + offset), LEAD_COLUMNS)
                    print("Google Sheets Save: PASS")

        _with_google_retry(operation)
    except PermissionError as exc:
        cause = exc.__cause__
        if isinstance(cause, APIError):
            return False, f"Google Sheets save failed: {cause}"
        return False, f"Google Sheets save failed: PermissionError: {exc}"
    except Exception as exc:
        if _is_retryable_google_error(exc):
            return _nonfatal_google_warning("Google Sheets save", exc)
        return False, f"Google Sheets save failed: {type(exc).__name__}: {exc}"
    return True, f"Saved {len(rows)} new real leads to Google Sheets; skipped {len(leads) - len(rows)} duplicates."


def _advanced_lead_row(lead: dict[str, str]) -> list[str]:
    record = canonicalize_lead(lead, google_sheets_status="Completed")
    lead.update(record)
    debug_validation(record)
    return [sheet_value(record.get(column, lead.get(column, ""))) for column in ADVANCED_LEAD_COLUMNS]


def _get_or_create_advanced_worksheet(spreadsheet: gspread.Spreadsheet) -> gspread.Worksheet:
    try:
        worksheet = spreadsheet.worksheet(ADVANCED_WORKSHEET_NAME)
    except WorksheetNotFound:
        worksheet = spreadsheet.add_worksheet(
            title=ADVANCED_WORKSHEET_NAME,
            rows=max(1000, 1),
            cols=len(ADVANCED_LEAD_COLUMNS),
        )
    header = worksheet.row_values(1)
    if header != ADVANCED_LEAD_COLUMNS:
        end_col = _column_letter(len(ADVANCED_LEAD_COLUMNS))
        worksheet.update(f"A1:{end_col}1", [ADVANCED_LEAD_COLUMNS], value_input_option="RAW")
    return worksheet


def _column_letter(index: int) -> str:
    letters = ""
    while index:
        index, remainder = divmod(index - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


def save_advanced_leads_to_google_sheet(leads: list[dict[str, str]]) -> tuple[bool, str]:
    if not leads:
        return True, "No verified public business data found, so zero advanced rows were saved."
    credential_path = os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "credentials.json")
    if not os.path.isabs(credential_path):
        credential_path = os.path.join(os.path.dirname(__file__), credential_path)
    sheet_id = os.getenv("GOOGLE_SHEET_ID", "").strip()
    if not sheet_id:
        return False, "Google Sheets save failed: GOOGLE_SHEET_ID is not set in .env."
    if not (os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON") or os.getenv("GOOGLE_APPLICATION_CREDENTIALS_JSON")) and not os.path.exists(credential_path):
        return False, f"Google Sheets save failed: credentials file not found at {credential_path}."
    rows = []
    try:
        def operation():
            nonlocal rows
            credentials = service_account_credentials(GOOGLE_SCOPES)
            spreadsheet = gspread.authorize(credentials).open_by_key(sheet_id)
            worksheet = _get_or_create_advanced_worksheet(spreadsheet)
            all_values = worksheet.get_all_values()
            existing_rows = {_dedupe_key(row): index for index, row in enumerate(all_values[1:], start=2) if len(row) >= 2}
            rows = []
            for lead in leads:
                row = _advanced_lead_row(lead)
                key = _dedupe_key(row)
                print(f"AI Score Generated: {lead.get('AI Score', lead.get('AI Lead Score', ''))}")
                print(f"AI Score Reason: {lead.get('AI Score Reason', lead.get('Score Explanation', ''))}")
                if key != ("", "") and key in existing_rows:
                    row_number = existing_rows[key]
                    end_col = _column_letter(len(ADVANCED_LEAD_COLUMNS))
                    worksheet.update(f"A{row_number}:{end_col}{row_number}", [row], value_input_option="RAW")
                    _debug_sheet_readback(canonicalize_lead(lead, google_sheets_status="Completed"), worksheet.row_values(row_number), ADVANCED_LEAD_COLUMNS)
                    print("Google Sheets Save: PASS")
                elif key != ("", ""):
                    rows.append(row)
                    existing_rows[key] = len(all_values) + len(rows)
            if rows:
                start_row = len(all_values) + 1
                end_row = start_row + len(rows) - 1
                end_col = _column_letter(len(ADVANCED_LEAD_COLUMNS))
                worksheet.update(f"A{start_row}:{end_col}{end_row}", rows, value_input_option="RAW")
                for offset, row in enumerate(rows):
                    score_col = ADVANCED_LEAD_COLUMNS.index("AI Score")
                    reason_col = ADVANCED_LEAD_COLUMNS.index("AI Score Reason")
                    print(f"Google Sheets Save: AI Score = {row[score_col]}")
                    print("Google Sheets Save: AI Score Reason = saved" if row[reason_col] else "Google Sheets Save: AI Score Reason = missing")
                    _debug_sheet_readback(_record_from_sheet_row(row, ADVANCED_LEAD_COLUMNS), worksheet.row_values(start_row + offset), ADVANCED_LEAD_COLUMNS)
                    print("Google Sheets Save: PASS")

        _with_google_retry(operation)
    except Exception as exc:
        if _is_retryable_google_error(exc):
            return _nonfatal_google_warning("Advanced Google Sheets save", exc)
        return False, f"Advanced Google Sheets save failed: {type(exc).__name__}: {exc}"
    return True, f"Saved {len(rows)} new verified advanced leads to Google Sheets; skipped {len(leads) - len(rows)} duplicates."
