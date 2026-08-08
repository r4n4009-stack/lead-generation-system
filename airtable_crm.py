"""Airtable CRM sync for real lead records."""

from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime

import requests
from dotenv import load_dotenv
from lead_pipeline import (
    REQUIRED_FIELDS,
    canonicalize_lead,
    checkbox_value,
    clean_text,
    debug_validation,
    follow_up_status,
    lead_status,
    now_iso,
    workflow_status,
)
from website_audit import AUDIT_COLUMNS

load_dotenv()

AIRTABLE_FIELDS = REQUIRED_FIELDS + AUDIT_COLUMNS
AIRTABLE_READ_ONLY_FIELDS = set()


def _now() -> str:
    return now_iso()


def _config() -> tuple[str, str, str]:
    token = (os.getenv("AIRTABLE_API_KEY") or os.getenv("AIRTABLE_TOKEN") or "").strip()
    base_id = os.getenv("AIRTABLE_BASE_ID", "").strip()
    table_name = os.getenv("AIRTABLE_TABLE_NAME", "Leads").strip()
    return token, base_id, table_name


def airtable_connected() -> bool:
    token, base_id, table_name = _config()
    return bool(token and base_id and table_name)


def _headers(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }


def _base_url(base_id: str, table_name: str) -> str:
    return f"https://api.airtable.com/v0/{base_id}/{requests.utils.quote(table_name, safe='')}"


def _request_with_retry(
    session: requests.Session,
    method: str,
    url: str,
    *,
    max_attempts: int = 3,
    **kwargs,
) -> requests.Response:
    transient_statuses = {408, 409, 429, 500, 502, 503, 504}
    last_exc: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            response = session.request(method, url, timeout=25, **kwargs)
            if response.status_code not in transient_statuses:
                response.raise_for_status()
                return response
            response.raise_for_status()
        except requests.RequestException as exc:
            last_exc = exc
            response = getattr(exc, "response", None)
            is_transient = response is None or response.status_code in transient_statuses
            if not is_transient or attempt == max_attempts:
                raise
            retry_after = response.headers.get("Retry-After") if response is not None else ""
            try:
                delay = min(float(retry_after), 10.0) if retry_after else min(2 ** attempt, 8)
            except ValueError:
                delay = min(2 ** attempt, 8)
            time.sleep(delay)
    if last_exc:
        raise last_exc
    raise RuntimeError("Airtable request failed without a response.")


def _clean(value) -> str:
    return clean_text(value)


def _airtable_number_or_none(value):
    if value is None:
        return None

    text = str(value).strip()

    if text == "":
        return None

    try:
        number = float(text)
    except ValueError:
        return None

    if number.is_integer():
        return int(number)

    return number


def _airtable_checkbox(value):
    if value is None:
        return False
    if isinstance(value, bool):
        return value

    text = str(value).strip().lower()
    if text in {"true", "yes", "sent"}:
        return True
    return False


def _airtable_date_or_none(value):
    from lead_pipeline import iso_date_or_none

    return iso_date_or_none(value)


def _airtable_lead_status(value):
    return lead_status(value)


def _airtable_workflow_status(value):
    return workflow_status(value)


def _airtable_follow_up_status(value):
    return follow_up_status(value)


def _airtable_payload_fields(fields: dict) -> dict:
    typed_fields = {"AI Score", "First Email Sent", "Follow-up 1 Date", "Follow-up 2 Date", "Last Contact Date", "Date Created", "Last Updated"}
    payload = {}
    for key in AIRTABLE_FIELDS:
        if key in AIRTABLE_READ_ONLY_FIELDS:
            continue
        value = fields.get(key)
        payload[key] = value if key in typed_fields else _clean(value)
    return payload


def _detect_airtable_schema(session: requests.Session, base_id: str, table_name: str) -> tuple[dict[str, dict], str]:
    metadata_url = f"https://api.airtable.com/v0/meta/bases/{base_id}/tables"
    try:
        response = _request_with_retry(session, "GET", metadata_url)
        tables = response.json().get("tables", [])
        for table in tables:
            if table.get("name") == table_name or table.get("id") == table_name:
                return {
                    field.get("name", ""): field
                    for field in table.get("fields", [])
                    if field.get("name")
                }, ""
        return {}, f"Airtable table '{table_name}' was not found in schema metadata."
    except Exception as exc:
        return {}, f"Airtable schema detection skipped: {type(exc).__name__}: {exc}"


