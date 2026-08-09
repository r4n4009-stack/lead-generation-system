# TECH ABC Digital Agency Lead Intelligence

This project is a Vercel-ready lead-generation system. The browser dashboard is served as a static application from `public/`, while the preserved Python business logic is exposed through a FastAPI serverless function at `api/index.py`. The old Streamlit interface is retained as `legacy_streamlit_app.py` for reference only and is not an entrypoint.

## Preserved functionality

The migration keeps the existing public-web scraper, advanced city and category search, website contact validation, AI lead score fields, Google Sheets storage, Airtable synchronization, Gmail CSV reporting, website audits with downloadable PDF reports, outreach preparation and approval, first-email registration, two-step follow-up management, reply marking, and completed-lead tracking. The browser stores the current workspace result sets in local storage because Vercel Functions are stateless between requests; durable integration records continue to use Google Sheets and Airtable when configured.

## Project layout

| Path | Purpose |
| --- | --- |
| `public/index.html` | Vercel-served dashboard shell |
| `public/app.js` | Frontend state, rendering, CSV export, and API calls |
| `public/styles.css` | Responsive dark/light dashboard styling |
| `api/index.py` | FastAPI serverless entrypoint and `/api` routes |
| `scraper.py`, `advanced_engine.py` | Existing public-web discovery logic |
| `airtable_crm.py`, `gsheet.py` | Existing durable CRM and Sheets integrations |
| `outreach.py`, `follow_up.py`, `gmail_backend.py` | Existing email and follow-up workflows |
| `website_audit.py` | Existing website audit and PDF generation logic |
| `google_credentials.py` | Local-file and Vercel JSON credential loader |
| `vercel.json` | Function, rewrite, header, and bundle configuration |
| `legacy_streamlit_app.py` | Archived Streamlit UI; not used by Vercel |

## Local setup

Create a virtual environment, install the trimmed serverless dependency set, and copy `.env.example` to `.env`. For local Google Sheets access, either provide a local `credentials.json` file or set `GOOGLE_SERVICE_ACCOUNT_JSON` to the complete service-account JSON object. Start the API with `uvicorn api.index:app --reload --port 8000`. The static dashboard can be opened from `public/index.html` using a static server; for the closest Vercel behavior, use the Vercel CLI with `vercel dev` from the repository root.

The API can be smoke-tested with `curl http://localhost:8000/api/health`. The frontend expects the dashboard and API to share the same origin in deployment, so no production API URL needs to be hard-coded.

## Vercel deployment

Push the repository to GitHub, import it into Vercel, and keep the project root at the repository root. Use the default “Other” framework behavior represented by `"framework": null` in `vercel.json`; do not set the project to Streamlit. Vercel will detect `fastapi` from `requirements.txt`, load the `app` object from `api/index.py`, serve `public/` as static assets, route `/api/*` to the FastAPI function, and route all non-API paths to the dashboard entrypoint.

Add the environment variables in the following table to the Vercel project. Add them for Production and Preview as appropriate, and paste secrets only into Vercel’s encrypted environment-variable UI.

| Variable | Required for | Description |
| --- | --- | --- |
| `GOOGLE_SERVICE_ACCOUNT_JSON` | Google Sheets and follow-ups | Complete Google service-account JSON object on one line. Share the target sheet with the service-account email. |
| `GOOGLE_SHEET_ID` | Google Sheets and follow-ups | Spreadsheet ID. |
| `AIRTABLE_API_KEY` | Airtable sync | Airtable personal access token. |
| `AIRTABLE_BASE_ID` | Airtable sync | Airtable base ID. |
| `AIRTABLE_TABLE_NAME` | Airtable sync | Usually `Leads`, matching the Airtable table. |
| `GMAIL_ACCOUNT` | Sending email | Gmail mailbox address. |
| `GMAIL_PASSWORD` | Sending email | Gmail App Password, not the normal password. |
| `GMAIL_RECIPIENT` | Default reports | Default report recipient. |
| `BRAVE_SEARCH_API_KEY` | Preferred live search | Brave Search API key. |
| `SERPAPI_API_KEY` | Alternative live search | SerpAPI key. |
| `GOOGLE_SEARCH_API_KEY` | Google CSE search | Google Custom Search API key. |
| `GOOGLE_CSE_ID` | Google CSE search | Google Programmable Search Engine ID. |
| `CORS_ORIGINS` | Optional | Comma-separated allowed origins; `*` is suitable for the same-origin default. |
| `SCRAPER_LOG_LEVEL` | Optional | Defaults to `INFO`. |

The search-provider variables are alternatives used by the existing scraper. Configure at least one provider for live discovery. Google Sheets, Airtable, Gmail, and the other integrations are optional; the dashboard reports their actual configuration and integration errors rather than fabricating success.

## Important Vercel behavior

The root `app.py` was deliberately renamed to `legacy_streamlit_app.py` because Vercel automatically recognizes several conventional Python filenames as FastAPI entrypoints. The only deployed FastAPI entrypoint is `api/index.py`, which defines the top-level `app` object. Streamlit is no longer in `requirements.txt`, and `vercel.json` explicitly routes `/api/*` to the serverless API.

The scraper and website audit perform outbound HTTP requests and can take time on larger searches. `vercel.json` allows the API function to run for up to 300 seconds, subject to the Vercel plan’s own maximum duration. Vercel Functions are stateless, so the browser keeps the current unsaved workspace in local storage while the existing Google Sheets and Airtable integrations provide durable storage when configured.
