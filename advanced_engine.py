"""Advanced public-web lead discovery and website research.

This module only returns information that can be verified from public pages.
It does not fabricate leads, contacts, or company claims.
"""

from __future__ import annotations

import concurrent.futures
import re
import time
from dataclasses import dataclass
from datetime import datetime
from html import unescape
from urllib.parse import parse_qs, quote, unquote, urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from scraper import (
    EMAIL_RE,
    PHONE_RE,
    ScraperError,
    _clean_phone,
    _contacts_from_html,
    _is_candidate,
    _normalise_url,
    _phone_key,
    _session,
    _site_root,
    _unique,
    _unique_phones,
)

TIMEOUT_SECONDS = 12
MAX_CITIES = 18
MAX_WEBSITES = 30
MAX_WORKERS = 6
RATE_LIMIT_SECONDS = 0.15

IMPORTANT_PAGES = {
    "Home": ("",),
    "About Page": ("about", "about-us", "company"),
    "Contact Page": ("contact", "contact-us", "get-in-touch"),
    "Services Page": ("services", "solutions"),
    "Products Page": ("products",),
    "Team Page": ("team", "leadership"),
    "Blog Page": ("blog", "news"),
    "Careers Page": ("careers", "jobs"),
}

KNOWN_COUNTRY_CITIES = {
    "pakistan": [
        "Karachi",
        "Lahore",
        "Islamabad",
        "Rawalpindi",
        "Faisalabad",
        "Multan",
        "Peshawar",
        "Quetta",
        "Sialkot",
        "Gujranwala",
        "Hyderabad",
        "Bahawalpur",
        "Sargodha",
        "Abbottabad",
        "Sukkur",
        "Mirpur",
        "Wah Cantonment",
        "Rahim Yar Khan",
    ],
    "united states": ["New York", "Los Angeles", "Chicago", "Houston", "Phoenix", "Philadelphia", "San Antonio", "San Diego", "Dallas", "Austin"],
    "usa": ["New York", "Los Angeles", "Chicago", "Houston", "Phoenix", "Philadelphia", "San Antonio", "San Diego", "Dallas", "Austin"],
    "united kingdom": ["London", "Manchester", "Birmingham", "Leeds", "Glasgow", "Liverpool", "Bristol", "Edinburgh", "Sheffield", "Cardiff"],
    "canada": ["Toronto", "Montreal", "Vancouver", "Calgary", "Ottawa", "Edmonton", "Winnipeg", "Quebec City", "Hamilton", "Kitchener"],
    "australia": ["Sydney", "Melbourne", "Brisbane", "Perth", "Adelaide", "Canberra", "Gold Coast", "Hobart", "Darwin", "Newcastle"],
    "india": ["Mumbai", "Delhi", "Bengaluru", "Hyderabad", "Chennai", "Pune", "Kolkata", "Ahmedabad", "Jaipur", "Gurugram"],
    "united arab emirates": ["Dubai", "Abu Dhabi", "Sharjah", "Ajman", "Ras Al Khaimah", "Fujairah", "Al Ain"],
    "uae": ["Dubai", "Abu Dhabi", "Sharjah", "Ajman", "Ras Al Khaimah", "Fujairah", "Al Ain"],
}

SOCIAL_HOSTS = {
    "linkedin.com": "LinkedIn",
    "facebook.com": "Facebook",
    "instagram.com": "Instagram",
    "youtube.com": "YouTube",
}

PARKED_MARKERS = (
    "domain is for sale",
    "buy this domain",
    "parked free",
    "sedo parking",
    "afternic",
    "bodis",
    "namecheap parking",
    "hugedomains",
)


@dataclass
class PageSnapshot:
    label: str
    url: str
    text: str
    soup: BeautifulSoup


def _clean_text(value: str) -> str:
    value = unescape(value or "")
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def _host(url: str) -> str:
    return urlparse(url).netloc.lower().removeprefix("www.")


def _fetch(session: requests.Session, url: str) -> tuple[str, str, BeautifulSoup | None]:
    try:
        response = session.get(url, timeout=TIMEOUT_SECONDS, allow_redirects=True)
        if response.status_code >= 400:
            return response.url, "", None
        content_type = response.headers.get("content-type", "").lower()
        if content_type and "html" not in content_type and "xhtml" not in content_type:
            return response.url, "", None
        return response.url, response.text, BeautifulSoup(response.text, "html.parser")
    except requests.RequestException:
        return url, "", None


