"""Outreach preparation and approved sending for real scraped leads."""

from __future__ import annotations

import os
import re
import smtplib
import time
from dataclasses import dataclass, asdict
from hashlib import sha1
from datetime import datetime
from email.mime.text import MIMEText
from html import unescape
from urllib.parse import urljoin, urlparse

import gspread
import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv
from gspread.exceptions import WorksheetNotFound
from oauth2client.service_account import ServiceAccountCredentials

load_dotenv()

OUTREACH_COLUMNS = [
    "Company Name",
    "Website",
    "Email",
    "Outreach Status",
    "Email Subject",
    "Date Sent",
    "Time Sent",
]
OUTREACH_LOG_COLUMNS = OUTREACH_COLUMNS + ["Error Message"]
OUTREACH_WORKSHEET_NAME = "Outreach"
GOOGLE_SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36"
TIMEOUT_SECONDS = 12
EMAIL_RE = re.compile(r"(?<![\w.+-])[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,63}(?![\w.-])", re.I)


@dataclass
class OutreachDraft:
    company_name: str
    website: str
    email: str
    status: str
    subject: str
    body: str
    learned: list[str]
    log: list[str]
    error_message: str = ""
    date_sent: str = ""
    time_sent: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def _session() -> requests.Session:
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9"})
    return session


def _clean_text(value: str) -> str:
    value = unescape(value or "")
    value = re.sub(r"\{\{.*?\}\}", " ", value)
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def _fetch_page(session: requests.Session, url: str) -> tuple[str, BeautifulSoup | None, str]:
    try:
        response = session.get(url, timeout=TIMEOUT_SECONDS, allow_redirects=True)
        content_type = response.headers.get("content-type", "")
        if response.status_code >= 400:
            return response.url, None, f"HTTP {response.status_code}"
        if "text/html" not in content_type and "application/xhtml" not in content_type and content_type:
            return response.url, None, f"Unsupported content type: {content_type}"
        return response.url, BeautifulSoup(response.text, "html.parser"), ""
    except Exception as exc:
        return url, None, f"{type(exc).__name__}: {exc}"


def _page_text(soup: BeautifulSoup | None) -> str:
    if soup is None:
        return ""
    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()
    return _clean_text(soup.get_text(" "))


def _title(soup: BeautifulSoup | None) -> str:
    if soup is None:
        return ""
    if soup.title and soup.title.string:
        return _clean_text(soup.title.string)
    heading = soup.find(["h1", "h2"])
    return _clean_text(heading.get_text(" ")) if heading else ""


def _candidate_page_links(base_url: str, soup: BeautifulSoup | None, words: tuple[str, ...]) -> list[str]:
    links: list[str] = []
    if soup is not None:
        for anchor in soup.find_all("a", href=True):
            text = _clean_text(anchor.get_text(" ")).lower()
            href = anchor["href"].lower()
            if any(word in text or word in href for word in words):
                links.append(urljoin(base_url, anchor["href"]))
    for word in words:
        links.append(urljoin(base_url, f"/{word}"))
    unique: list[str] = []
    seen: set[str] = set()
    base_host = urlparse(base_url).netloc.lower()
    for link in links:
        parsed = urlparse(link)
        if parsed.scheme not in {"http", "https"} or parsed.netloc.lower() != base_host:
            continue
        normalized = parsed._replace(fragment="", query="").geturl()
        if normalized not in seen:
            unique.append(normalized)
            seen.add(normalized)
    return unique[:4]


def _public_emails(text: str, soup: BeautifulSoup | None) -> list[str]:
    emails = {email.strip(" .,;:()[]{}<>\"'").lower() for email in EMAIL_RE.findall(text or "")}
    if soup is not None:
        for anchor in soup.find_all("a", href=True):
            href = anchor["href"].strip()
            if href.lower().startswith("mailto:"):
                emails.add(href.split(":", 1)[1].split("?", 1)[0].strip().lower())
    blocked_prefixes = ("example@", "test@", "name@", "you@", "your@", "privacy@", "noreply@", "no-reply@")
    return sorted(email for email in emails if EMAIL_RE.fullmatch(email) and not email.startswith(blocked_prefixes))


