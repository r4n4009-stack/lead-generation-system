"""Live public-web lead discovery. This module never creates lead data."""

from __future__ import annotations

import os
import re
import logging
import time
from datetime import datetime
from typing import Iterable
from urllib.parse import parse_qs, quote, unquote, urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv
from gmail_backend import send_email_report

load_dotenv()

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36"
TIMEOUT_SECONDS = 12
MAX_LEADS = 10
SEARCH_RETRIES = 2
BACKOFF_SECONDS = 1.5
logger = logging.getLogger("lead_generation.scraper")
if not logger.handlers:
    logging.basicConfig(level=os.getenv("SCRAPER_LOG_LEVEL", "INFO"))
EMAIL_RE = re.compile(r"(?<![\w.+-])[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,63}(?![\w.-])", re.I)
PHONE_RE = re.compile(r"(?<!\w)(?:\+?\d[\d\s().-]{7,}\d)(?!\w)")
BLOCKED_HOSTS = {
    "bing.com", "duckduckgo.com", "google.com", "yahoo.com", "yahoo.uservoice.com", "aol.com", "facebook.com", "instagram.com",
    "linkedin.com", "youtube.com", "tiktok.com", "x.com", "twitter.com", "yelp.com",
    "wikipedia.org", "techbehemoths.com", "clutch.co", "goodfirms.co", "designrush.com",
    "sortlist.com", "upcity.com", "agencyspotter.com", "rightfirms.co", "edvido.com",
    "feedbax.ai", "itprofiles.com", "ensun.io", "themanifest.com", "softwareworld.co",
    "selectedfirms.co", "topdevelopers.co", "extract.co", "trustpilot.com",
    "topsoftwarecompanies.co",
}
DISCOVERY_HOSTS = {
    "bing.com", "duckduckgo.com", "search.yahoo.com", "r.search.yahoo.com",
    "designrush.com", "sortlist.co.uk",
}


class ScraperError(RuntimeError):
    """An actual search or configuration error that should be shown to the user."""


def _log_search(provider: str, query: str, status: str, detail: str = "", result_count: int | None = None) -> None:
    message = f"search provider={provider} query={query!r} status={status}"
    if result_count is not None:
        message += f" results={result_count}"
    if detail:
        message += f" detail={detail}"
    logger.info(message)


def _session() -> requests.Session:
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9"})
    return session


def _request_with_retries(
    session: requests.Session,
    provider: str,
    method: str,
    url: str,
    *,
    query: str,
    **kwargs,
) -> requests.Response:
    last_error: Exception | None = None
    for attempt in range(1, SEARCH_RETRIES + 1):
        try:
            response = session.request(method, url, timeout=TIMEOUT_SECONDS, **kwargs)
            _log_search(provider, query, "http", f"attempt={attempt} status={response.status_code}")
            if response.status_code in {429, 500, 502, 503, 504} and attempt < SEARCH_RETRIES:
                time.sleep(BACKOFF_SECONDS * attempt)
                continue
            response.raise_for_status()
            return response
        except requests.RequestException as exc:
            last_error = exc
            _log_search(provider, query, "network_error", f"attempt={attempt} {type(exc).__name__}: {exc}")
            if attempt < SEARCH_RETRIES:
                time.sleep(BACKOFF_SECONDS * attempt)
    assert last_error is not None
    raise last_error


def _normalise_url(url: str) -> str:
    url = url.strip().strip(".,;:()[]{}<>\"'")
    if url.startswith("//"):
        url = "https:" + url
    parsed = urlparse(url.strip())
    if parsed.netloc.lower().endswith("r.search.yahoo.com"):
        match = re.search(r"/RU=([^/]+)", url)
        if match:
            parsed = urlparse(unquote(match.group(1)))
    if parsed.netloc.lower().endswith("duckduckgo.com"):
        destination = parse_qs(parsed.query).get("uddg", [""])[0]
        if destination:
            parsed = urlparse(unquote(destination))
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return ""
    return parsed.geturl().strip(".,;:()[]{}<>\"'")


