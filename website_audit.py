"""Enterprise website audit for scraped public business websites."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from textwrap import wrap
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36"
TIMEOUT_SECONDS = 15
AUDIT_COLUMNS = ["Audit Score", "Strengths", "Weaknesses", "High Priority Fixes"]


def _clean_text(value) -> str:
    text = "" if value is None else str(value)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"(?<!\n)\n(?!\n)", " ", text)
    text = re.sub(r" {2,}", " ", text)
    return text.strip()


def _session() -> requests.Session:
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9"})
    return session


def _fetch(session: requests.Session, url: str) -> tuple[str, str, BeautifulSoup | None, float, str]:
    started = datetime.now()
    try:
        response = session.get(url, timeout=TIMEOUT_SECONDS, allow_redirects=True)
        elapsed = (datetime.now() - started).total_seconds()
        if response.status_code >= 400:
            return response.url, "", None, elapsed, f"HTTP {response.status_code}"
        content_type = response.headers.get("content-type", "").lower()
        if content_type and "html" not in content_type and "xhtml" not in content_type:
            return response.url, "", None, elapsed, f"Unsupported content type: {content_type}"
        return response.url, response.text, BeautifulSoup(response.text, "html.parser"), elapsed, ""
    except requests.RequestException as exc:
        elapsed = (datetime.now() - started).total_seconds()
        return url, "", None, elapsed, f"{type(exc).__name__}: {exc}"


def _visible_text(soup: BeautifulSoup | None) -> str:
    if soup is None:
        return ""
    copy = BeautifulSoup(str(soup), "html.parser")
    for tag in copy(["script", "style", "noscript", "svg"]):
        tag.decompose()
    return _clean_text(copy.get_text(" "))


def _internal_links(base_url: str, soup: BeautifulSoup | None) -> list[str]:
    if soup is None:
        return []
    base_host = urlparse(base_url).netloc.lower()
    links = []
    for anchor in soup.select("a[href]"):
        target = urljoin(base_url, anchor.get("href", "").strip())
        parsed = urlparse(target)
        if parsed.scheme in {"http", "https"} and parsed.netloc.lower() == base_host:
            normalized = parsed._replace(fragment="", query="").geturl()
            if normalized not in links:
                links.append(normalized)
    return links[:25]


def _social_links(soup: BeautifulSoup | None) -> list[str]:
    if soup is None:
        return []
    hosts = ("linkedin.com", "facebook.com", "instagram.com", "youtube.com", "x.com", "twitter.com", "tiktok.com")
    links = []
    for anchor in soup.select("a[href]"):
        href = anchor.get("href", "").strip()
        if any(host in href.lower() for host in hosts) and href not in links:
            links.append(href)
    return links[:8]


def _broken_links(session: requests.Session, links: list[str]) -> list[str]:
    broken = []
    for link in links[:12]:
        try:
            response = session.head(link, timeout=8, allow_redirects=True)
            if response.status_code in {403, 405}:
                response = session.get(link, timeout=8, allow_redirects=True, stream=True)
                response.close()
            if response.status_code >= 400:
                broken.append(link)
        except requests.RequestException:
            broken.append(link)
    return broken[:5]


def _meta(soup: BeautifulSoup | None, *names: str) -> str:
    if soup is None:
        return ""
    wanted = {name.lower() for name in names}
    for tag in soup.find_all("meta"):
        key = (tag.get("name") or tag.get("property") or "").lower()
        if key in wanted:
            return _clean_text(tag.get("content", ""))
    return ""


def _add(result: dict, category: str, passed: bool, strength: str, weakness: str, fix: str, weight: int) -> int:
    result["Categories"][category] = "PASS" if passed else "NEEDS WORK"
    if passed:
        result["Strengths"].append(strength)
        return weight
    result["Weaknesses"].append(weakness)
    result["Fixes"].append((weight, fix))
    return 0


def audit_website(lead: dict) -> dict:
    website = _clean_text(lead.get("Website", ""))
    company = _clean_text(lead.get("Business Name", "")) or website
    result = {
        "Company": company,
        "Website": website,
        "Audit Score": 0,
        "Categories": {},
        "Strengths": [],
        "Weaknesses": [],
        "Fixes": [],
        "High Priority Fixes": [],
        "Medium Priority Fixes": [],
        "Low Priority Fixes": [],
        "Estimated SEO Impact": "",
        "Estimated Conversion Impact": "",
        "Recommendations": [],
        "Error": "",
    }
    if not website:
        result["Error"] = "Missing website URL."
        result["Weaknesses"].append(result["Error"])
        result["High Priority Fixes"].append("Add a valid website URL before running an audit.")
        return result

    session = _session()
    final_url, html, soup, load_seconds, error = _fetch(session, website)
    result["Website"] = final_url or website
    if error or soup is None:
        result["Error"] = error or "Website could not be audited."
        result["Weaknesses"].append(result["Error"])
        result["High Priority Fixes"].append("Make the website reachable for public users and crawlers.")
        return result

    text = _visible_text(soup)
    title = _clean_text(soup.title.get_text(" ")) if soup.title else ""
    description = _meta(soup, "description", "og:description")
    headings = {f"h{level}": len(soup.find_all(f"h{level}")) for level in range(1, 7)}
    images = soup.find_all("img")
    images_without_alt = [img for img in images if not _clean_text(img.get("alt", ""))]
    internal_links = _internal_links(final_url, soup)
    broken_links = _broken_links(session, internal_links)
    schema_present = bool(soup.find("script", attrs={"type": "application/ld+json"}) or soup.find(attrs={"itemscope": True}))
    social_links = _social_links(soup)
    forms = soup.find_all("form")
    cta_terms = ("contact", "book", "schedule", "quote", "consultation", "call", "start", "demo", "estimate", "buy")
    ctas = [
        node.get_text(" ", strip=True)
        for node in soup.select("a[href], button")
        if any(term in (node.get_text(" ", strip=True) + " " + node.get("href", "")).lower() for term in cta_terms)
    ]
    has_contact = bool(lead.get("Contact Email") or lead.get("Email") or lead.get("Business Email") or lead.get("Phone") or lead.get("Phone Number")) or any(
        word in text.lower() for word in ("contact@", "phone", "call us", "email us")
    )
    trust_terms = ("testimonial", "review", "case study", "portfolio", "award", "certified", "client", "partner")
    trust_count = sum(1 for term in trust_terms if term in text.lower())
    viewport = bool(soup.find("meta", attrs={"name": "viewport"}))
    https = urlparse(final_url).scheme == "https"
    google_presence = "Detected" if "google.com/maps" in html.lower() or "goo.gl/maps" in html.lower() else "Not detected"

    earned = 0
    earned += _add(result, "Website Design", len(text) > 400 and bool(ctas), "The site has enough visible content and conversion paths to evaluate.", "The page has limited visible content or weak conversion paths.", "Improve the homepage structure with clear sections and visible conversion paths.", 6)
    earned += _add(result, "Branding", bool(title and company.split()[0].lower() in (title + text[:500]).lower()), "Brand identity appears on the page.", "Brand identity is not clearly reinforced in page metadata or early content.", "Make the brand name prominent in title, hero copy, and metadata.", 5)
    earned += _add(result, "Mobile Friendliness", viewport, "Mobile viewport metadata is present.", "Mobile viewport metadata was not detected.", "Add responsive viewport metadata and verify mobile layouts.", 6)
    earned += _add(result, "Page Speed", load_seconds <= 3.0, f"Initial HTML response loaded in {load_seconds:.2f}s.", f"Initial HTML response took {load_seconds:.2f}s.", "Optimize hosting, caching, images, and script weight.", 6)
    earned += _add(result, "SEO", bool(title and description and headings["h1"]), "Core SEO signals are present.", "One or more core SEO signals are missing.", "Fix title, description, H1, schema, and crawlable internal links.", 7)
    earned += _add(result, "Meta Title", 15 <= len(title) <= 70, "Meta title length is within a practical range.", "Meta title is missing, too short, or too long.", "Write a concise keyword-aligned title between 15 and 70 characters.", 5)
    earned += _add(result, "Meta Description", 70 <= len(description) <= 170, "Meta description is present and useful.", "Meta description is missing or not in a useful length range.", "Write a clear benefit-driven meta description.", 5)
    earned += _add(result, "Heading Structure", headings["h1"] == 1 and sum(headings.values()) >= 3, "Heading structure has a clear H1 and supporting headings.", "Heading structure is thin or has missing/duplicate H1 signals.", "Use one H1 and logical H2/H3 sections.", 5)
    earned += _add(result, "Image ALT Text", not images or len(images_without_alt) / max(len(images), 1) <= 0.35, "Most images include alt text or few images are used.", "Several images appear to be missing alt text.", "Add descriptive alt text to meaningful images.", 5)
    earned += _add(result, "Internal Linking", len(internal_links) >= 5, "Internal linking is visible.", "Internal linking appears limited.", "Add contextual links to services, about, contact, and proof pages.", 5)
    earned += _add(result, "Broken Links", not broken_links, "No broken internal links were detected in the sample.", "Broken or unreachable internal links were detected.", "Repair broken internal links and redirects.", 6)
    earned += _add(result, "Schema Markup", schema_present, "Schema markup is detectable.", "Schema markup was not detected.", "Add Organization, LocalBusiness, Product, Service, or FAQ schema where appropriate.", 5)
    earned += _add(result, "Contact Information", has_contact, "Contact information or contact pathways are visible.", "Contact information was not easy to detect.", "Make email, phone, address, or contact forms easy to find.", 6)
    earned += _add(result, "Call To Action", len(ctas) >= 2 or forms, "Calls to action are visible.", "Calls to action are weak or sparse.", "Add clear primary CTAs above the fold and near key sections.", 6)
    earned += _add(result, "Trust Signals", trust_count >= 2, "Trust signals are visible.", "Trust signals are limited.", "Add testimonials, client logos, reviews, case studies, certifications, or portfolio proof.", 5)
    earned += _add(result, "Accessibility", headings["h1"] >= 1 and (not images or len(images_without_alt) < len(images)), "Basic accessibility indicators are present.", "Basic accessibility issues were detected from HTML inspection.", "Improve heading order, image alt text, labels, and contrast testing.", 5)
    earned += _add(result, "Content Quality", len(text) >= 900, "The site has substantial crawlable content.", "Crawlable content appears thin.", "Expand service copy, proof, FAQs, and location-specific content.", 5)
    earned += _add(result, "Google Business Presence", google_presence == "Detected", "Google Maps or Business Profile signal was detected.", "Google Business presence was not detected from the page.", "Embed or link to a verified Google Business Profile when relevant.", 3)
    earned += _add(result, "Social Media Links", bool(social_links), "Social media links are visible.", "Social media links were not detected.", "Add current social media links where they support credibility.", 4)
    earned += _add(result, "Security (HTTPS)", https, "The website uses HTTPS.", "The website does not appear to use HTTPS.", "Enable HTTPS and redirect all HTTP traffic to HTTPS.", 6)

    result["Audit Score"] = max(0, min(100, earned))
    fixes = sorted(result["Fixes"], reverse=True)
    result["High Priority Fixes"] = [fix for _, fix in fixes[:4]]
    result["Medium Priority Fixes"] = [fix for _, fix in fixes[4:8]]
    result["Low Priority Fixes"] = [fix for _, fix in fixes[8:12]]
    result["Recommendations"] = result["High Priority Fixes"] + result["Medium Priority Fixes"] + result["Low Priority Fixes"]
    result["Estimated SEO Impact"] = "High" if any("SEO" in item or "schema" in item.lower() or "meta" in item.lower() for item in result["High Priority Fixes"]) else "Medium"
    result["Estimated Conversion Impact"] = "High" if any("CTA" in item or "contact" in item.lower() or "trust" in item.lower() for item in result["High Priority Fixes"]) else "Medium"
    return result


def apply_audit_to_lead(lead: dict, audit: dict) -> dict:
    lead["Audit Score"] = str(audit.get("Audit Score", ""))
    lead["Strengths"] = _clean_text("; ".join(audit.get("Strengths", [])[:8]))
    lead["Weaknesses"] = _clean_text("; ".join(audit.get("Weaknesses", [])[:8]))
    lead["High Priority Fixes"] = _clean_text("; ".join(audit.get("High Priority Fixes", [])[:6]))
    return lead


def audit_leads(leads: list[dict]) -> list[dict]:
    audits = []
    for lead in leads:
        audit = audit_website(lead)
        apply_audit_to_lead(lead, audit)
        audits.append(audit)
    return audits


def _pdf_escape(value: str) -> str:
    return str(value).replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _pdf_stream(lines: list[str]) -> str:
    y = 760
    objects = ["BT /F1 11 Tf 50 790 Td 14 TL"]
    for line in lines:
        if y < 55:
            break
        objects.append(f"({_pdf_escape(line)}) Tj T*")
        y -= 14
    objects.append("ET")
    return "\n".join(objects)


def generate_pdf_report(audit: dict, output_dir: str = "audit_reports") -> str:
    company = _clean_text(audit.get("Company", "Business")) or "Business"
    safe_name = re.sub(r"[^A-Za-z0-9_-]+", "_", company).strip("_") or "Business"
    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)
    pdf_path = output_path / f"{safe_name}_Website_Audit.pdf"
    lines = [
        "Enterprise AI Website Audit",
        "",
        f"Company: {company}",
        f"Website: {_clean_text(audit.get('Website', ''))}",
        f"Audit Score: {audit.get('Audit Score', 0)} / 100",
        f"Estimated SEO Impact: {audit.get('Estimated SEO Impact', '')}",
        f"Estimated Conversion Impact: {audit.get('Estimated Conversion Impact', '')}",
        "",
        "Strengths:",
    ]
    for item in audit.get("Strengths", [])[:8]:
        lines.extend(wrap("- " + _clean_text(item), 90))
    lines.append("")
    lines.append("Weaknesses:")
    for item in audit.get("Weaknesses", [])[:8]:
        lines.extend(wrap("- " + _clean_text(item), 90))
    lines.append("")
    lines.append("Recommendations:")
    for item in audit.get("Recommendations", [])[:12]:
        lines.extend(wrap("- " + _clean_text(item), 90))
    stream = _pdf_stream(lines)
    objects = [
        "1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj",
        "2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj",
        "3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >> endobj",
        "4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj",
        f"5 0 obj << /Length {len(stream.encode('latin-1', errors='replace'))} >> stream\n{stream}\nendstream endobj",
    ]
    pdf = "%PDF-1.4\n"
    offsets = [0]
    for obj in objects:
        offsets.append(len(pdf.encode("latin-1", errors="replace")))
        pdf += obj + "\n"
    xref_offset = len(pdf.encode("latin-1", errors="replace"))
    pdf += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n"
    for offset in offsets[1:]:
        pdf += f"{offset:010d} 00000 n \n"
    pdf += f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n"
    pdf_path.write_bytes(pdf.encode("latin-1", errors="replace"))
    return str(pdf_path)