def _best_company_name(lead: dict[str, str], homepage_title: str) -> str:
    lead_name = _clean_text(str(lead.get("Business Name", "")))
    if lead_name:
        return lead_name.split(":")[0].strip()
    title = homepage_title.split("|")[0].split("-")[0].strip()
    title = title.split(":")[0].strip()
    return title or _clean_text(str(lead.get("Website", ""))).rstrip("/")


def _meta_content(soup: BeautifulSoup | None, *names: str) -> str:
    if soup is None:
        return ""
    lowered = {name.lower() for name in names}
    for tag in soup.find_all("meta"):
        key = (tag.get("name") or tag.get("property") or "").lower()
        if key in lowered:
            return _clean_text(tag.get("content", ""))
    return ""


def _social_links(soup: BeautifulSoup | None) -> list[str]:
    if soup is None:
        return []
    networks = ("linkedin.com", "facebook.com", "instagram.com", "youtube.com", "x.com", "twitter.com", "tiktok.com")
    found: list[str] = []
    for anchor in soup.find_all("a", href=True):
        href = anchor["href"].strip()
        if any(network in href.lower() for network in networks) and href not in found:
            found.append(href)
    return found[:5]


def _detect_services(text: str, category: str) -> list[str]:
    candidates = [
        "web design", "seo", "branding", "marketing", "ecommerce", "development", "hosting",
        "strategy", "consulting", "advertising", "content", "analytics", "maintenance",
        "lead generation", "automation", "social media", "ppc", "local seo", "copywriting",
    ]
    lowered = text.lower()
    services = [item.title() for item in candidates if item in lowered]
    if category and category.lower() not in lowered:
        services.insert(0, category.title())
    return services[:7]


def _detect_stack(homepage: BeautifulSoup | None, html_text: str) -> list[str]:
    stack: list[str] = []
    lowered = html_text.lower()
    markers = {
        "WordPress": ("wp-content", "wp-includes"),
        "Shopify": ("cdn.shopify", "myshopify"),
        "Webflow": ("webflow",),
        "Wix": ("wixstatic", "wix.com"),
        "Squarespace": ("squarespace",),
        "React": ("react", "__next_data__"),
        "Google Analytics": ("gtag(", "google-analytics", "googletagmanager"),
        "HubSpot": ("hubspot",),
    }
    for label, needles in markers.items():
        if any(needle in lowered for needle in needles):
            stack.append(label)
    if homepage is not None:
        generator = _meta_content(homepage, "generator")
        if generator and generator not in stack:
            stack.append(generator)
    return stack[:6]


def _has_schema(soup: BeautifulSoup | None) -> bool:
    if soup is None:
        return False
    if soup.find("script", attrs={"type": "application/ld+json"}):
        return True
    return bool(soup.find(attrs={"itemscope": True}))


def _cta_quality(soup: BeautifulSoup | None, text: str) -> str:
    if soup is None:
        return "unclear because the homepage could not be read"
    cta_terms = ("contact", "book", "schedule", "quote", "consultation", "call", "start", "demo", "estimate")
    cta_links = []
    for anchor in soup.find_all("a", href=True):
        label = _clean_text(anchor.get_text(" ")).lower()
        href = anchor["href"].lower()
        if any(term in label or term in href for term in cta_terms):
            cta_links.append(label or href)
    if len(cta_links) >= 3:
        return "strong, with several visible conversion paths"
    if cta_links:
        return "present, but could be made more prominent and specific"
    if any(term in text.lower() for term in cta_terms):
        return "mentioned in copy, but not strongly exposed as a click path"
    return "weak or hard to find"


