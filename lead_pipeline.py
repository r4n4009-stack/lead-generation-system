"""Shared lead preparation, cleaning, validation, and debug logging."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

REQUIRED_FIELDS = [
    "Business Name",
    "Website",
    "Industry",
    "City",
    "State",
    "Country",
    "Contact Email",
    "Phone Number",
    "Address",
    "AI Company Summary",
    "AI Score",
    "AI Score Reason",
    "Lead Priority",
    "Lead Status",
    "First Email Sent",
    "Follow-up 1 Status",
    "Follow-up 1 Date",
    "Follow-up 2 Status",
    "Follow-up 2 Date",
    "Last Contact Date",
    "Gmail Status",
    "Google Sheets Status",
    "Source URL",
    "Date Created",
    "Last Updated",
]

NUMBER_FIELDS = {"AI Score"}
CHECKBOX_FIELDS = {"First Email Sent"}
DATE_FIELDS = {
    "Follow-up 1 Date",
    "Follow-up 2 Date",
    "Last Contact Date",
    "Date Created",
    "Last Updated",
}
TEXT_FIELDS = set(REQUIRED_FIELDS) - NUMBER_FIELDS - CHECKBOX_FIELDS - DATE_FIELDS

ALIASES = {
    "Business Name": ("Business Name", "Company Name", "Name", "Title"),
    "Website": ("Website", "Website URL", "URL", "Business Website"),
    "Industry": ("Industry", "Category", "Business Category", "Niche"),
    "City": ("City",),
    "State": ("State", "Region", "Province"),
    "Country": ("Country",),
    "Contact Email": ("Contact Email", "Email", "Business Email", "Company Email"),
    "Phone Number": ("Phone Number", "Phone", "Business Phone", "Telephone"),
    "Address": ("Address", "Business Address", "Location"),
    "AI Company Summary": ("AI Company Summary", "Professional AI Summary", "Company Summary", "AI Summary"),
    "AI Score": ("AI Score", "AI Lead Score", "Lead Score", "Score"),
    "AI Score Reason": ("AI Score Reason", "Score Explanation", "AI Lead Score Reason", "AI Score Explanation"),
    "Lead Priority": ("Lead Priority", "Priority"),
    "Lead Status": ("Lead Status", "Status"),
    "First Email Sent": ("First Email Sent", "first_email_sent"),
    "Follow-up 1 Status": ("Follow-up 1 Status", "follow_up_1_status"),
    "Follow-up 1 Date": ("Follow-up 1 Date", "follow_up_1_date"),
    "Follow-up 2 Status": ("Follow-up 2 Status", "follow_up_2_status"),
    "Follow-up 2 Date": ("Follow-up 2 Date", "follow_up_2_date"),
    "Last Contact Date": ("Last Contact Date", "last_contact_date"),
    "Gmail Status": ("Gmail Status", "first_email_status"),
    "Google Sheets Status": ("Google Sheets Status",),
    "Source URL": ("Source URL", "Source", "Listing URL"),
    "Date Created": ("Date Created", "Scraped Date/Time", "Scraped Date"),
    "Last Updated": ("Last Updated",),
}


def now_iso() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


def clean_text(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"(?<!\n)\n(?!\n)", " ", text)
    text = re.sub(r" {2,}", " ", text)
    return text.strip()


def first_present(lead: dict, field: str, default: Any = "") -> Any:
    for key in ALIASES.get(field, (field,)):
        value = lead.get(key)
        if value not in (None, ""):
            return value
    return default


def number_or_none(value: Any):
    if value in (None, ""):
        return None
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return int(number) if number.is_integer() else number


def checkbox_value(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return clean_text(value).lower() in {"true", "yes", "sent", "1", "completed"}


def iso_date_or_none(value: Any):
    text = clean_text(value)
    if not text:
        return None
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).replace(microsecond=0).isoformat()
        except ValueError:
            continue
    return None


def split_location(value: Any) -> tuple[str, str, str, str]:
    parts = [clean_text(part) for part in clean_text(value).split(",") if clean_text(part)]
    city = parts[0] if parts else ""
    country = parts[-1] if len(parts) > 1 else ""
    state = parts[-2] if len(parts) > 2 else ""
    return city, state, country, ", ".join(parts)


def lead_priority(score: Any) -> str:
    score_number = number_or_none(score)
    if score_number is None:
        return ""
    if score_number >= 80:
        return "High"
    if score_number >= 60:
        return "Medium"
    return "Low"


def lead_status(value: Any) -> str:
    text = clean_text(value)
    if text in {"New", "Contacted", "Qualified", "Unqualified", "Customer", "Disqualified"}:
        return text
    if text in {"Active", "Replied", "Verified public contact", "Website found - no public contact", "Verified public business data"}:
        return "Contacted" if text in {"Active", "Replied"} else "New"
    return "New"


def workflow_status(value: Any) -> str:
    text = clean_text(value)
    if text in {"Not Started", "In Progress", "Completed"}:
        return text
    lowered = text.lower()
    if not lowered:
        return "Not Started"
    if any(marker in lowered for marker in ("success", "saved", "sent", "completed")):
        return "Completed"
    if any(marker in lowered for marker in ("pending", "progress")):
        return "In Progress"
    return "Not Started"


def follow_up_status(value: Any) -> str:
    text = clean_text(value)
    if text in {"Not Started", "Pending", "Completed"}:
        return text
    if text == "Pending Approval":
        return "Pending"
    if text in {"Sent", "Cancelled - Replied"}:
        return "Completed"
    return "Not Started"


def canonicalize_lead(lead: dict, google_sheets_status: str = "", gmail_status: str = "") -> dict:
    city, state, country, location_address = split_location(first_present(lead, "Address"))
    created_value = first_present(lead, "Date Created")
    if not created_value:
        created_value = " ".join(part for part in [lead.get("Scraped Date", ""), lead.get("Scraped Time", "")] if clean_text(part))
    created = iso_date_or_none(created_value) or now_iso()
    score = number_or_none(first_present(lead, "AI Score"))
    reason = first_present(lead, "AI Score Reason")
    record = {
        "Business Name": first_present(lead, "Business Name"),
        "Website": first_present(lead, "Website"),
        "Industry": first_present(lead, "Industry"),
        "City": first_present(lead, "City", city),
        "State": first_present(lead, "State", state),
        "Country": first_present(lead, "Country", country),
        "Contact Email": first_present(lead, "Contact Email"),
        "Phone Number": first_present(lead, "Phone Number"),
        "Address": first_present(lead, "Address", location_address),
        "AI Company Summary": first_present(lead, "AI Company Summary"),
        "AI Score": score,
        "AI Score Reason": reason,
        "Lead Priority": first_present(lead, "Lead Priority") or lead_priority(score),
        "Lead Status": lead_status(first_present(lead, "Lead Status")),
        "First Email Sent": checkbox_value(first_present(lead, "First Email Sent")),
        "Follow-up 1 Status": follow_up_status(first_present(lead, "Follow-up 1 Status")),
        "Follow-up 1 Date": iso_date_or_none(first_present(lead, "Follow-up 1 Date")),
        "Follow-up 2 Status": follow_up_status(first_present(lead, "Follow-up 2 Status")),
        "Follow-up 2 Date": iso_date_or_none(first_present(lead, "Follow-up 2 Date")),
        "Last Contact Date": iso_date_or_none(first_present(lead, "Last Contact Date")),
        "Gmail Status": workflow_status(gmail_status or first_present(lead, "Gmail Status")),
        "Google Sheets Status": workflow_status(google_sheets_status or first_present(lead, "Google Sheets Status")),
        "Source URL": first_present(lead, "Source URL"),
        "Date Created": created,
        "Last Updated": iso_date_or_none(first_present(lead, "Last Updated")) or now_iso(),
    }
    return validate_lead(record)


def validate_lead(record: dict) -> dict:
    validated = {}
    for field in REQUIRED_FIELDS:
        value = record.get(field)
        if field in NUMBER_FIELDS:
            validated[field] = number_or_none(value)
        elif field in CHECKBOX_FIELDS:
            validated[field] = checkbox_value(value)
        elif field in DATE_FIELDS:
            validated[field] = iso_date_or_none(value)
        else:
            validated[field] = clean_text(value)
    return validated


def sheet_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    return clean_text(value)


def records_match(left: dict, right: dict) -> bool:
    return all(left.get(field) == right.get(field) for field in REQUIRED_FIELDS)


def debug_validation(record: dict, prefix: str = "Lead Validation") -> None:
    labels = {
        "Business Name": "Business Name",
        "Website": "Website",
        "Contact Email": "Email",
        "Phone Number": "Phone",
        "AI Company Summary": "AI Summary",
        "AI Score": "AI Score",
        "AI Score Reason": "AI Score Reason",
    }
    print(f"{prefix}: START")
    for field in REQUIRED_FIELDS:
        label = labels.get(field, field)
        value = record.get(field)
        required = field in {"Business Name", "Website", "AI Score", "AI Score Reason"}
        passed = value not in (None, "") if required else field in record
        print(f"{label}: {'PASS' if passed else 'FAIL'}")
    print(f"{prefix}: END")