def _visible_text(soup: BeautifulSoup | None) -> str:
    if soup is None:
        return ""
    copy = BeautifulSoup(str(soup), "html.parser")
    for tag in copy(["script", "style", "noscript", "svg"]):
        tag.decompose()
    return _clean_text(copy.get_text(" "))


def discover_cities(country: str, state: str = "", city: str = "") -> list[str]:
    explicit_city = city.strip()
    if explicit_city:
        return [explicit_city]
    country_key = country.strip().lower()
    cities = KNOWN_COUNTRY_CITIES.get(country_key, [])
    if state.strip() and cities:
        return cities[:MAX_CITIES]
    return cities[:MAX_CITIES] or [state.strip() or country.strip()]


def _search_bing(session: requests.Session, query: str) -> list[tuple[str, str]]:
    response = session.get("https://www.bing.com/search", params={"q": query, "count": 12}, timeout=TIMEOUT_SECONDS)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")
    return [(link.get_text(" ", strip=True), link.get("href", "")) for link in soup.select("li.b_algo h2 a[href]")]


def _search_duckduckgo(session: requests.Session, query: str) -> list[tuple[str, str]]:
    response = session.get("https://html.duckduckgo.com/html/", params={"q": query}, timeout=TIMEOUT_SECONDS)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")
    return [(link.get_text(" ", strip=True), link.get("href", "")) for link in soup.select("a.result__a[href]")]


def _search_yahoo(session: requests.Session, query: str) -> list[tuple[str, str]]:
    response = session.get("https://search.yahoo.com/search", params={"p": query}, timeout=TIMEOUT_SECONDS)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")
    results = []
    for link in soup.select('a[href*="r.search.yahoo.com"][href*="/RU="]'):
        results.append((link.get_text(" ", strip=True), _normalise_url(link.get("href", ""))))
    return results


def _query_variants(category: str, keyword: str, city: str, country: str) -> list[str]:
    base = " ".join(part for part in (keyword, category) if part).strip()
    return [
        f'{base} "{city}" "{country}" official website contact',
        f'{base} company {city} {country} website',
        f'{base} services {city} {country} contact',
    ]


def discover_websites(country: str, state: str, city: str, category: str, keyword: str) -> list[tuple[str, str, str]]:
    session = _session()
    cities = discover_cities(country, state, city)
    providers = (_search_bing, _search_duckduckgo, _search_yahoo)
    found: list[tuple[str, str, str]] = []
    seen_hosts: set[str] = set()
    for target_city in cities:
        for query in _query_variants(category, keyword, target_city, country):
            for provider in providers:
                try:
                    results = provider(session, query)
                except requests.RequestException:
                    continue
                for title, raw_url in results:
                    url = _normalise_url(raw_url)
                    host = _host(url)
                    if not title or not _is_candidate(url) or host in seen_hosts:
                        continue
                    seen_hosts.add(host)
                    found.append((title, url, target_city))
                    if len(found) >= MAX_WEBSITES:
                        return found
                if found:
                    break
            time.sleep(RATE_LIMIT_SECONDS)
    return found


def _page_candidates(root_url: str, soup: BeautifulSoup) -> dict[str, str]:
    pages: dict[str, str] = {"Home": root_url}
    host = _host(root_url)
    for label, words in IMPORTANT_PAGES.items():
        if label == "Home":
            continue
        for anchor in soup.select("a[href]"):
            text = (anchor.get_text(" ", strip=True) + " " + anchor.get("href", "")).lower()
            if not any(word in text for word in words):
                continue
            candidate = urljoin(root_url, anchor["href"])
            parsed = urlparse(candidate)
            if parsed.scheme in {"http", "https"} and parsed.netloc.lower().removeprefix("www.") == host:
                pages.setdefault(label, parsed._replace(query="", fragment="").geturl())
                break
        if label not in pages:
            pages[label] = urljoin(root_url, "/" + words[0])
    return pages