def _ensure_required_airtable_fields(
    session: requests.Session,
    base_id: str,
    table_name: str,
    schema_fields: dict[str, dict],
) -> tuple[dict[str, dict], str]:
    missing_text_fields = [
        field_name
        for field_name in ("State", "Lead Priority")
        if field_name not in schema_fields
    ]
    if not missing_text_fields:
        return schema_fields, ""
    metadata_url = f"https://api.airtable.com/v0/meta/bases/{base_id}/tables"
    try:
        response = _request_with_retry(session, "GET", metadata_url)
        table_id = ""
        for table in response.json().get("tables", []):
            if table.get("name") == table_name or table.get("id") == table_name:
                table_id = table.get("id", "")
                break
        if not table_id:
            return schema_fields, f"Airtable schema alignment skipped: table '{table_name}' not found."
        for field_name in missing_text_fields:
            _request_with_retry(
                session,
                "POST",
                f"{metadata_url}/{table_id}/fields",
                json={"name": field_name, "type": "singleLineText"},
            )
        refreshed_schema, warning = _detect_airtable_schema(session, base_id, table_name)
        return refreshed_schema or schema_fields, warning
    except Exception as exc:
        return schema_fields, f"Airtable schema alignment skipped: {type(exc).__name__}: {exc}"


def _field_type(schema_fields: dict[str, dict], field_name: str) -> str:
    return schema_fields.get(field_name, {}).get("type", "")


def _score_field_mapping(schema_fields: dict[str, dict]) -> tuple[str, str, str]:
    number_types = {"number", "percent", "currency", "rating", "singleLineText", "multilineText"}
    text_types = {"singleLineText", "multilineText", "richText"}
    score_field = ""
    if _field_type(schema_fields, "AI Score") in number_types:
        score_field = "AI Score"
    reason_field = ""
    if _field_type(schema_fields, "AI Score Reason") in text_types:
        reason_field = "AI Score Reason"
    warning = ""
    if not score_field and not reason_field:
        warning = "AI Score fields not found in Airtable. Lead saved successfully without AI scoring."
    elif not score_field:
        warning = "AI Score field not found in Airtable. Lead saved successfully without AI Score."
    elif not reason_field:
        warning = "AI Score Reason field not found in Airtable. Lead saved successfully without AI Score Reason."
    return score_field, reason_field, warning


def _linked_table_id(schema_fields: dict[str, dict], field_name: str) -> str:
    return schema_fields.get(field_name, {}).get("options", {}).get("linkedTableId", "")


def _find_or_create_linked_value(session: requests.Session, base_id: str, linked_table_id: str, value: str) -> str:
    linked_url = _base_url(base_id, linked_table_id)
    formula_value = value.replace("'", "\\'")
    response = _request_with_retry(
        session,
        "GET",
        linked_url,
        params={"maxRecords": 1, "filterByFormula": f"{{Name}}='{formula_value}'"},
    )
    records = response.json().get("records", [])
    if records:
        return records[0]["id"]
    response = _request_with_retry(session, "POST", linked_url, json={"fields": {"Name": value}})
    return response.json()["id"]


def _coerce_airtable_field_value(
    session: requests.Session,
    base_id: str,
    schema_fields: dict[str, dict],
    field_name: str,
    value,
):
    field_type = _field_type(schema_fields, field_name)
    if value in (None, ""):
        return None
    if field_type in {"number", "percent", "currency", "rating"}:
        return _airtable_number_or_none(value)
    if field_type == "checkbox":
        return checkbox_value(value)
    if field_type in {"date", "dateTime"}:
        return _airtable_date_or_none(value)
    if field_type == "multipleRecordLinks":
        if field_name in REQUIRED_FIELDS:
            return None
        linked_table_id = _linked_table_id(schema_fields, field_name)
        if not linked_table_id:
            return None
        return [_find_or_create_linked_value(session, base_id, linked_table_id, str(value))]
    if field_type == "singleSelect":
        choices = {
            choice.get("name", "")
            for choice in schema_fields.get(field_name, {}).get("options", {}).get("choices", [])
        }
        return value if str(value) in choices else None
    if field_type == "multipleSelects":
        choices = {
            choice.get("name", "")
            for choice in schema_fields.get(field_name, {}).get("options", {}).get("choices", [])
        }
        values = [clean_text(item) for item in str(value).split(",") if clean_text(item)]
        valid = [item for item in values if item in choices]
        return valid or None
    return value


