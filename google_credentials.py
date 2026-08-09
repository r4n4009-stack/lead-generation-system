"""Google service-account credential loading for local and Vercel deployments."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from oauth2client.service_account import ServiceAccountCredentials


def service_account_credentials(scopes: list[str]):
    """Load credentials from JSON env vars on Vercel or a local JSON file."""
    raw = (
        os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON")
        or os.getenv("GOOGLE_APPLICATION_CREDENTIALS_JSON")
        or ""
    ).strip()
    if raw:
        try:
            payload: dict[str, Any] = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise RuntimeError("GOOGLE_SERVICE_ACCOUNT_JSON is not valid JSON.") from exc
        return ServiceAccountCredentials.from_json_keyfile_dict(payload, scopes)

    credential_path = os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "credentials.json")
    path = Path(credential_path)
    if not path.is_absolute():
        path = Path(__file__).resolve().parent / path
    if not path.exists():
        raise FileNotFoundError(
            "Google credentials are not configured. Set GOOGLE_SERVICE_ACCOUNT_JSON "
            "in Vercel or provide a local credentials JSON file."
        )
    return ServiceAccountCredentials.from_json_keyfile_name(str(path), scopes)