def _is_candidate(url: str) -> bool:
    parsed = urlparse(url)
    host = parsed.netloc.lower().removeprefix("www.")
    path = parsed.path.lower()
    if not host or any(host == item or host.endswith("." + item) for item in BLOCKED_HOSTS | DISCOVERY_HOSTS):
        return False
    if any(host.endswith(item) for item in ("googleapis.com", "googletagmanager.com", "schema.org", "w3.org")):
        return False
    if any(part in host for part in ("media.", "cdn.", "assets.", "static.", "images.")):
        return False
    if path.endswith((".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".css", ".js", ".pdf")):
        return False
    directory_or_article_markers = (
        "/blog/",
        "/blogs/",
        "/article/",
        "/articles/",
        "/listicle",
        "/category/",
        "/news/",
        "/best-",
        "/top-",
        "/rankings",
        "/directory/",
        "/directories/",
    )
    return not any(part in path for part in directory_or_article_markers)


def _is_reachable(session: requests.Session, url: str) -> bool:
    try:
        response = session.get(url, timeout=TIMEOUT_SECONDS, allow_redirects=True, stream=True)
        response.close()
    except requests.RequestException as exc:
        logger.info("candidate reachable=false url=%s detail=%s: %s", url, type(exc).__name__, exc)
        return False
    reachable = response.status_code == 200 and "html" in response.headers.get("content-type", "").lower()
    logger.info("candidate reachable=%s url=%s status=%s", reachable, url, response.status_code)
    return reachable


def _unique(values: Iterable[str]) -> list[str]:
    return sorted({value for value in values if value})


def _clean_phone(value: str) -> str:
    digits = re.sub(r"\D", "", value)
    # Eight-digit values such as 2017-2026 are typically date ranges, not phones.
    if (
        len(digits) < 8
        or len(digits) > 15
        or (not value.lstrip().startswith("+") and not digits.startswith("0") and len(digits) < 10)
        or (len(digits) == 8 and digits[:2] in {"19", "20", "10"})
        or re.search(r"(19|20)\d{2}", digits)
        or "555" in digits
        or len(set(digits)) == 1
    ):
        return ""
    return ("+" if value.lstrip().startswith("+") else "") + digits


def _phone_key(value: str) -> str:
    digits = re.sub(r"\D", "", value)
    if digits.startswith("0044") and len(digits) > 12:
        return "0" + digits[4:]
    if digits.startswith("44") and len(digits) > 10:
        return "0" + digits[2:]
    return digits


def _unique_phones(values: Iterable[str]) -> list[str]:
    numbers: dict[str, str] = {}
    for value in values:
        if not value:
            continue
        key = _phone_key(value)
        if key not in numbers or value.startswith("+"):
            numbers[key] = value
    return sorted(numbers.values())[:3]


def _contacts_from_html(html: str) -> tuple[list[str], list[str]]:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    text = soup.get_text(" ", strip=True)
    emails = {email.strip(" .,;:()[]{}<>\"'").lower() for email in EMAIL_RE.findall(text)}
    phones = {_clean_phone(number) for number in PHONE_RE.findall(text)}
    for link in soup.select("a[href]"):
        href = link["href"].strip()
        if href.lower().startswith("mailto:"):
            emails.add(href.split(":", 1)[1].split("?", 1)[0].strip().lower())
        elif href.lower().startswith("tel:"):
            phones.add(_clean_phone(href.split(":", 1)[1]))
    emails = [email for email in _unique(emails) if EMAIL_RE.fullmatch(email) and not email.startswith(("example@", "test@", "name@"))]
    return emails[:3], _unique_phones(phones)


def _contact_urls(soup: BeautifulSoup, page_url: str) -> list[str]:
    host = urlparse(page_url).netloc.lower()
    urls: list[str] = []
    for link in soup.select("a[href]"):
        label = (link.get_text(" ", strip=True) + " " + link["href"]).lower()
        if not any(word in label for word in ("contact", "about", "support", "get-in-touch", "reach-us")):
            continue
        candidate = urljoin(page_url, link["href"])
        if urlparse(candidate).scheme in {"http", "https"} and urlparse(candidate).netloc.lower() == host and candidate not in urls:
            urls.append(candidate)
    return urls[:2]


def _site_root(url: str) -> str:
    parsed = urlparse(url)
    return f"{parsed.scheme}://{parsed.netloc}/"


def _business_name(soup: BeautifulSoup, fallback: str, url: str) -> str:
    meta = soup.select_one('meta[property="og:site_name"], meta[name="application-name"]')
    if meta and meta.get("content", "").strip():
        return meta["content"].strip()
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    return (title or fallback or urlparse(url).netloc.removeprefix("www.")).strip()


def inspect_business_website(session: requests.Session, result_title: str, result_url: str) -> tuple[str, str, list[str], list[str]]:
    """Return site name, final website URL, and only contacts published on that site."""
    try:
        response = session.get(result_url, timeout=TIMEOUT_SECONDS, allow_redirects=True)
        response.raise_for_status()
    except requests.RequestException:
        return result_title, result_url, [], []
    if "html" not in response.headers.get("content-type", "").lower():
        return result_title, response.url, [], []

    website = _site_root(response.url)
    pages: list[tuple[str, str]] = [(response.url, response.text)]
    if website.rstrip("/") != response.url.rstrip("/"):
        try:
            homepage = session.get(website, timeout=TIMEOUT_SECONDS)
            homepage.raise_for_status()
            if "html" in homepage.headers.get("content-type", "").lower():
                pages.append((homepage.url, homepage.text))
                website = _site_root(homepage.url)
        except requests.RequestException:
            pass

    first_soup = BeautifulSoup(pages[-1][1], "html.parser")
    business_name = _business_name(first_soup, result_title, website)
    emails: list[str] = []
    phones: list[str] = []
    contact_candidates: list[str] = []
    for page_url, html in pages:
        page_emails, page_phones = _contacts_from_html(html)
        emails.extend(page_emails)
        phones.extend(page_phones)
        contact_candidates.extend(_contact_urls(BeautifulSoup(html, "html.parser"), page_url))
    for contact_url in contact_candidates[:3]:
        try:
            contact_page = session.get(contact_url, timeout=TIMEOUT_SECONDS)
            contact_page.raise_for_status()
            page_emails, page_phones = _contacts_from_html(contact_page.text)
            emails.extend(page_emails)
            phones.extend(page_phones)
        except requests.RequestException:
            continue
    return business_name, website, _unique(emails)[:3], _unique_phones(phones)


def _search_bing(session: requests.Session, query: str) -> list[tuple[str, str]]:
    response = _request_with_retries(session, "bing-html", "GET", "https://www.bing.com/search", query=query, params={"q": query, "count": MAX_LEADS * 2})
    soup = BeautifulSoup(response.text, "html.parser")
    results = [(link.get_text(" ", strip=True), link.get("href", "")) for link in soup.select("li.b_algo h2 a[href]")]
    _log_search("bing-html", query, "parsed", result_count=len(results))
    return results


def _search_duckduckgo(session: requests.Session, query: str) -> list[tuple[str, str]]:
    response = _request_with_retries(session, "duckduckgo-html", "GET", "https://html.duckduckgo.com/html/", query=query, params={"q": query})
    if response.status_code == 202 or "anomaly" in response.url.lower() or "check your connection" in response.text.lower():
        raise ScraperError("DuckDuckGo returned an interstitial instead of result HTML.")
    soup = BeautifulSoup(response.text, "html.parser")
    results = [(link.get_text(" ", strip=True), link.get("href", "")) for link in soup.select("a.result__a[href]")]
    _log_search("duckduckgo-html", query, "parsed", result_count=len(results))
    return results


def _search_yahoo(session: requests.Session, query: str) -> list[tuple[str, str]]:
    response = _request_with_retries(session, "yahoo-html", "GET", "https://search.yahoo.com/search", query=query, params={"p": query})
    soup = BeautifulSoup(response.text, "html.parser")
    results: list[tuple[str, str]] = []
    for link in soup.select('a[href*="r.search.yahoo.com"][href*="/RU="]'):
        title = link.get_text(" ", strip=True)
        url = _normalise_url(link.get("href", ""))
        if title and _is_candidate(url):
            results.append((title, url))
    _log_search("yahoo-html", query, "parsed", result_count=len(results))
    return results


def _search_brave_api(session: requests.Session, query: str) -> list[tuple[str, str]]:
    api_key = os.getenv("BRAVE_SEARCH_API_KEY", "").strip()
    if not api_key:
        _log_search("brave-api", query, "skipped", "BRAVE_SEARCH_API_KEY is not set")
        return []
    response = _request_with_retries(
        session,
        "brave-api",
        "GET",
        "https://api.search.brave.com/res/v1/web/search",
        query=query,
        params={"q": query, "count": MAX_LEADS * 2},
        headers={"X-Subscription-Token": api_key, "Accept": "application/json"},
    )
    data = response.json()
    results = [(item.get("title", ""), item.get("url", "")) for item in data.get("web", {}).get("results", [])]
    _log_search("brave-api", query, "parsed", result_count=len(results))
    return results


def _search_serpapi(session: requests.Session, query: str) -> list[tuple[str, str]]:
    api_key = os.getenv("SERPAPI_API_KEY", "").strip()
    if not api_key:
        _log_search("serpapi", query, "skipped", "SERPAPI_API_KEY is not set")
        return []
    response = _request_with_retries(
        session,
        "serpapi",
        "GET",
        "https://serpapi.com/search.json",
        query=query,
        params={"engine": "google", "q": query, "api_key": api_key, "num": MAX_LEADS * 2},
    )
    data = response.json()
    results = [(item.get("title", ""), item.get("link", "")) for item in data.get("organic_results", [])]
    _log_search("serpapi", query, "parsed", result_count=len(results))
    return results


def _search_google_cse(session: requests.Session, query: str) -> list[tuple[str, str]]:
    api_key = os.getenv("GOOGLE_SEARCH_API_KEY", "").strip()
    cx = os.getenv("GOOGLE_CSE_ID", "").strip()
    if not api_key or not cx:
        _log_search("google-cse", query, "skipped", "GOOGLE_SEARCH_API_KEY or GOOGLE_CSE_ID is not set")
        return []
    response = _request_with_retries(
        session,
        "google-cse",
        "GET",
        "https://www.googleapis.com/customsearch/v1",
        query=query,
        params={"key": api_key, "cx": cx, "q": query, "num": min(10, MAX_LEADS)},
    )
    data = response.json()
    results = [(item.get("title", ""), item.get("link", "")) for item in data.get("items", [])]
    _log_search("google-cse", query, "parsed", result_count=len(results))
    return results


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")


def _designrush_paths(keyword: str, location: str) -> list[str]:
    service = _slug(keyword)
    place = _slug(location)
    paths = []
    if "digital" in service and "marketing" in service:
        paths.append(f"/agency/digital-marketing/uk/{place}")
    if "marketing" in service:
        paths.append(f"/agency/digital-marketing/uk/{place}")
    if "software" in service or "development" in service:
        paths.append(f"/agency/software-development/uk/{place}")
    return list(dict.fromkeys(paths))


def _search_designrush(session: requests.Session, keyword: str, location: str) -> list[tuple[str, str]]:
    results: list[tuple[str, str]] = []
    for path in _designrush_paths(keyword, location):
        query = f"{keyword} {location}"
        response = _request_with_retries(session, "designrush", "GET", urljoin("https://www.designrush.com", path), query=query)
        for match in re.finditer(r"https?://[^\"'\\<>\s,}]+", response.text):
            url = _normalise_url(match.group(0).replace("\\/", "/"))
            if not _is_candidate(url):
                continue
            host = urlparse(url).netloc.removeprefix("www.")
            title = host.split(".")[0].replace("-", " ").title()
            results.append((title, url))
    _log_search("designrush", f"{keyword} {location}", "parsed", result_count=len(results))
    return results


def _collect_candidates(
    session: requests.Session,
    provider: str,
    query: str,
    raw_results: list[tuple[str, str]],
    seen_hosts: set[str],
) -> list[tuple[str, str]]:
    candidates: list[tuple[str, str]] = []
    for title, raw_url in raw_results:
        url = _normalise_url(raw_url)
        host = urlparse(url).netloc.lower().removeprefix("www.")
        if not title or not _is_candidate(url) or host in seen_hosts:
            continue
        if not _is_reachable(session, url):
            continue
        seen_hosts.add(host)
        candidates.append((title.strip(), url))
    _log_search(provider, query, "usable", result_count=len(candidates))
    return candidates


def _live_results(keyword: str, location: str) -> list[tuple[str, str]]:
    session = _session()
    errors: list[str] = []
    query = " ".join(part for part in (keyword, location) if part)
    search_queries = [
        query,
        f'{query} company website contact',
        f'{query} agency website contact',
    ]
    results: list[tuple[str, str]] = []
    seen_hosts: set[str] = set()
    providers = [
        ("brave-api", _search_brave_api),
        ("serpapi", _search_serpapi),
        ("google-cse", _search_google_cse),
        ("bing-html", _search_bing),
        ("duckduckgo-html", _search_duckduckgo),
        ("yahoo-html", _search_yahoo),
    ]
    for search_query in search_queries:
        for provider, search in providers:
            try:
                raw_results = search(session, search_query)
            except (requests.RequestException, ScraperError) as exc:
                errors.append(f"{provider}: {exc}")
                _log_search(provider, search_query, "failed", str(exc))
                continue
            if not raw_results:
                continue
            for title, url in _collect_candidates(session, provider, search_query, raw_results, seen_hosts):
                results.append((title, url))
                if len(results) >= MAX_LEADS:
                    _log_search(provider, search_query, "selected", result_count=len(results))
                    return results
            if len(results) >= MAX_LEADS:
                return results
    try:
        raw_results = _search_designrush(session, keyword, location)
    except requests.RequestException as exc:
        errors.append(f"designrush: {exc}")
        raw_results = []
    for title, url in _collect_candidates(session, "designrush", query, raw_results, seen_hosts):
        results.append((title, url))
        if len(results) >= MAX_LEADS:
            return results
    if results:
        return results
    message = " | ".join(errors) if errors else "No usable public search results were returned."
    raise ScraperError(f"Live search is temporarily unavailable. No data was saved. Diagnostics: {message}")

def autonomous_market_deep_scrape(platform: str, keyword: str, location: str):
    """Find current public business sites and return no data if none can be verified."""
    keyword, location = keyword.strip(), location.strip()
    if not keyword:
        raise ScraperError("Enter a keyword, niche, or business category.")
    results = _live_results(keyword, location)
    session = _session()
    leads: list[dict[str, str]] = []
    seen_emails: set[str] = set()
    seen_phones: set[str] = set()
    for title, source_url in results:
        business_name, website, emails, phones = inspect_business_website(session, title, source_url)
        # Keep an actual business website even where it does not publish contacts.
        unique_emails = [email for email in emails if email not in seen_emails]
        unique_phones = [phone for phone in phones if _phone_key(phone) not in seen_phones]
        if unique_emails:
            seen_emails.update(unique_emails)
        if unique_phones:
            seen_phones.update(_phone_key(phone) for phone in unique_phones)
        leads.append({
            "Business Name": business_name,
            "Website": website,
            "Email": ", ".join(unique_emails),
            "Phone": ", ".join(unique_phones),
            "Location": location,
            "Category": keyword,
            "Source URL": source_url,
            "Status": "Verified public contact" if emails or phones else "Website found - no public contact",
            "Scraped Date/Time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        })
        time.sleep(0.2)
    return leads