def _apply_airtable_schema(
    session: requests.Session,
    base_id: str,
    fields: dict,
    schema_fields: dict[str, dict],
) -> tuple[dict, str]:
    if not schema_fields:
        return fields, "Airtable schema metadata unavailable; sending canonical fields only."

    score_field, reason_field, warning = _score_field_mapping(schema_fields)
    adjusted = {}
    computed_types = {"autoNumber", "barcode", "button", "createdBy", "createdTime", "externalSyncSource", "formula", "lastModifiedBy", "lastModifiedTime", "lookup", "rollup", "count"}
    for field_name, value in fields.items():
        if field_name not in schema_fields:
            continue
        if _field_type(schema_fields, field_name) in computed_types:
            continue
        field_type = _field_type(schema_fields, field_name)
        coerced_value = _coerce_airtable_field_value(session, base_id, schema_fields, field_name, value)
        if coerced_value is not None:
            adjusted[field_name] = coerced_value
        elif field_name in {"AI Score", "AI Score Reason"} and value not in (None, ""):
            warning = (warning + " " if warning else "") + f"{field_name} was not sent because Airtable field type '{field_type}' is incompatible."
    return adjusted, warning


def _split_location(value: str) -> tuple[str, str, str]:
    parts = [part.strip() for part in _clean(value).split(",") if part.strip()]
    city = parts[0] if parts else ""
    country = parts[-1] if len(parts) > 1 else ""
    address = ", ".join(parts)
    return city, country, address


def _lead_key(fields: dict[str, str]) -> tuple[str, str]:
    return (
        _clean(fields.get("Contact Email")).lower(),
        _clean(fields.get("Website")).rstrip("/").lower(),
    )


def _record_fields_from_lead(
    lead: dict,
    google_sheets_status: str = "",
    gmail_status: str = "",
) -> dict[str, str]:
    fields = canonicalize_lead(lead, google_sheets_status=google_sheets_status, gmail_status=gmail_status)
    for audit_field in AUDIT_COLUMNS:
        fields[audit_field] = clean_text(lead.get(audit_field, ""))
    debug_validation(fields)
    return _airtable_payload_fields(fields)


def _record_fields_from_follow_up(record: dict) -> dict[str, str]:
    fields = {
        "Business Name": _clean(record.get("company_name")),
        "Website": _clean(record.get("website")),
        "Contact Email": _clean(record.get("email")),
        "AI Company Summary": _clean(record.get("company_context")),
        "Lead Status": _airtable_lead_status(record.get("lead_status") or "Active"),
        "First Email Sent": _airtable_checkbox(record.get("first_email_sent")),
        "Follow-up 1 Status": _airtable_follow_up_status(record.get("follow_up_1_status")),
        "Follow-up 1 Date": _airtable_date_or_none(record.get("follow_up_1_date")),
        "Follow-up 2 Status": _airtable_follow_up_status(record.get("follow_up_2_status")),
        "Follow-up 2 Date": _airtable_date_or_none(record.get("follow_up_2_date")),
        "Last Contact Date": _airtable_date_or_none(record.get("last_contact_date")),
        "Gmail Status": _airtable_workflow_status(record.get("first_email_status")),
        "Last Updated": _now(),
    }
    return _airtable_payload_fields(fields)


def _formula_for_key(email: str, website: str) -> str:
    conditions = []
    if email:
        escaped_email = email.replace("'", "\\'")
        conditions.append(f"LOWER({{Contact Email}})='{escaped_email.lower()}'")
    if website:
        site = website.rstrip("/")
        escaped_site = site.replace("'", "\\'")
        escaped_site_slash = (site + "/").replace("'", "\\'")
        conditions.append(
            f"OR(LOWER({{Website}})='{escaped_site.lower()}',LOWER({{Website}})='{escaped_site_slash.lower()}')"
        )
    if not conditions:
        return "FALSE()"
    return "OR(" + ",".join(conditions) + ")"



def _airtable_response_body(response: requests.Response | None) -> str:
    if response is None:
        return ""
    try:
        return json.dumps(response.json(), indent=2, ensure_ascii=False)
    except ValueError:
        return response.text


def _airtable_error_message(response_body: str) -> str:
    try:
        payload = json.loads(response_body)
    except ValueError:
        return response_body
    error = payload.get("error", {}) if isinstance(payload, dict) else {}
    if isinstance(error, dict):
        return str(error.get("message") or error.get("type") or response_body)
    return str(error or response_body)


