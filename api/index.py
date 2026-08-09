from __future__ import annotations

import base64
import os
import sys
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from advanced_engine import discover_cities, run_advanced_lead_generation
from airtable_crm import (
    get_airtable_record_count,
    sync_follow_up_records,
    sync_leads_to_airtable,
    verify_airtable_connection,
)
from follow_up import (
    cancel_replied_follow_ups,
    load_follow_up_records,
    mark_lead_replied,
    refresh_due_follow_ups,
    register_first_email_sent,
    save_follow_up_records,
    send_approved_follow_up,
)
from gmail_backend import send_email_report
from gsheet import save_advanced_leads_to_google_sheet, save_to_google_sheet
from outreach import prepare_outreach_for_leads, save_outreach_results, send_approved_outreach
from scraper import ScraperError, autonomous_market_deep_scrape
from website_audit import audit_leads, generate_pdf_report

app = FastAPI(title="TECH ABC Digital Agency Lead Intelligence API", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in os.getenv("CORS_ORIGINS", "*").split(",") if origin.strip()],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


class ScrapeRequest(BaseModel):
    platform: str = "Public web"
    keyword: str = Field(min_length=1)
    location: str = ""


class AdvancedRequest(BaseModel):
    country: str = Field(min_length=1)
    state: str = ""
    city: str = ""
    category: str = ""
    keyword: str = ""


class LeadsRequest(BaseModel):
    leads: list[dict[str, Any]] = Field(default_factory=list)


class ReportRequest(LeadsRequest):
    recipient: str | None = None


class AuditRequest(LeadsRequest):
    source: str = "live"


class DraftRequest(BaseModel):
    draft: dict[str, Any]
    recipient: str | None = None


class FollowUpAction(BaseModel):
    record: dict[str, Any]
    number: int = Field(default=1, ge=1, le=2)


class FollowUpSaveRequest(BaseModel):
    records: list[dict[str, Any]] = Field(default_factory=list)


class AirtableSyncRequest(BaseModel):
    live_leads: list[dict[str, Any]] = Field(default_factory=list)
    advanced_leads: list[dict[str, Any]] = Field(default_factory=list)
    follow_ups: list[dict[str, Any]] = Field(default_factory=list)


def _error(exc: Exception) -> HTTPException:
    if isinstance(exc, ScraperError):
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=500, detail=f"{type(exc).__name__}: {exc}")


def _integration_status(leads: list[dict[str, Any]], *, advanced: bool = False) -> dict[str, Any]:
    sheets_ok, sheets_message = (
        save_advanced_leads_to_google_sheet(leads)
        if advanced
        else save_to_google_sheet(leads)
    )
    airtable_ok, airtable_status = sync_leads_to_airtable(
        leads,
        google_sheets_status=sheets_message,
        gmail_status="Not started",
    )
    return {
        "google_sheets": {"ok": sheets_ok, "message": sheets_message},
        "airtable": {"ok": airtable_ok, "status": airtable_status},
    }


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {"ok": True, "service": "lead-generation-system", "streamlit_entrypoint": False}


@app.get("/api/config")
def config_status() -> dict[str, Any]:
    configured = {
        "GOOGLE_SHEET_ID": bool(os.getenv("GOOGLE_SHEET_ID", "").strip()),
        "GOOGLE_SERVICE_ACCOUNT_JSON": bool(
            os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
            or os.getenv("GOOGLE_APPLICATION_CREDENTIALS_JSON", "").strip()
            or os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "").strip()
        ),
        "AIRTABLE_API_KEY": bool(
            os.getenv("AIRTABLE_API_KEY", "").strip()
            or os.getenv("AIRTABLE_TOKEN", "").strip()
        ),
        "AIRTABLE_BASE_ID": bool(os.getenv("AIRTABLE_BASE_ID", "").strip()),
        "AIRTABLE_TABLE_NAME": bool(os.getenv("AIRTABLE_TABLE_NAME", "Leads").strip()),
        "GMAIL_ACCOUNT": bool(
            os.getenv("GMAIL_ACCOUNT", "").strip()
            or os.getenv("GMAIL_SENDER_EMAIL", "").strip()
        ),
        "GMAIL_PASSWORD": bool(
            os.getenv("GMAIL_PASSWORD", "").strip()
            or os.getenv("GMAIL_APP_PASSWORD", "").strip()
        ),
        "GMAIL_RECIPIENT": bool(os.getenv("GMAIL_RECIPIENT", "").strip()),
        "BRAVE_SEARCH_API_KEY": bool(os.getenv("BRAVE_SEARCH_API_KEY", "").strip()),
        "SERPAPI_API_KEY": bool(os.getenv("SERPAPI_API_KEY", "").strip()),
        "GOOGLE_SEARCH_API_KEY": bool(os.getenv("GOOGLE_SEARCH_API_KEY", "").strip()),
        "GOOGLE_CSE_ID": bool(os.getenv("GOOGLE_CSE_ID", "").strip()),
    }
    return {"configured": configured}


