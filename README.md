# TECH ABC DIGITAL AGENCY Live Lead Generation

## Run

```powershell
py -m pip install -r requirements.txt
py -m streamlit run app.py
```

Enter a keyword/niche and location. The app searches current public web
results, opens each candidate business website, and checks its public homepage,
contact and about pages. It never creates demo companies, guessed emails,
placeholder phones, or fallback rows.

## Lead columns

Every real row has its own `Business Name`, `Website`, `Email`, `Phone`,
`Location`, `Category`, `Source URL`, `AI Score`, `AI Score Reason`, and scrape
date/time columns. A contact that is not published by the website is shown as
`Not found`.

## Integrations

Copy `.env.example` to `.env` and configure all values before using automatic
sync/reporting:

- `GOOGLE_APPLICATION_CREDENTIALS`: path to the service-account JSON file.
- `GOOGLE_SHEET_ID`: target sheet, shared with the service-account email.
- `GMAIL_ACCOUNT`, `GMAIL_PASSWORD`, and `GMAIL_RECIPIENT`.

Gmail requires a 16-character Google App Password, not the normal account
password. After a successful scrape, the app saves only the real rows to the
Sheet and emails that same table. It reports the actual integration error when
credentials, permissions, or SMTP settings are missing; it never claims a
send/save succeeded without success from Google or Gmail.

The app works only with publicly accessible pages and does not bypass logins,
CAPTCHAs, or website restrictions.