def _diagnostic_field_name(response_body: str, fields: dict) -> str:
    message = _airtable_error_message(response_body)
    patterns = (
        r'Field\s+"([^"]+)"',
        r'field\s+"([^"]+)"',
        r'column\s+"([^"]+)"',
        r'Cannot\s+parse\s+value\s+for\s+field\s+"([^"]+)"',
    )
    for pattern in patterns:
        match = re.search(pattern, message, re.IGNORECASE)
        if match:
            return match.group(1)
    for field_name in fields:
        if field_name and field_name.lower() in message.lower():
            return field_name
    return ""


def _airtable_allowed_values(field_schema: dict) -> list[str]:
    return [
        choice.get("name", "")
        for choice in field_schema.get("options", {}).get("choices", [])
        if choice.get("name")
    ]


def _airtable_type_label(field_type: str) -> str:
    labels = {
        "singleLineText": "Single Line Text",
        "multilineText": "Long Text",
        "richText": "Rich Text",
        "number": "Number",
        "percent": "Percent",
        "currency": "Currency",
        "rating": "Rating",
        "checkbox": "Checkbox",
        "singleSelect": "Single Select",
        "multipleSelects": "Multiple Select",
        "multipleRecordLinks": "Linked Records",
        "date": "Date",
        "dateTime": "Date/Time",
        "url": "URL",
        "email": "Email",
        "phoneNumber": "Phone Number",
        "createdTime": "Created Time (Computed)",
        "lastModifiedTime": "Last Modified Time (Computed)",
        "formula": "Formula (Computed)",
        "lookup": "Lookup (Computed)",
        "rollup": "Rollup (Computed)",
    }
    return labels.get(field_type, field_type or "Unknown")


def _airtable_suggested_fix(field_type: str, value, field_schema: dict) -> str:
    if field_type in {"number", "percent", "currency", "rating"}:
        return "Send a numeric value or NULL for this field."
    if field_type == "checkbox":
        return "Send True or False for this checkbox field."
    if field_type in {"date", "dateTime"}:
        return "Send an ISO date/date-time value or NULL."
    if field_type == "singleSelect":
        allowed = _airtable_allowed_values(field_schema)
        if allowed:
            return "Send one of the configured single-select values only."
        return "Add allowed select options in Airtable or send an existing option only."
    if field_type == "multipleSelects":
        return "Send a list of configured multi-select option names only."
    if field_type == "multipleRecordLinks":
        return "Send a list of linked Airtable record IDs, or create/find linked records first."
    if field_type in {"createdTime", "lastModifiedTime", "formula", "lookup", "rollup", "count", "autoNumber"}:
        return "Do not send values to computed Airtable fields; Airtable manages this field."
    if field_type == "url":
        return "Send a valid URL string or leave the field empty."
    if field_type == "email":
        return "Send a valid email string or leave the field empty."
    if field_type == "phoneNumber":
        return "Send a valid phone number string or leave the field empty."
    return "Verify this value matches the Airtable field type and options."


def _print_airtable_422_diagnostic(
    method: str,
    url: str,
    payload: dict,
    response: requests.Response | None,
    schema_fields: dict[str, dict] | None,
) -> None:
    response_body = _airtable_response_body(response)
    fields = payload.get("fields", {}) if isinstance(payload, dict) else {}
    field_name = _diagnostic_field_name(response_body, fields)
    field_schema = (schema_fields or {}).get(field_name, {})
    field_type = field_schema.get("type", "")
    allowed_values = _airtable_allowed_values(field_schema)
    value_sent = fields.get(field_name, "<unknown field>") if field_name else "<unknown field>"
    print("=" * 72)
    print("AIRTABLE HTTP 422 DIAGNOSTIC REPORT")
    print("=" * 72)
    print("Request:")
    print(f"{method} {url}")
    print("\nFull JSON payload being sent to Airtable:")
    print(json.dumps(payload, indent=2, ensure_ascii=False, default=str))
    print("\nAirtable complete response body:")
    print(response_body or "<empty response body>")
    print("\nField:")
    print(field_name or "UNKNOWN - Airtable response did not name a field.")
    print("\nType:")
    print(_airtable_type_label(field_type))
    print("\nValue Sent:")
    print(json.dumps(value_sent, indent=2, ensure_ascii=False, default=str))
    if allowed_values:
        print("\nAllowed Values:")
        for value in allowed_values:
            print(value)
    print("\nReason:")
    print(_airtable_error_message(response_body) or "HTTP 422 Unprocessable Entity")
    print("\nSuggested Fix:")
    print(_airtable_suggested_fix(field_type, value_sent, field_schema))
    print("=" * 72)

