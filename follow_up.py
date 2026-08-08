"""Separate follow-up email workflow for approved outreach."""

from __future__ import annotations

import imaplib
import os
import smtplib
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from email.mime.text import MIMEText
from email.utils import parsedate_to_datetime

import gspread
from dotenv import load_dotenv
from gspread.exceptions import WorksheetNotFound
from oauth2client.service_account import ServiceAccountCredentials

load_dotenv()

FOLLOW_UP_WORKSHEET_NAME = "Follow-ups"
FOLLOW_UP_COLUMNS = [
    "Company Name",
    "Website",
    "Email",
    "Company Context",
    "First Email Subject",
    "First Email Sent",
    "First Email Status",
    "Follow-up 1 Subject",
    "Follow-up 1 Body",
    "Follow-up 1 Status",
    "Follow-up 1 Date",
    "Follow-up 2 Subject",
    "Follow-up 2 Body",
    "Follow-up 2 Status",
    "Follow-up 2 Date",
    "Last Contact Date",
    "Lead Status",
    "Reply Detected Date",
    "Error Message",
]
GOOGLE_SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]
READY_AFTER_DAYS = 7


@dataclass
class FollowUpRecord:
    company_name: str
    website: str
    email: str
    company_context: str
    first_email_subject: str
    first_email_sent: str
    first_email_status: str
    follow_up_1_subject: str = ""
    follow_up_1_body: str = ""
    follow_up_1_status: str = "Not Due"
    follow_up_1_date: str = ""
    follow_up_2_subject: str = ""
    follow_up_2_body: str = ""
    follow_up_2_status: str = "Not Due"
    follow_up_2_date: str = ""
    last_contact_date: str = ""
    lead_status: str = "Active"
    reply_detected_date: str = ""
    error_message: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def _now() -> datetime:
    return datetime.now()


def _format_dt(value: datetime) -> str:
    return value.strftime("%Y-%m-%d %H:%M:%S")


def _parse_dt(value: str) -> datetime | None:
    value = (value or "").strip()
    if not value:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    return None


def _gmail_config() -> tuple[str, str]:
    sender = (os.getenv("GMAIL_ACCOUNT") or os.getenv("GMAIL_SENDER_EMAIL") or "").strip()
    password = (os.getenv("GMAIL_PASSWORD") or os.getenv("GMAIL_APP_PASSWORD") or "").replace(" ", "")
    if not sender:
        raise RuntimeError("GMAIL_ACCOUNT is not set.")
    if not password:
        raise RuntimeError("GMAIL_PASSWORD is not set.")
    return sender, password


def _spreadsheet() -> gspread.Spreadsheet:
    credential_path = os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "credentials.json")
    if not os.path.isabs(credential_path):
        credential_path = os.path.join(os.path.dirname(__file__), credential_path)
    sheet_id = os.getenv("GOOGLE_SHEET_ID", "").strip()
    if not sheet_id:
        raise RuntimeError("GOOGLE_SHEET_ID is not set in .env.")
    credentials = ServiceAccountCredentials.from_json_keyfile_name(credential_path, GOOGLE_SCOPES)
    return gspread.authorize(credentials).open_by_key(sheet_id)


