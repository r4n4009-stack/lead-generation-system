# Vercel deployment checklist

## Repository state

The migrated project is ready to commit from the repository root. The old Streamlit file is now `legacy_streamlit_app.py`; there is no root `app.py`. The deployed FastAPI object is `app` in `api/index.py`. The static dashboard is in `public/`, and `vercel.json` routes `/api/*` to the serverless function and all other paths to `public/index.html`.

## Vercel project settings

Import the GitHub repository into Vercel with the repository root as the project root. Do not select Streamlit. Leave the framework as the default “Other” behavior. No build command or output-directory override is needed. Vercel will install `requirements.txt`, deploy `api/index.py`, and serve the static `public/` assets.

## Required variables by feature

| Feature | Vercel variables |
| --- | --- |
| Public live discovery | At least one of `BRAVE_SEARCH_API_KEY`, `SERPAPI_API_KEY`, or the pair `GOOGLE_SEARCH_API_KEY` and `GOOGLE_CSE_ID` |
| Google Sheets | `GOOGLE_SERVICE_ACCOUNT_JSON`, `GOOGLE_SHEET_ID` |
| Airtable | `AIRTABLE_API_KEY`, `AIRTABLE_BASE_ID`, `AIRTABLE_TABLE_NAME` |
| Gmail reports and outreach | `GMAIL_ACCOUNT`, `GMAIL_PASSWORD`, and optionally `GMAIL_RECIPIENT` |
| Optional runtime | `CORS_ORIGINS`, `SCRAPER_LOG_LEVEL` |

The existing modules also accept the compatibility aliases `AIRTABLE_TOKEN`, `GMAIL_SENDER_EMAIL`, `GMAIL_APP_PASSWORD`, and `GOOGLE_APPLICATION_CREDENTIALS_JSON`. Prefer the names in the main table for a new Vercel project. For Gmail, use a Google App Password. For Google Sheets, paste the complete service-account JSON object into `GOOGLE_SERVICE_ACCOUNT_JSON` and share the spreadsheet with the service account’s email address.

## Local verification completed

The project passed Python compilation for the API and preserved business modules, JavaScript syntax validation, FastAPI import and route discovery, FastAPI TestClient smoke tests for `/api/health`, `/api/config`, and empty audit handling, a real Uvicorn API check, a static `public/index.html` HTTP check, and JSON validation of `vercel.json`.

Searches, scraping, Gmail sends, Airtable writes, and Google Sheets writes were not triggered automatically because they require the user’s live credentials and external side effects. They should be tested after adding Vercel Preview environment variables.