@app.post("/api/scrape")
def scrape(request: ScrapeRequest) -> dict[str, Any]:
    try:
        leads = autonomous_market_deep_scrape(request.platform, request.keyword, request.location)
        drafts = prepare_outreach_for_leads(leads) if leads else []
        if drafts:
            save_outreach_results(drafts)
        integrations = _integration_status(leads) if leads else {
            "google_sheets": {"ok": True, "message": "No real leads were found."},
            "airtable": {"ok": True, "status": {}},
        }
        return {"leads": leads, "outreach_drafts": drafts, "integrations": integrations}
    except Exception as exc:
        raise _error(exc)


@app.post("/api/report")
def report(request: ReportRequest) -> dict[str, Any]:
    try:
        ok, message = send_email_report(request.leads, request.recipient)
        return {"ok": ok, "message": message}
    except Exception as exc:
        raise _error(exc)


@app.post("/api/audit")
def audit(request: AuditRequest) -> dict[str, Any]:
    try:
        audits = audit_leads(request.leads)
        reports: list[dict[str, str]] = []
        for item in audits:
            path = generate_pdf_report(item, output_dir="/tmp/lead-audit-reports")
            report_bytes = Path(path).read_bytes()
            reports.append({
                "filename": Path(path).name,
                "content_type": "application/pdf",
                "data_base64": base64.b64encode(report_bytes).decode("ascii"),
            })
        return {"audits": audits, "reports": reports, "source": request.source}
    except Exception as exc:
        raise _error(exc)


@app.post("/api/advanced")
def advanced(request: AdvancedRequest) -> dict[str, Any]:
    try:
        cities = discover_cities(request.country, request.state, request.city)
        leads = run_advanced_lead_generation(
            request.country, request.state, request.city, request.category, request.keyword
        )
        integrations = _integration_status(leads, advanced=True) if leads else {
            "google_sheets": {"ok": True, "message": "No verified public business data found."},
            "airtable": {"ok": True, "status": {}},
        }
        return {"cities": cities, "leads": leads, "integrations": integrations}
    except Exception as exc:
        raise _error(exc)


@app.post("/api/outreach/prepare")
def outreach_prepare(request: LeadsRequest) -> dict[str, Any]:
    try:
        drafts = prepare_outreach_for_leads(request.leads)
        saved, message = save_outreach_results(drafts)
        return {"drafts": drafts, "saved": saved, "message": message}
    except Exception as exc:
        raise _error(exc)


@app.post("/api/outreach/send")
def outreach_send(request: DraftRequest) -> dict[str, Any]:
    try:
        result = send_approved_outreach(request.draft, request.recipient)
        save_outreach_results([result])
        follow_up_record = None
        follow_up_message = ""
        if result.get("status") == "Sent":
            registered, follow_up_message = register_first_email_sent(result)
            if registered:
                records, load_error = load_follow_up_records()
                if not load_error:
                    follow_up_record = next(
                        (
                            item for item in records
                            if str(item.get("email", "")).strip().lower() == str(result.get("email", "")).strip().lower()
                            and str(item.get("website", "")).strip().rstrip("/").lower() == str(result.get("website", "")).strip().rstrip("/").lower()
                        ),
                        None,
                    )
        return {"result": result, "follow_up_record": follow_up_record, "follow_up_message": follow_up_message}
    except Exception as exc:
        raise _error(exc)