def _column_letter(index: int) -> str:
    letters = ""
    while index:
        index, remainder = divmod(index - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


def _worksheet() -> gspread.Worksheet:
    spreadsheet = _spreadsheet()
    try:
        worksheet = spreadsheet.worksheet(FOLLOW_UP_WORKSHEET_NAME)
    except WorksheetNotFound:
        worksheet = spreadsheet.add_worksheet(
            title=FOLLOW_UP_WORKSHEET_NAME,
            rows=1000,
            cols=len(FOLLOW_UP_COLUMNS),
        )
    header = worksheet.row_values(1)
    end_col = _column_letter(len(FOLLOW_UP_COLUMNS))
    if not header:
        worksheet.append_row(FOLLOW_UP_COLUMNS, value_input_option="RAW")
    elif header != FOLLOW_UP_COLUMNS:
        worksheet.update(f"A1:{end_col}1", [FOLLOW_UP_COLUMNS], value_input_option="RAW")
    return worksheet


def _record_from_row(row: list[str]) -> dict:
    padded = row + [""] * (len(FOLLOW_UP_COLUMNS) - len(row))
    raw = dict(zip(FOLLOW_UP_COLUMNS, padded))
    return {
        "company_name": raw["Company Name"],
        "website": raw["Website"],
        "email": raw["Email"],
        "company_context": raw.get("Company Context", ""),
        "first_email_subject": raw["First Email Subject"],
        "first_email_sent": raw["First Email Sent"],
        "first_email_status": raw["First Email Status"],
        "follow_up_1_subject": raw["Follow-up 1 Subject"],
        "follow_up_1_body": raw["Follow-up 1 Body"],
        "follow_up_1_status": raw["Follow-up 1 Status"] or "Not Due",
        "follow_up_1_date": raw["Follow-up 1 Date"],
        "follow_up_2_subject": raw["Follow-up 2 Subject"],
        "follow_up_2_body": raw["Follow-up 2 Body"],
        "follow_up_2_status": raw["Follow-up 2 Status"] or "Not Due",
        "follow_up_2_date": raw["Follow-up 2 Date"],
        "last_contact_date": raw["Last Contact Date"],
        "lead_status": raw["Lead Status"] or "Active",
        "reply_detected_date": raw["Reply Detected Date"],
        "error_message": raw["Error Message"],
    }


def _row_from_record(record: dict) -> list[str]:
    return [
        record.get("company_name", ""),
        record.get("website", ""),
        record.get("email", ""),
        record.get("company_context", ""),
        record.get("first_email_subject", ""),
        record.get("first_email_sent", ""),
        record.get("first_email_status", ""),
        record.get("follow_up_1_subject", ""),
        record.get("follow_up_1_body", ""),
        record.get("follow_up_1_status", ""),
        record.get("follow_up_1_date", ""),
        record.get("follow_up_2_subject", ""),
        record.get("follow_up_2_body", ""),
        record.get("follow_up_2_status", ""),
        record.get("follow_up_2_date", ""),
        record.get("last_contact_date", ""),
        record.get("lead_status", ""),
        record.get("reply_detected_date", ""),
        record.get("error_message", ""),
    ]


def _key(record: dict) -> tuple[str, str]:
    return (
        str(record.get("email", "")).strip().lower(),
        str(record.get("website", "")).strip().rstrip("/").lower(),
    )


def load_follow_up_records() -> tuple[list[dict], str]:
    try:
        rows = _worksheet().get_all_values()[1:]
    except Exception as exc:
        return [], f"Follow-up Google Sheets load failed: {type(exc).__name__}: {exc}"
    return [_record_from_row(row) for row in rows if any(row)], ""


def save_follow_up_records(records: list[dict]) -> tuple[bool, str]:
    try:
        worksheet = _worksheet()
        end_col = _column_letter(len(FOLLOW_UP_COLUMNS))
        values = [FOLLOW_UP_COLUMNS] + [_row_from_record(record) for record in records]
        worksheet.clear()
        worksheet.update(f"A1:{end_col}{len(values)}", values, value_input_option="RAW")
    except Exception as exc:
        return False, f"Follow-up Google Sheets save failed: {type(exc).__name__}: {exc}"
    return True, f"Saved {len(records)} follow-up rows to Google Sheets."


def register_first_email_sent(draft: dict) -> tuple[bool, str]:
    if draft.get("status") != "Sent":
        return True, "First email was not sent, so no follow-up row was created."
    first_sent = " ".join(part for part in [draft.get("date_sent", ""), draft.get("time_sent", "")] if part).strip()
    if not first_sent:
        first_sent = _format_dt(_now())
    records, load_error = load_follow_up_records()
    if load_error:
        return False, load_error
    record = FollowUpRecord(
        company_name=draft.get("company_name", ""),
        website=draft.get("website", ""),
        email=draft.get("email", ""),
        company_context=" ".join(draft.get("learned", [])),
        first_email_subject=draft.get("subject", ""),
        first_email_sent=first_sent,
        first_email_status="Sent",
        last_contact_date=first_sent,
    ).to_dict()
    existing = next((item for item in records if _key(item) == _key(record)), None)
    if existing:
        existing.update({
            "first_email_subject": record["first_email_subject"],
            "first_email_sent": record["first_email_sent"],
            "first_email_status": "Sent",
            "last_contact_date": record["last_contact_date"],
        })
    else:
        records.append(record)
    return save_follow_up_records(records)


def _context_details(record: dict) -> str:
    company = record.get("company_name") or "your company"
    website = record.get("website") or "your website"
    company_context = (record.get("company_context") or "").strip()
    if company_context:
        return company_context
    return f"the public information available for {company} on {website}"


def generate_follow_up(record: dict, number: int) -> dict:
    updated = dict(record)
    company = updated.get("company_name") or "there"
    context = _context_details(updated)
    if number == 1:
        updated["follow_up_1_subject"] = f"Following up with {company}"
        updated["follow_up_1_body"] = (
            f"Hello {company} team,\n\n"
            "I wanted to follow up on my previous email in case it was missed. "
            f"My note was based on reviewing {context}, and I thought there may be a practical opportunity to improve how new inquiries are captured and followed up.\n\n"
            "If it is useful, I can send over a brief, specific suggestion based on what I saw publicly.\n\n"
            "Best regards,\n"
            "TECH ABC DIGITAL AGENCY"
        )
        updated["follow_up_1_status"] = "Pending Approval"
    elif number == 2:
        updated["follow_up_2_subject"] = f"Final follow-up for {company}"
        updated["follow_up_2_body"] = (
            f"Hello {company} team,\n\n"
            "I am checking in one last time after my earlier emails. "
            f"I only reached out because the public details for {context} suggested there could be room to make lead follow-up more consistent and easier to manage.\n\n"
            "If this is not a priority right now, no problem at all. If it becomes relevant later, I would be glad to help.\n\n"
            "Best regards,\n"
            "TECH ABC DIGITAL AGENCY"
        )
        updated["follow_up_2_status"] = "Pending Approval"
    return updated


def refresh_due_follow_ups(records: list[dict], now: datetime | None = None) -> list[dict]:
    current = now or _now()
    refreshed = []
    for record in records:
        item = dict(record)
        if item.get("lead_status") in {"Replied", "Completed"}:
            refreshed.append(item)
            continue
        first_sent = _parse_dt(item.get("first_email_sent", ""))
        follow_1_sent = _parse_dt(item.get("follow_up_1_date", ""))
        if first_sent and item.get("follow_up_1_status") == "Not Due":
            if current >= first_sent + timedelta(days=READY_AFTER_DAYS):
                item = generate_follow_up(item, 1)
        if follow_1_sent and item.get("follow_up_2_status") == "Not Due":
            if current >= follow_1_sent + timedelta(days=READY_AFTER_DAYS):
                item = generate_follow_up(item, 2)
        refreshed.append(item)
    return refreshed


def _reply_since_date(sent_after: str) -> str:
    sent_dt = _parse_dt(sent_after)
    since = (sent_dt or (_now() - timedelta(days=30))).strftime("%d-%b-%Y")
    return since


def has_reply_from_lead(email_address: str, sent_after: str) -> tuple[bool, str]:
    sender, password = _gmail_config()
    if not email_address:
        return False, ""
    try:
        with imaplib.IMAP4_SSL("imap.gmail.com", 993) as mailbox:
            mailbox.login(sender, password)
            mailbox.select("INBOX")
            status, data = mailbox.search(None, "FROM", f'"{email_address}"', "SINCE", _reply_since_date(sent_after))
            if status != "OK":
                return False, ""
            ids = data[0].split()
            if not ids:
                return False, ""
            status, message_data = mailbox.fetch(ids[-1], "(BODY.PEEK[HEADER.FIELDS (DATE)])")
            if status == "OK" and message_data and isinstance(message_data[0], tuple):
                header = message_data[0][1].decode("utf-8", errors="ignore")
                date_value = header.split(":", 1)[1].strip() if ":" in header else ""
                if date_value:
                    parsed = parsedate_to_datetime(date_value)
                    return True, parsed.strftime("%Y-%m-%d %H:%M:%S")
            return True, _format_dt(_now())
    except Exception:
        return False, ""


def cancel_replied_follow_ups(records: list[dict]) -> list[dict]:
    updated = []
    for record in records:
        item = dict(record)
        if item.get("lead_status") in {"Replied", "Completed"}:
            updated.append(item)
            continue
        replied, reply_date = has_reply_from_lead(item.get("email", ""), item.get("first_email_sent", ""))
        if replied:
            item["lead_status"] = "Replied"
            item["reply_detected_date"] = reply_date
            item["follow_up_1_status"] = (
                "Cancelled - Replied" if item.get("follow_up_1_status") in {"Not Due", "Pending Approval"} else item.get("follow_up_1_status", "")
            )
            item["follow_up_2_status"] = (
                "Cancelled - Replied" if item.get("follow_up_2_status") in {"Not Due", "Pending Approval"} else item.get("follow_up_2_status", "")
            )
        updated.append(item)
    return updated


def mark_lead_replied(record: dict) -> dict:
    updated = dict(record)
    updated["lead_status"] = "Replied"
    updated["reply_detected_date"] = _format_dt(_now())
    if updated.get("follow_up_1_status") in {"Not Due", "Pending Approval"}:
        updated["follow_up_1_status"] = "Cancelled - Replied"
    if updated.get("follow_up_2_status") in {"Not Due", "Pending Approval"}:
        updated["follow_up_2_status"] = "Cancelled - Replied"
    return updated


def send_approved_follow_up(record: dict, number: int) -> dict:
    updated = dict(record)
    if updated.get("lead_status") == "Replied":
        updated["error_message"] = "Lead replied; follow-ups are cancelled."
        return updated
    subject_key = f"follow_up_{number}_subject"
    body_key = f"follow_up_{number}_body"
    status_key = f"follow_up_{number}_status"
    date_key = f"follow_up_{number}_date"
    recipient = (updated.get("email") or "").strip()
    if not recipient or "@" not in recipient:
        updated[status_key] = "Failed"
        updated["error_message"] = "No public business email found."
        return updated
    sender, password = _gmail_config()
    message = MIMEText(updated.get(body_key, ""), "plain", "utf-8")
    message["From"] = sender
    message["To"] = recipient
    message["Subject"] = updated.get(subject_key, "")
    try:
        with smtplib.SMTP("smtp.gmail.com", 587, timeout=25) as server:
            server.starttls()
            server.login(sender, password)
            refused = server.sendmail(sender, [recipient], message.as_string())
    except Exception as exc:
        updated[status_key] = "Failed"
        updated["error_message"] = f"{type(exc).__name__}: {exc}"
        return updated
    if refused:
        updated[status_key] = "Failed"
        updated["error_message"] = f"SMTP refused recipients: {refused}"
        return updated
    sent_at = _format_dt(_now())
    updated[status_key] = "Sent"
    updated[date_key] = sent_at
    updated["last_contact_date"] = sent_at
    updated["error_message"] = ""
    if number == 2:
        updated["lead_status"] = "Completed"
    return updated