def _find_existing(session: requests.Session, url: str, fields: dict[str, str]) -> str:
    email, website = _lead_key(fields)
    response = _request_with_retry(
        session,
        "GET",
        url,
        params={
            "maxRecords": 1,
            "filterByFormula": _formula_for_key(email, website),
        },
    )
    records = response.json().get("records", [])
    return records[0]["id"] if records else ""


def _read_airtable_record(session: requests.Session, url: str, record_id: str, expected: dict) -> None:
    response = _request_with_retry(session, "GET", f"{url}/{record_id}")
    actual = response.json().get("fields", {})
    matches = all(actual.get(field) == expected.get(field) for field in expected if field in actual or expected.get(field) not in (None, ""))
    print(f"Read Back Airtable: {'PASS' if matches else 'FAIL'}")


def _upsert_fields(session: requests.Session, url: str, fields: dict[str, str], schema_fields: dict[str, dict] | None = None) -> tuple[str, bool]:
    record_id = _find_existing(session, url, fields)
    if record_id:
        payload = {"fields": fields}
        try:
            _request_with_retry(session, "PATCH", f"{url}/{record_id}", json=payload)
        except requests.HTTPError as exc:
            if exc.response is not None and exc.response.status_code == 422:
                _print_airtable_422_diagnostic("PATCH", f"{url}/{record_id}", payload, exc.response, schema_fields)
            raise
        return record_id, False
    payload = {"fields": fields}
    try:
        response = _request_with_retry(session, "POST", url, json=payload)
    except requests.HTTPError as exc:
        if exc.response is not None and exc.response.status_code == 422:
            _print_airtable_422_diagnostic("POST", url, payload, exc.response, schema_fields)
        raise
    return response.json()["id"], True


def verify_airtable_connection() -> tuple[bool, dict]:
    token, base_id, table_name = _config()
    missing = []
    if not token:
        missing.append("AIRTABLE_API_KEY")
    if not base_id:
        missing.append("AIRTABLE_BASE_ID")
    if not table_name:
        missing.append("AIRTABLE_TABLE_NAME")
    if missing:
        return False, {
            "connected": False,
            "total_records": 0,
            "last_sync_time": "",
            "sync_errors": "Missing Airtable configuration: " + ", ".join(missing),
            "created": 0,
            "updated": 0,
        }

    session = requests.Session()
    session.headers.update(_headers(token))
    url = _base_url(base_id, table_name)
    try:
        response = _request_with_retry(
            session,
            "GET",
            url,
            params={"maxRecords": 1, "fields[]": "Business Name"},
        )
        return True, {
            "connected": True,
            "total_records": len(response.json().get("records", [])),
            "last_sync_time": _now(),
            "sync_errors": "",
            "created": 0,
            "updated": 0,
        }
    except requests.HTTPError as exc:
        response = exc.response
        detail = str(exc)
        if response is not None:
            try:
                payload = response.json()
                error_value = payload.get("error", {})
                if isinstance(error_value, dict):
                    detail = error_value.get("message") or error_value.get("type") or response.text
                else:
                    detail = str(error_value)
            except ValueError:
                detail = response.text
            detail = f"HTTP {response.status_code}: {detail}"
        return False, {
            "connected": False,
            "total_records": 0,
            "last_sync_time": _now(),
            "sync_errors": f"Airtable connection failed: {detail}",
            "created": 0,
            "updated": 0,
        }
    except Exception as exc:
        return False, {
            "connected": False,
            "total_records": 0,
            "last_sync_time": _now(),
            "sync_errors": f"Airtable connection failed: {type(exc).__name__}: {exc}",
            "created": 0,
            "updated": 0,
        }