@app.post("/api/airtable/verify")
def airtable_verify() -> dict[str, Any]:
    try:
        ok, status = verify_airtable_connection()
        return {"ok": ok, "status": status}
    except Exception as exc:
        raise _error(exc)


@app.post("/api/airtable/count")
def airtable_count() -> dict[str, Any]:
    try:
        ok, status = get_airtable_record_count()
        return {"ok": ok, "status": status}
    except Exception as exc:
        raise _error(exc)


@app.post("/api/airtable/sync")
def airtable_sync(request: AirtableSyncRequest) -> dict[str, Any]:
    try:
        messages: list[str] = []
        status: dict[str, Any] = {}
        ok = True
        if request.live_leads:
            item_ok, status = sync_leads_to_airtable(request.live_leads, google_sheets_status="Manual dashboard sync")
            ok = ok and item_ok
            messages.append("live leads")
        if request.advanced_leads:
            item_ok, status = sync_leads_to_airtable(request.advanced_leads, google_sheets_status="Manual dashboard sync")
            ok = ok and item_ok
            messages.append("advanced leads")
        if request.follow_ups:
            item_ok, status = sync_follow_up_records(request.follow_ups)
            ok = ok and item_ok
            messages.append("follow-ups")
        if not messages:
            item_ok, status = get_airtable_record_count()
            ok = ok and item_ok
        return {"ok": ok, "status": status, "synced": messages}
    except Exception as exc:
        raise _error(exc)


@app.post("/api/followups/load")
def followups_load(check_replies: bool = False) -> dict[str, Any]:
    try:
        records, message = load_follow_up_records()
        if message:
            return {"records": records, "message": message, "saved": False}
        if check_replies:
            records = cancel_replied_follow_ups(records)
        records = refresh_due_follow_ups(records)
        saved, save_message = save_follow_up_records(records)
        if saved:
            sync_follow_up_records(records)
        return {"records": records, "message": save_message, "saved": saved}
    except Exception as exc:
        raise _error(exc)


@app.post("/api/followups/save")
def followups_save(request: FollowUpSaveRequest) -> dict[str, Any]:
    try:
        saved, message = save_follow_up_records(request.records)
        status = None
        if saved:
            _, status = sync_follow_up_records(request.records)
        return {"saved": saved, "message": message, "airtable": status}
    except Exception as exc:
        raise _error(exc)


@app.post("/api/followups/send")
def followups_send(request: FollowUpAction) -> dict[str, Any]:
    try:
        result = send_approved_follow_up(request.record, request.number)
        records, load_error = load_follow_up_records()
        if load_error:
            return {"record": result, "saved": False, "message": load_error}
        key = (str(result.get("email", "")).strip().lower(), str(result.get("website", "")).strip().rstrip("/").lower())
        replaced = False
        for index, item in enumerate(records):
            item_key = (str(item.get("email", "")).strip().lower(), str(item.get("website", "")).strip().rstrip("/").lower())
            if item_key == key:
                records[index] = result
                replaced = True
                break
        if not replaced:
            records.append(result)
        saved, message = save_follow_up_records(records)
        if saved:
            sync_follow_up_records(records)
        return {"record": result, "saved": saved, "message": message}
    except Exception as exc:
        raise _error(exc)


@app.post("/api/followups/replied")
def followups_replied(request: FollowUpSaveRequest) -> dict[str, Any]:
    if len(request.records) != 1:
        raise HTTPException(status_code=400, detail="Send exactly one follow-up record.")
    try:
        result = mark_lead_replied(request.records[0])
        records, load_error = load_follow_up_records()
        if load_error:
            return {"record": result, "saved": False, "message": load_error}
        key = (str(result.get("email", "")).strip().lower(), str(result.get("website", "")).strip().rstrip("/").lower())
        replaced = False
        for index, item in enumerate(records):
            item_key = (str(item.get("email", "")).strip().lower(), str(item.get("website", "")).strip().rstrip("/").lower())
            if item_key == key:
                records[index] = result
                replaced = True
                break
        if not replaced:
            records.append(result)
        saved, message = save_follow_up_records(records)
        if saved:
            sync_follow_up_records(records)
        return {"record": result, "saved": saved, "message": message}
    except Exception as exc:
        raise _error(exc)