def _trust_signals(text: str) -> list[str]:
    signals = []
    lowered = text.lower()
    checks = [
        ("case studies", "case studies"),
        ("testimonials", "testimonials"),
        ("reviews", "reviews"),
        ("portfolio", "portfolio"),
        ("awards", "awards"),
        ("certified", "certifications"),
        ("years", "experience claims"),
        ("clients", "client references"),
    ]
    for needle, label in checks:
        if needle in lowered and label not in signals:
            signals.append(label)
    return signals[:5]


def _website_analysis(company_name: str, homepage_url: str, homepage: BeautifulSoup | None, page_data: dict[str, tuple[str, BeautifulSoup | None, str]], lead: dict[str, str]) -> dict:
    homepage_text = _page_text(homepage)
    about_url, about_soup, _ = page_data.get("about", ("", None, ""))
    contact_url, contact_soup, _ = page_data.get("contact", ("", None, ""))
    about_text = _page_text(about_soup)
    contact_text = _page_text(contact_soup)
    combined = " ".join([homepage_text, about_text, contact_text])
    description = _meta_content(homepage, "description", "og:description")
    title = _title(homepage)
    services = _detect_services(combined, str(lead.get("Category", "")))
    stack = _detect_stack(homepage, str(homepage) if homepage is not None else "")
    socials = _social_links(homepage) + [link for link in _social_links(contact_soup) if link not in _social_links(homepage)]
    trust = _trust_signals(combined)
    has_schema = _has_schema(homepage)
    has_viewport = bool(homepage and homepage.find("meta", attrs={"name": "viewport"}))
    images_without_alt = 0
    if homepage is not None:
        images_without_alt = sum(1 for img in homepage.find_all("img")[:25] if not _clean_text(img.get("alt", "")))
    forms = len(homepage.find_all("form")) if homepage is not None else 0
    seo_issues = []
    if not description:
        seo_issues.append("missing meta description")
    if not title or len(title) < 15:
        seo_issues.append("thin page title")
    if not has_schema:
        seo_issues.append("missing structured schema")
    if images_without_alt >= 4:
        seo_issues.append("several images missing alt text")
    speed_observations = []
    if homepage is not None:
        scripts = len(homepage.find_all("script"))
        styles = len(homepage.find_all("link", rel=lambda value: value and "stylesheet" in value))
        if scripts > 20:
            speed_observations.append("many scripts on the homepage")
        if styles > 8:
            speed_observations.append("multiple stylesheet requests")
        if not speed_observations:
            speed_observations.append("no obvious heavy front-end footprint from HTML inspection")
    mobile = "has a mobile viewport tag" if has_viewport else "missing a clear mobile viewport tag"
    cta = _cta_quality(homepage, homepage_text)
    maps = "present" if "google.com/maps" in combined.lower() or "goo.gl/maps" in combined.lower() else "not detected"
    strengths = []
    if services:
        strengths.append(f"clear service focus around {', '.join(services[:3])}")
    if trust:
        strengths.append(f"trust signals such as {', '.join(trust[:3])}")
    if contact_soup is not None or contact_text:
        strengths.append("a discoverable contact path")
    if not strengths:
        strengths.append("an active public website with identifiable positioning")
    weaknesses = []
    weaknesses.extend(seo_issues[:3])
    if "weak" in cta or "not strongly" in cta:
        weaknesses.append("CTA path could be stronger")
    if maps == "not detected":
        weaknesses.append("Google Maps presence was not obvious from the pages reviewed")
    if not socials:
        weaknesses.append("social proof links were not easy to find")
    return {
        "company_name": company_name,
        "industry": lead.get("Category", ""),
        "services": services,
        "about_page": about_url,
        "homepage": homepage_url,
        "contact_page": contact_url,
        "technology_stack": stack,
        "seo_issues": seo_issues,
        "missing_metadata": not bool(description),
        "missing_schema": not has_schema,
        "website_speed_observations": speed_observations,
        "mobile_friendliness_observations": mobile,
        "broken_ux_elements": ["no visible form on homepage" if forms == 0 else "forms are present and should be tested for friction"],
        "trust_signals": trust,
        "call_to_action_quality": cta,
        "social_links": socials[:5],
        "google_maps_presence": maps,
        "business_strengths": strengths[:4],
        "business_weaknesses": weaknesses[:5],
        "meta_description": description,
    }