def sync_leads_to_airtable(
    leads: list[dict],
    google_sheets_status: str = "",
    gmail_status: str = "",
) -> tuple[bool, dict]:
    token, base_id, table_name = _config()
    if not airtable_connected():
        return verify_airtable_connection()
    verified, verify_status = verify_airtable_connection()
    if not verified:
        return False, verify_status
    stats = {
        "connected": True,
        "total_records": 0,
        "last_sync_time": _now(),
        "sync_errors": "",
        "sync_warnings": "",
        "created": 0,
        "updated": 0,
        "ai_score_field": "",
        "ai_score_reason_field": "",
    }
    session = requests.Session()
    session.headers.update(_headers(token))
    url = _base_url(base_id, table_name)
    schema_fields, schema_warning = _detect_airtable_schema(session, base_id, table_name)
    schema_fields, alignment_warning = _ensure_required_airtable_fields(session, base_id, table_name, schema_fields)
    score_field, reason_field, score_warning = _score_field_mapping(schema_fields)
    stats["ai_score_field"] = score_field
    stats["ai_score_reason_field"] = reason_field
    warnings = [warning for warning in (schema_warning, alignment_warning, score_warning) if warning]
    errors: list[str] = []
    for lead in leads:
        fields = _record_fields_from_lead(lead, google_sheets_status, gmail_status)
        print(f"AI Score Generated: {lead.get('AI Score', lead.get('AI Lead Score', ''))}")
        print(f"AI Score Reason: {lead.get('AI Score Reason', lead.get('Score Explanation', ''))}")
        fields, field_warning = _apply_airtable_schema(session, base_id, fields, schema_fields)
        if field_warning and field_warning not in warnings:
            warnings.append(field_warning)
        if _lead_key(fields) == ("", ""):
            continue
        try:
            record_id, created = _upsert_fields(session, url, fields, schema_fields)
            print(f"Airtable Save: AI Score = {fields.get('AI Score')}")
            print("Airtable Save: AI Score Reason = saved" if fields.get("AI Score Reason") else "Airtable Save: AI Score Reason = missing")
            print("Airtable Save: PASS")
            _read_airtable_record(session, url, record_id, fields)
            stats["created" if created else "updated"] += 1
        except Exception as exc:
            errors.append(f"{fields.get('Business Name') or fields.get('Website')}: {type(exc).__name__}: {exc}")
    stats["total_records"] = get_airtable_record_count()[1].get("total_records", 0)
    stats["sync_errors"] = "; ".join(errors)
    stats["sync_warnings"] = "; ".join(warnings)
    return not errors, stats


def sync_follow_up_records(records: list[dict]) -> tuple[bool, dict]:
    token, base_id, table_name = _config()
    if not airtable_connected():
        return verify_airtable_connection()
    verified, verify_status = verify_airtable_connection()
    if not verified:
        return False, verify_status
    stats = {"connected": True, "total_records": 0, "last_sync_time": _now(), "sync_errors": "", "created": 0, "updated": 0}
    session = requests.Session()
    session.headers.update(_headers(token))
    url = _base_url(base_id, table_name)
    errors: list[str] = []
    for record in records:
        fields = _record_fields_from_follow_up(record)
        if _lead_key(fields) == ("", ""):
            continue
        try:
            _, created = _upsert_fields(session, url, fields, schema_fields)
            stats["created" if created else "updated"] += 1
        except Exception as exc:
            errors.append(f"{fields.get('Business Name') or fields.get('Website')}: {type(exc).__name__}: {exc}")
    stats["total_records"] = get_airtable_record_count()[1].get("total_records", 0)
    stats["sync_errors"] = "; ".join(errors)
    return not errors, stats


def get_airtable_record_count() -> tuple[bool, dict]:
    token, base_id, table_name = _config()
    if not airtable_connected():
        return False, {
            "connected": False,
            "total_records": 0,
            "last_sync_time": "",
            "sync_errors": "Airtable is not configured.",
        }
    session = requests.Session()
    session.headers.update(_headers(token))
    url = _base_url(base_id, table_name)
    try:
        total = 0
        offset = None
        while True:
            params = {"pageSize": 100, "fields[]": "Business Name"}
            if offset:
                params["offset"] = offset
            response = _request_with_retry(session, "GET", url, params=params)
            payload = response.json()
            total += len(payload.get("records", []))
            offset = payload.get("offset")
            if not offset:
                break
        return True, {
            "connected": True,
            "total_records": total,
            "last_sync_time": _now(),
            "sync_errors": "",
        }
    except Exception as exc:
        return False, {
            "connected": True,
            "total_records": 0,
            "last_sync_time": _now(),
            "sync_errors": f"{type(exc).__name__}: {exc}",
        }