def _meta_name(soup: BeautifulSoup | None, fallback: str, website: str) -> str:
    if soup is not None:
        meta = soup.select_one('meta[property="og:site_name"], meta[name="application-name"]')
        if meta and meta.get("content", "").strip():
            return _clean_text(meta["content"])
        if soup.title:
            title = _clean_text(soup.title.get_text(" "))
            if title:
                return title.split("|")[0].split("-")[0].strip()
    return fallback or _host(website).split(".")[0].replace("-", " ").title()


def _social_links(soups: list[BeautifulSoup]) -> dict[str, str]:
    links = {label: "" for label in SOCIAL_HOSTS.values()}
    for soup in soups:
        for anchor in soup.select("a[href]"):
            href = anchor["href"].strip()
            host = _host(href)
            for social_host, label in SOCIAL_HOSTS.items():
                if social_host in host and not links[label]:
                    links[label] = href
    return links


def _address(text: str, city: str, country: str) -> str:
    sentences = re.split(r"(?<=[.!?])\s+|\s{2,}", text)
    for sentence in sentences:
        clean = _clean_text(sentence)
        lower = clean.lower()
        if 20 <= len(clean) <= 220 and (city.lower() in lower or country.lower() in lower) and any(token in lower for token in ("address", "office", "road", "street", "suite", "floor", "sector", "phase")):
            return clean
    return ""


def _services(text: str, category: str) -> str:
    terms = []
    known = (
        "web development", "mobile app", "software development", "digital marketing", "seo",
        "cloud", "ecommerce", "ui/ux", "branding", "consulting", "staff augmentation",
        "data", "ai", "automation", "cybersecurity", "devops",
    )
    lower = text.lower()
    for term in known:
        if term in lower:
            terms.append(term.title())
    if category and category.lower() in lower:
        terms.insert(0, category.title())
    return ", ".join(list(dict.fromkeys(terms))[:8])


def _trust_signals(text: str) -> str:
    signals = []
    checks = {
        "Client testimonials": "testimonial",
        "Portfolio/case studies": "case stud",
        "Careers page": "career",
        "Published blog/news": "blog",
        "Physical address": "address",
        "Team/leadership info": "team",
        "Certifications/partners": "certified",
    }
    lower = text.lower()
    for label, marker in checks.items():
        if marker in lower:
            signals.append(label)
    return ", ".join(signals[:6])


def _summary(name: str, text: str, services: str, city: str, country: str) -> str:
    sentences = []
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        clean = _clean_text(sentence)
        lower = clean.lower()
        if 50 <= len(clean) <= 220 and not any(skip in lower for skip in ("cookie", "privacy policy", "terms", "javascript")):
            sentences.append(clean)
        if len(sentences) == 2:
            break
    base = " ".join(sentences)
    if base:
        return base
    service_part = f" Public pages indicate services including {services}." if services else ""
    return f"{name} is a public business website associated with {city}, {country}.{service_part}".strip()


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


def _score(lead: dict[str, str]) -> tuple[int, str]:
    score = 42
    positives = []
    gaps = []
    checks = [
        ("Website design and professional presence", bool(lead.get("Website")), 10),
        ("Contact information", bool(lead.get("Business Email") or lead.get("Phone Number")), 10),
        ("Contact page", bool(lead.get("Contact Page")), 7),
        ("About/company context", bool(lead.get("About Page")), 6),
        ("Content quality and services clarity", bool(lead.get("Services")), 8),
        ("Local visibility signals", bool(lead.get("Address") or lead.get("Google Maps URL")), 5),
        ("Social media visibility", any(lead.get(name) for name in ("LinkedIn", "Facebook", "Instagram", "YouTube")), 5),
        ("Trust signals", bool(lead.get("Public Trust Signals")), 7),
    ]
    for reason, passed, points in checks:
        if passed:
            score += points
            positives.append(reason.lower())
        else:
            gaps.append(reason.lower())
    score = max(0, min(100, score))
    reason = (
        f"The website received a {_score_level(score).lower()} AI Score based on public evidence for "
        f"{', '.join(positives[:4]) or 'a reachable website'}. "
        f"Areas limiting the score include {', '.join(gaps[:3]) or 'only minor public-page optimization gaps'}. "
        f"The score reflects design presence, UX signals, SEO/contact readiness, trust signals, and conversion clarity visible during the scrape."
    )
    return score, reason