def _summary_from_analysis(analysis: dict) -> str:
    services = ", ".join(analysis["services"][:3]) or analysis.get("industry") or "its market"
    strengths = "; ".join(analysis["business_strengths"][:2])
    opportunities = "; ".join(analysis["business_weaknesses"][:3]) or "a few conversion and trust details could be tightened"
    return _clean_text(
        f"{analysis['company_name']} appears to operate in {services}. The site shows {strengths}. "
        f"The main opportunities are {opportunities}. CTA quality is {analysis['call_to_action_quality']}, "
        f"mobile observation: {analysis['mobile_friendliness_observations']}."
    )


def _score_level(score: int) -> str:
    if score >= 90:
        return "Excellent"
    if score >= 80:
        return "Very Good"
    if score >= 70:
        return "Good"
    if score >= 60:
        return "Average"
    if score >= 40:
        return "Needs Improvement"
    return "Poor"


def _lead_score(analysis: dict) -> tuple[int, str]:
    score = 50
    score += 8 if analysis["business_strengths"] else 0
    score += 7 if analysis["services"] else 0
    score += 6 if analysis["contact_page"] else 0
    score += 6 if analysis["trust_signals"] else 0
    score += 5 if analysis["social_links"] else 0
    score += 5 if analysis["mobile_friendliness_observations"] == "has a mobile viewport tag" else -6
    score += 6 if not analysis["missing_metadata"] else -8
    score += 5 if not analysis["missing_schema"] else -6
    score += 4 if analysis["google_maps_presence"] == "present" else -3
    score += 5 if "strong" in analysis["call_to_action_quality"] else 0
    score -= min(len(analysis["business_weaknesses"]) * 4, 18)
    score = max(0, min(100, score))
    strengths = ", ".join(analysis["business_strengths"][:2]) or "a reachable public website"
    gaps = ", ".join(analysis["business_weaknesses"][:3]) or "only minor optimization gaps were visible from the public pages reviewed"
    explanation = (
        f"The website received a {_score_level(score).lower()} AI Score because it shows {strengths}. "
        f"The evaluation also found {gaps}. "
        f"CTA quality is {analysis['call_to_action_quality']}, and mobile readiness is {analysis['mobile_friendliness_observations']}."
    )
    return score, explanation


def _learned_points_from_analysis(analysis: dict) -> list[str]:
    points = []
    points.extend(analysis["business_strengths"][:2])
    points.extend(analysis["business_weaknesses"][:3])
    if analysis["technology_stack"]:
        points.append("technology stack detected: " + ", ".join(analysis["technology_stack"][:3]))
    return points[:6]


def _safe_company_name(company_name: str) -> str:
    return re.sub(r"\s*(®|™|©)\s*", "", company_name or "").strip()


def _email_opportunities(analysis: dict) -> list[str]:
    opportunities = list(dict.fromkeys(analysis["business_weaknesses"]))
    if len(opportunities) < 3 and analysis["call_to_action_quality"] != "strong, with several visible conversion paths":
        opportunities.append("CTA visibility could be improved so visitors can identify the next step faster")
    if len(opportunities) < 3 and not analysis["trust_signals"]:
        opportunities.append("Adding visible reviews, case studies, or portfolio proof could increase visitor trust")
    if len(opportunities) < 3 and analysis["mobile_friendliness_observations"] == "has a mobile viewport tag":
        opportunities.append("Mobile conversion paths can still be reviewed to make forms and buttons easier to use")
    if len(opportunities) < 3:
        opportunities.append("Internal links can be strengthened to guide visitors toward key service and contact pages")
    return opportunities[:3]


