# GitHub and Vercel handoff

## Git commands

From the extracted project directory:

```bash
git init
git branch -M main
git remote add origin https://github.com/r4n4009-stack/lead-generation-system.git
git add .
git commit -m "Prepare lead generation system for Vercel"
git push -u origin main
```

If the repository already has the correct remote and history, use:

```bash
git add .
git commit -m "Finalize Vercel deployment preparation"
git push origin main
```

Do not commit `.env`, `credentials.json`, service-account JSON files, or any API keys. They are excluded by `.gitignore` and are not included in the final ZIP.

## Vercel steps

1. Open Vercel and choose **Add New Project**.
2. Import the existing GitHub repository.
3. Keep the repository root as the project root.
4. Select **Other** if Vercel asks for a framework. Do not select Streamlit.
5. Leave Build Command empty and leave Output Directory empty. The included `vercel.json` controls routing.
6. Add the environment variables listed below for Preview and Production.
7. Deploy a Preview first, verify the routes, and then promote the deployment to Production.

## Environment variables

| Variable | Required for | Value |
| --- | --- | --- |
| `BRAVE_SEARCH_API_KEY` | Live search | Brave Search API key; configure this or another supported search provider. |
| `SERPAPI_API_KEY` | Live search alternative | SerpAPI key. |
| `GOOGLE_SEARCH_API_KEY` | Google CSE alternative | Google Custom Search API key. |
| `GOOGLE_CSE_ID` | Google CSE alternative | Google Programmable Search Engine ID. |
| `GOOGLE_SERVICE_ACCOUNT_JSON` | Google Sheets and follow-ups | Complete Google service-account JSON object as one-line JSON. |
| `GOOGLE_SHEET_ID` | Google Sheets and follow-ups | Target Google Spreadsheet ID. |
| `AIRTABLE_API_KEY` | Airtable | Airtable personal access token. `AIRTABLE_TOKEN` is also accepted. |
| `AIRTABLE_BASE_ID` | Airtable | Airtable base ID. |
| `AIRTABLE_TABLE_NAME` | Airtable | Airtable table name, normally `Leads`. |
| `GMAIL_ACCOUNT` | Email, outreach, follow-ups | Sending Gmail address. `GMAIL_SENDER_EMAIL` is also accepted. |
| `GMAIL_PASSWORD` | Email, outreach, follow-ups | Gmail App Password. `GMAIL_APP_PASSWORD` is also accepted. |
| `GMAIL_RECIPIENT` | Gmail report default | Default report recipient. |
| `CORS_ORIGINS` | Optional | Defaults to `*`; use the production origin for a stricter policy. |
| `SCRAPER_LOG_LEVEL` | Optional | Defaults to `INFO`. |

At least one search provider is needed for live scraping. The Google, Airtable, and Gmail integrations are optional, but their workflows require their corresponding variables and permissions.

## Test after deployment

Open the dashboard at:

```text
https://YOUR-VERCEL-DOMAIN.vercel.app/
```

Check the FastAPI health route at:

```text
https://YOUR-VERCEL-DOMAIN.vercel.app/api/health
```

The response should include `"ok": true` and `"streamlit_entrypoint": false`. Check integration configuration at:

```text
https://YOUR-VERCEL-DOMAIN.vercel.app/api/config
```

Then run a small Preview scrape using a configured public-search provider. Only after verifying the Preview should you test Gmail, Airtable, and Google Sheets actions because those create external side effects.