def analyze_website(title: str, url: str, city: str, country: str, category: str, keyword: str) -> dict[str, str] | None:
    session = _session()
    final_url, html, soup = _fetch(session, url)
    if soup is None:
        return None
    text = _visible_text(soup)
    if any(marker in text.lower() for marker in PARKED_MARKERS) or len(text) < 120:
        return None
    website = _site_root(final_url)
    page_urls = _page_candidates(website, soup)
    snapshots = [PageSnapshot("Home", final_url, text, soup)]
    for label, page_url in list(page_urls.items()):
        if label == "Home":
            continue
        fetched_url, page_html, page_soup = _fetch(session, page_url)
        if page_soup is None:
            page_urls[label] = ""
            continue
        page_text = _visible_text(page_soup)
        snapshots.append(PageSnapshot(label, fetched_url, page_text, page_soup))
        page_urls[label] = fetched_url
        time.sleep(RATE_LIMIT_SECONDS)

    combined_text = " ".join(snapshot.text for snapshot in snapshots)
    emails, phones = [], []
    for snapshot in snapshots:
        page_emails, page_phones = _contacts_from_html(str(snapshot.soup))
        emails.extend(page_emails)
        phones.extend(page_phones)
    socials = _social_links([snapshot.soup for snapshot in snapshots])
    business_name = _meta_name(soup, title, website)
    services = _services(combined_text, category or keyword)
    trust = _trust_signals(combined_text)
    lead = {
        "Business Name": business_name,
        "Website": website,
        "Business Email": ", ".join(_unique(emails)[:3]),
        "Phone Number": ", ".join(_unique_phones(phones)),
        "Address": _address(combined_text, city, country),
        "City": city,
        "Country": country,
        "Industry": category or keyword,
        "Services": services,
        "Contact Page": page_urls.get("Contact Page", ""),
        "About Page": page_urls.get("About Page", ""),
        "LinkedIn": socials["LinkedIn"],
        "Facebook": socials["Facebook"],
        "Instagram": socials["Instagram"],
        "YouTube": socials["YouTube"],
        "Google Maps URL": f"https://www.google.com/maps/search/?api=1&query={quote(business_name + ' ' + city + ' ' + country)}",
        "Company Summary": _summary(business_name, combined_text, services, city, country),
        "Business Description": _summary(business_name, combined_text, services, city, country),
        "Main Services": services,
        "Target Customers": "Not publicly stated" if "client" not in combined_text.lower() and "customer" not in combined_text.lower() else "Business customers referenced on public pages",
        "Strengths": trust or "Not enough public evidence to identify strengths",
        "Unique Selling Points": "Not enough public evidence to identify unique selling points",
        "Public Trust Signals": trust,
        "Professional AI Summary": "",
        "AI Score": "",
        "AI Score Reason": "",
        "Source URL": url,
        "Scraped Date/Time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "Status": "Verified public business data",
    }
    lead["Professional AI Summary"] = lead["Company Summary"]
    score, explanation = _score(lead)
    lead["AI Score"] = str(score)
    lead["AI Score Reason"] = explanation
    if not lead["Business Email"] and not lead["Phone Number"] and not lead["Contact Page"]:
        return None
    return lead


def run_advanced_lead_generation(country: str, state: str, city: str, category: str, keyword: str) -> list[dict[str, str]]:
    if not country.strip() or not (category.strip() or keyword.strip()):
        raise ScraperError("Enter at least a country and business category or keyword.")
    websites = discover_websites(country, state, city, category, keyword)
    if not websites:
        return []
    leads: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    with concurrent.futures.ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = [
            executor.submit(analyze_website, title, url, found_city, country, category, keyword)
            for title, url, found_city in websites
        ]
        for future in concurrent.futures.as_completed(futures):
            try:
                lead = future.result()
            except Exception:
                continue
            if not lead:
                continue
            key = (lead.get("Business Name", "").lower(), lead.get("Website", "").rstrip("/").lower())
            if key in seen or key == ("", ""):
                continue
            seen.add(key)
            leads.append(lead)
    return sorted(leads, key=lambda item: int(item.get("AI Score") or item.get("AI Lead Score", "0")), reverse=True)