def _build_email(company_name: str, website: str, analysis: dict, score: int) -> tuple[str, str]:
    company_name = _safe_company_name(company_name)
    strengths = analysis["business_strengths"] or ["an active public website with clear business information"]
    opportunities = _email_opportunities(analysis)
    subject_options = [
        f"Website observations for {company_name}",
        f"Growth opportunities for {company_name}",
        f"Website audit notes for {company_name}",
    ]
    subject = subject_options[int(sha1((company_name + website).encode("utf-8")).hexdigest(), 16) % len(subject_options)]
    opp_lines = "\n\n".join(f"{index}.\n{item.rstrip('.')}." for index, item in enumerate(opportunities, start=1))
    body = (
        f"Hello {company_name} team,\n\n"
        f"I reviewed your website and noticed {strengths[0]}. It gives visitors a useful first impression and makes the business easier to understand from the public pages available.\n\n"
        f"While reviewing your website, I noticed a few opportunities that may help improve your online visibility and conversions.\n\n"
        f"{opp_lines}\n\n"
        f"Improving these areas can help search engines understand the site more clearly, make the user journey easier, and increase the number of visitors who take the next step. "
        f"It can also build more trust before a prospect decides to contact your team.\n\n"
        f"I'd be happy to share a short prioritized website audit that you can use free of charge.\n\n"
        f"Would it be helpful if I sent it over?\n\n"
        f"Best regards,\n"
        f"TECH ABC DIGITAL AGENCY"
    )
    return subject, body

def prepare_outreach_for_leads(leads: list[dict[str, str]]) -> list[dict]:
    session = _session()
    drafts: list[dict] = []
    for lead in leads:
        website = _clean_text(str(lead.get("Website", "")))
        if not website:
            drafts.append(OutreachDraft("", "", "", "Failed", "", "", [], ["Failed"], "Missing website").to_dict())
            continue
        homepage_url, homepage, homepage_error = _fetch_page(session, website)
        emails = _public_emails(_page_text(homepage), homepage)
        logs = ["Prepared", "Analyzed homepage"]
        page_data: dict[str, tuple[str, BeautifulSoup | None, str]] = {}

        for page_url in _candidate_page_links(homepage_url, homepage, ("about", "contact")):
            fetched_url, soup, error = _fetch_page(session, page_url)
            label = "about" if "about" in page_url.lower() else "contact" if "contact" in page_url.lower() else "page"
            if label in {"about", "contact"} and label not in page_data:
                page_data[label] = (fetched_url, soup, error)
            if soup is None:
                logs.append(f"Read failed: {fetched_url} ({error})")
                continue
            text = _page_text(soup)
            logs.append(f"Analyzed {label} page")
            emails.extend(email for email in _public_emails(text, soup) if email not in emails)

        company_name = _best_company_name(lead, _title(homepage))
        if homepage is None:
            drafts.append(OutreachDraft(
                company_name, website, "", "Failed", "", "", [], logs + ["Failed"], homepage_error
            ).to_dict())
            continue

        analysis = _website_analysis(company_name, homepage_url, homepage, page_data, lead)
        summary = _summary_from_analysis(analysis)
        score, score_explanation = _lead_score(analysis)
        learned = _learned_points_from_analysis(analysis)
        subject, body = _build_email(company_name, homepage_url, analysis, score)

        lead["Business Name"] = lead.get("Business Name") or company_name
        lead["Professional AI Summary"] = summary
        lead["Company Summary"] = summary
        lead["AI Score"] = str(score)
        lead["AI Score Reason"] = score_explanation
        lead["Services"] = ", ".join(analysis["services"])
        lead["Strengths"] = "; ".join(analysis["business_strengths"])
        lead["Public Trust Signals"] = "; ".join(analysis["trust_signals"])
        lead["Main Services"] = ", ".join(analysis["services"][:4])
        lead["Contact Page"] = analysis["contact_page"]
        lead["About Page"] = analysis["about_page"]
        lead["Google Maps URL"] = "Detected" if analysis["google_maps_presence"] == "present" else ""

        status = "Prepared" if emails else "No public email found"
        error_message = "" if emails else "No public business email found; draft prepared for review only."
        drafts.append(OutreachDraft(
            company_name, homepage_url, emails[0] if emails else "", status, subject, body, learned, logs, error_message
        ).to_dict())
        time.sleep(0.2)
    return drafts


def _gmail_config() -> tuple[str, str]:
    sender = (os.getenv("GMAIL_ACCOUNT") or os.getenv("GMAIL_SENDER_EMAIL") or "").strip()
    password = (os.getenv("GMAIL_PASSWORD") or os.getenv("GMAIL_APP_PASSWORD") or "").replace(" ", "")
    if not sender:
        raise RuntimeError("GMAIL_ACCOUNT is not set.")
    if not password:
        raise RuntimeError("GMAIL_PASSWORD is not set.")
    return sender, password


def send_approved_outreach(draft: dict, override_recipient: str | None = None) -> dict:
    result = dict(draft)
    result.setdefault("log", []).append("Approved")
    recipient = (override_recipient or result.get("email") or "").strip()
    if not recipient or "@" not in recipient:
        result["status"] = "Failed"
        result["error_message"] = "No public business email found."
        result["log"].append("Failed")
        return result

    sender, password = _gmail_config()
    message = MIMEText(result.get("body", ""), "plain", "utf-8")
    message["From"] = sender
    message["To"] = recipient
    message["Subject"] = result.get("subject", "")
    try:
        with smtplib.SMTP("smtp.gmail.com", 587, timeout=25) as server:
            server.starttls()
            server.login(sender, password)
            refused = server.sendmail(sender, [recipient], message.as_string())
    except Exception as exc:
        result["status"] = "Failed"
        result["error_message"] = f"{type(exc).__name__}: {exc}"
        result["log"].append("Failed")
        return result
    if refused:
        result["status"] = "Failed"
        result["error_message"] = f"SMTP refused recipients: {refused}"
        result["log"].append("Failed")
        return result

    now = datetime.now()
    result["status"] = "Sent"
    result["date_sent"] = now.strftime("%Y-%m-%d")
    result["time_sent"] = now.strftime("%H:%M:%S")
    result["error_message"] = ""
    result["log"].append("Sent")
    return result


def _outreach_worksheet() -> gspread.Worksheet:
    credential_path = os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "credentials.json")
    if not os.path.isabs(credential_path):
        credential_path = os.path.join(os.path.dirname(__file__), credential_path)
    sheet_id = os.getenv("GOOGLE_SHEET_ID", "").strip()
    credentials = ServiceAccountCredentials.from_json_keyfile_name(credential_path, GOOGLE_SCOPES)
    spreadsheet = gspread.authorize(credentials).open_by_key(sheet_id)
    try:
        worksheet = spreadsheet.worksheet(OUTREACH_WORKSHEET_NAME)
    except WorksheetNotFound:
        worksheet = spreadsheet.add_worksheet(title=OUTREACH_WORKSHEET_NAME, rows=1000, cols=len(OUTREACH_LOG_COLUMNS))
    header = worksheet.row_values(1)
    if not header:
        worksheet.append_row(OUTREACH_LOG_COLUMNS, value_input_option="RAW")
    elif header != OUTREACH_LOG_COLUMNS:
        worksheet.update("A1:H1", [OUTREACH_LOG_COLUMNS], value_input_option="RAW")
    return worksheet


def save_outreach_results(drafts: list[dict]) -> tuple[bool, str]:
    if not drafts:
        return True, "No outreach rows to save."
    rows = []
    for draft in drafts:
        rows.append([
            draft.get("company_name", ""),
            draft.get("website", ""),
            draft.get("email", ""),
            draft.get("status", ""),
            draft.get("subject", ""),
            draft.get("date_sent", ""),
            draft.get("time_sent", ""),
            draft.get("error_message", ""),
        ])
    try:
        worksheet = _outreach_worksheet()
        worksheet.append_rows(rows, value_input_option="RAW")
    except Exception as exc:
        return False, f"Outreach Google Sheets save failed: {type(exc).__name__}: {exc}"
    return True, f"Saved {len(rows)} outreach status rows to Google Sheets."
